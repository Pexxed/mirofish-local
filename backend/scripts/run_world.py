"""
The world's simulation process (mirofish-local fork, package F4a, design note 13.1).

Added by the mirofish-local fork (2026-11-29). AGPL-3.0.

One Reddit environment per world that stays alive between advances. It waits for commands in the
upstream IPC folders (``ipc_commands`` / ``ipc_responses`` of the simulation folder):

* ``advance``        {start_round, rounds, events: [{kind, text}]}: events become posts of the Newswire
                     account, then ``rounds`` rounds run. Leaders act through the engine's own ``LLMAction``
                     path with their activity level; ``act_share`` of the crowd acts per round, one
                     ``crowd.decide`` call per ``crowd_batch`` personas, turned into ``ManualAction`` s that go
                     into the same ``env.step``. After every round: round digest into the graph, memory notes.
* ``interview`` / ``batch_interview``   as upstream.
* ``close_env`` (or ``close``)          leave the loop and close the environment.

The platform database (``reddit_simulation.db``) is kept. OASIS has no call to reopen a database, but
``Platform`` opens an existing file (the table creation fails with "already exists", which OASIS prints
and ignores, all tables being there). ``env.reset()`` would sign every agent up again, so this script
starts the platform task itself and signs up only the agents that are not in the user table.
The process leaves by itself when its parent (the service) is gone.

Usage: python run_world.py --config <simulation folder>/simulation_config.json
"""

import argparse
import asyncio
import json
import os
import random
import sys
import time
import zlib
from typing import Any, Dict, List, Optional

_scripts_dir = os.path.dirname(os.path.abspath(__file__))
_backend_dir = os.path.abspath(os.path.join(_scripts_dir, ".."))
sys.path.insert(0, _scripts_dir)
sys.path.insert(0, _backend_dir)

import run_parallel_simulation as rps  # noqa: E402  (the upstream script: model, db reader, IPC handler, logging)
from run_parallel_simulation import (  # noqa: E402
    ActionType, LLMAction, ManualAction, ParallelIPCHandler, REDDIT_ACTIONS, create_model,
    fetch_new_actions_from_db, generate_reddit_agent_graph, get_agent_names_from_config, load_config, oasis,
)
from action_logger import PlatformActionLogger  # noqa: E402
from stage_support import queue_round_digest  # noqa: E402

from app.world import crowd, engine, memory, usage  # noqa: E402

DB_NAME = "reddit_simulation.db"
PROGRESS_FILE = "advance_progress.json"
PLATFORM = "reddit"


def _write_json(path: str, data: Dict[str, Any]) -> None:
    temp = path + ".part"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(temp, path)


async def reset_keep_database(env: Any, db_path: str) -> Dict[str, int]:
    """Start the platform and sign up only the agents that are not in the user table yet.

    Replaces ``OasisEnv.reset()``, which signs up every agent (on a kept database the inserts would fail
    on the primary key and the trace would lose its sign-up rows).
    """
    from oasis.social_agent.agents_generator import connect_platform_channel

    known = engine.existing_user_ids(db_path)
    env.platform_task = asyncio.create_task(env.platform.running())
    connect_platform_channel(channel=env.channel, agent_graph=env.agent_graph)
    todo = [agent for agent_id, agent in env.agent_graph.get_agents() if agent_id not in known]
    await asyncio.gather(*[a.env.action.sign_up(user_name=a.user_info.user_name, name=a.user_info.name,
                                                    bio=a.user_info.description) for a in todo])
    return {"known": len(known), "signed_up": len(todo)}


class World:
    def __init__(self, config: Dict[str, Any], config_path: str):
        self.config = config
        self.sim_dir = os.path.dirname(os.path.abspath(config_path))
        self.world_dir = os.path.abspath(os.path.join(self.sim_dir, ".."))
        self.db_path = os.path.join(self.sim_dir, DB_NAME)
        self.settings = config.get("world") or {}
        with open(os.path.join(self.world_dir, "population.json"), "r", encoding="utf-8") as handle:
            self.population = json.load(handle)
        self.leaders = self.population.get("leaders") or []
        self.crowd = self.population.get("crowd") or []
        self.newswire_id = int(self.population.get("newswire_id"))
        self.personas = {int(m["agent_id"]): str(m.get("persona") or m.get("bio") or "") for m in self.leaders + self.crowd}
        self.agent_names = get_agent_names_from_config(config)
        self.logger = PlatformActionLogger(PLATFORM, self.sim_dir)
        if config.get("graph_id"):  # the digests this process queues are read by its own graph worker: count them here
            usage.register_graph_scope(str(config["graph_id"]), self.world_dir)
        self.env = None
        self.agent_graph = None
        self.base_system: Dict[int, str] = {}
        self.applied_note: Dict[int, str] = {}
        self.start_info: Dict[str, int] = {}

    # -------------------------------------------------------------- start
    async def start(self) -> None:
        model = create_model(self.config, use_boost=True, simulation_dir=self.world_dir)
        self.agent_graph = await generate_reddit_agent_graph(
            profile_path=os.path.join(self.sim_dir, "reddit_profiles.json"), model=model,
            available_actions=REDDIT_ACTIONS)
        for agent_id, agent in self.agent_graph.get_agents():
            self.base_system[agent_id] = agent.system_message.content
            self.agent_names.setdefault(agent_id, getattr(agent, "name", f"Agent_{agent_id}"))
        # the database is kept: no os.remove (upstream's run scripts remove it)
        self.env = oasis.make(agent_graph=self.agent_graph, platform=oasis.DefaultPlatformType.REDDIT,
                              database_path=self.db_path, semaphore=30)
        self.start_info = await reset_keep_database(self.env, self.db_path)
        if not os.path.exists(self.logger.log_path):
            self.logger.log_simulation_start(self.config)
        print(f"[World] environment up: {self.start_info['known']} agents already signed up, "
              f"{self.start_info['signed_up']} signed up now", flush=True)

    def apply_notes(self) -> int:
        """Each persona's memory note goes into its system prompt (replaces the agent's in-process memory)."""
        from camel.messages import BaseMessage

        notes = memory.load_notes(self.world_dir)
        changed = 0
        for agent_id, agent in self.agent_graph.get_agents():
            note = notes.get(str(agent_id), "")
            if self.applied_note.get(agent_id) == note and agent_id in self.applied_note:
                continue
            content = engine.system_with_note(self.base_system[agent_id], note)
            message = BaseMessage.make_assistant_message(role_name="system", content=content)
            agent._original_system_message = message
            agent._system_message = message
            agent.init_messages()
            self.applied_note[agent_id] = note
            changed += 1
            if note and os.environ.get("MIROFISH_WORLD_DEBUG_PROMPTS") == "1":  # for the restart check only
                with open(os.path.join(self.sim_dir, "prompts_debug.jsonl"), "a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"agent_id": agent_id, "system_prompt": content}, ensure_ascii=False) + "\n")
        print(f"[World] memory notes applied to {changed} personas", flush=True)
        return changed

    # -------------------------------------------------------------- advance
    def _progress(self, command_id: str, **fields: Any) -> None:
        fields.update(command_id=command_id, updated=time.time())
        try:
            _write_json(os.path.join(self.sim_dir, PROGRESS_FILE), fields)
        except OSError:
            pass

    def _decide(self, batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        try:
            decisions, dropped = crowd.decide(batch, engine.CROWD_ACTIONS, scope_dir=self.world_dir)
        except Exception as error:  # noqa: BLE001 - a failed batch is dropped, the round goes on
            print(f"[World] crowd call failed: {error}", flush=True)
            decisions, dropped = [], len(batch)
        if dropped:
            usage.record_dropped(self.world_dir, dropped)
        return decisions

    async def _post_events(self, events: List[Dict[str, str]]) -> None:
        newswire = self.agent_graph.get_agent(self.newswire_id)
        posts = [ManualAction(action_type=ActionType.CREATE_POST,
                              action_args={"content": engine.event_post(e["kind"], e["text"])}) for e in events]
        await self.env.step({newswire: posts})

    async def _round(self, round_no: int, rng: random.Random, last_rowid: int) -> Dict[str, Any]:
        from oasis.social_agent.agent_action import SocialAction

        leader_ids = engine.select_leaders(self.leaders, rng)
        crowd_ids = engine.select_crowd(self.crowd, float(self.settings.get("act_share", 0.1)), rng)
        await self.env.platform.update_rec_table()
        feeds = engine.feeds_from_db(self.db_path, leader_ids + crowd_ids)
        notes = memory.load_notes(self.world_dir)
        inputs = [{"agent_id": a, "persona": self.personas.get(a, ""), "note": notes.get(str(a), ""),
                   "feed": feeds.get(a, [])} for a in crowd_ids]
        size = int(self.settings.get("crowd_batch", 8))
        answers = await asyncio.gather(*[asyncio.to_thread(self._decide, b) for b in engine.batches(inputs, size)])

        step: Dict[Any, Any] = {self.agent_graph.get_agent(a): LLMAction() for a in leader_ids}
        mapped = rejected = 0
        for decisions in answers:
            for decision in decisions:
                made = engine.decision_to_manual(decision)
                if made is None:
                    continue
                action, kwargs = made
                if not engine.check_against_oasis(action, kwargs, SocialAction):
                    rejected += 1
                    continue
                agent = self.agent_graph.get_agent(int(decision["agent_id"]))
                step[agent] = ManualAction(action_type=ActionType(action), action_args=kwargs)
                mapped += 1
        if rejected:
            usage.record_dropped(self.world_dir, rejected)
        await self.env.step(step)

        actual, last_rowid = fetch_new_actions_from_db(self.db_path, last_rowid, self.agent_names)
        await queue_round_digest(self.config, PLATFORM, round_no, actual)
        self.logger.log_round_start(round_no, round_no % 24)
        for item in actual:
            self.logger.log_action(round_num=round_no, agent_id=item["agent_id"], agent_name=item["agent_name"],
                                   action_type=item["action_type"], action_args=item["action_args"])
        self.logger.log_round_end(round_no, len(actual))
        persona_actions = [a for a in actual if a.get("agent_id") != self.newswire_id]
        await asyncio.to_thread(memory.update_notes, self.world_dir, engine.notes_actions(persona_actions, round_no),
                                feeds, round_no)
        return {"actions": actual, "last_rowid": last_rowid, "leaders": len(leader_ids), "crowd": len(crowd_ids),
                "manual": mapped}

    async def advance(self, command_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        start_round = int(args.get("start_round") or 0)
        rounds = max(1, int(args.get("rounds") or 1))
        events = [e for e in (args.get("events") or []) if isinstance(e, dict)]
        began = time.time()
        self.apply_notes()
        last_rowid = engine.max_trace_rowid(self.db_path)
        rng = random.Random(zlib.crc32(f"{self.settings.get('seed', 0)}:{start_round}".encode()))
        collected: List[Dict[str, Any]] = []
        totals = {"leaders": 0, "crowd": 0, "manual": 0}
        for i in range(rounds):
            round_no = start_round + 1 + i
            self._progress(command_id, stage="round", round=round_no, done=i, of=rounds, start_round=start_round)
            if i == 0 and events:
                await self._post_events(events)  # the news is in the feeds before the first round
            made = await self._round(round_no, rng, last_rowid)
            last_rowid = made["last_rowid"]
            collected.extend(made["actions"])
            for key in totals:
                totals[key] += made[key]
            self._progress(command_id, stage="round", round=round_no, done=i + 1, of=rounds, start_round=start_round)
        return {"start_round": start_round, "end_round": start_round + rounds, "rounds": rounds,
                "events": len(events), "actions": engine.count_actions(collected, [self.newswire_id]),
                "acted": totals, "seconds": round(time.time() - began, 2)}

    async def close(self) -> None:
        if self.env is not None:
            await self.env.close()


class WorldIPC(ParallelIPCHandler):
    """Upstream's IPC handler (interviews, close) plus the ``advance`` command."""

    def __init__(self, world: World):
        super().__init__(simulation_dir=world.sim_dir, reddit_env=world.env, reddit_agent_graph=world.agent_graph)
        self.world = world

    async def process_commands(self) -> bool:
        command = self.poll_command()
        if not command:
            return True
        command_id = command.get("command_id")
        command_type = command.get("command_type")
        if command_type == "advance":
            try:
                result = await self.world.advance(command_id, command.get("args") or {})
                self.send_response(command_id, "completed", result=result)
            except Exception as error:  # noqa: BLE001 - reported to the service, the process stays up
                print(f"[World] advance failed: {error!r}", flush=True)
                self.send_response(command_id, "failed", error=f"{type(error).__name__}: {error}"[:500])
            return True
        if command_type == "close":
            self.send_response(command_id, "completed", result={"message": "environment closing"})
            return False
        return await super().process_commands()


async def main() -> None:
    parser = argparse.ArgumentParser(description="MiroFish world: OASIS environment that stays alive between advances")
    parser.add_argument("--config", required=True, help="simulation_config.json in the world's simulation folder")
    args = parser.parse_args()
    rps._shutdown_event = asyncio.Event()
    shutdown = rps._shutdown_event
    if not os.path.exists(args.config):
        print(f"config not found: {args.config}")
        sys.exit(1)
    config = load_config(args.config)
    sim_dir = os.path.dirname(os.path.abspath(args.config))
    rps.init_logging_for_simulation(sim_dir)
    parent = os.getppid()

    world = World(config, args.config)
    await world.start()
    ipc = WorldIPC(world)
    ipc.update_status("alive")
    try:
        while not shutdown.is_set():
            if os.getppid() != parent:
                print("[World] the service is gone, leaving", flush=True)
                break
            if not await ipc.process_commands():
                break
            try:
                await asyncio.wait_for(shutdown.wait(), timeout=0.3)
                break
            except asyncio.TimeoutError:
                pass
    finally:
        ipc.update_status("stopped")
        await world.close()
        print("[World] closed", flush=True)


if __name__ == "__main__":
    rps.setup_signal_handlers()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except SystemExit:
        pass
    finally:
        try:
            from multiprocessing import resource_tracker
            resource_tracker._resource_tracker._stop()
        except Exception:
            pass
