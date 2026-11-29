# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""The world's simulation process and the advance (design note 13.1).

``scripts/run_world.py`` keeps one OASIS environment alive per world and waits for commands in the
upstream IPC folders. This module starts it (again, on the kept database, after a restart of the
service), sends it ``advance``, and does the parts that belong to the service: new seeds go into the
same graph as episodes marked ``seed``, then the process runs the events and rounds, then the pulse is
taken and stored.

``SCRIPT`` is the script that is started; tests replace it with a stand-in that speaks the same IPC.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from . import models, store, usage
from .settings import resolve

logger = logging.getLogger("mirofish.world")

SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "run_world.py"))
CONFIG_NAME = "simulation_config.json"
PID_FILE = "world_process.json"
STATUS_FILE = "env_status.json"
PROGRESS_FILE = "advance_progress.json"
Report = Callable[[int, str, str], None]  # (progress 0..100, stage, message)

_procs: Dict[str, subprocess.Popen] = {}
_proc_lock = threading.RLock()


class ProcessError(RuntimeError):
    """The world's process did not start, died, or answered with a failure."""


def _env_number(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


def start_timeout() -> float:
    return _env_number("MIROFISH_WORLD_START_TIMEOUT", 180)


def advance_timeout() -> float:
    return _env_number("MIROFISH_WORLD_ADVANCE_TIMEOUT", 3600)


def _paths(world_id: str) -> Dict[str, str]:
    sim = store.simulation_dir(world_id)
    return {"sim": sim, "config": os.path.join(sim, CONFIG_NAME), "status": os.path.join(sim, STATUS_FILE),
            "commands": os.path.join(sim, "ipc_commands"), "responses": os.path.join(sim, "ipc_responses"),
            "pid": os.path.join(sim, PID_FILE), "log": os.path.join(sim, "simulation.log"),
            "progress": os.path.join(sim, PROGRESS_FILE)}


def _read_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _log_tail(path: str, chars: int = 600) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()[-chars:].strip()
    except OSError:
        return ""


# ------------------------------------------------------------------ the process
def _pid_is_ours(pid: int) -> bool:
    """True when ``pid`` is a running run_world.py (never signal an unrelated process)."""
    try:
        out = subprocess.run(["ps", "-p", str(int(pid)), "-o", "command="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return out.returncode == 0 and os.path.basename(SCRIPT) in out.stdout


def _kill_group(pid: int, wait: float = 10.0, proc: Optional[subprocess.Popen] = None) -> None:
    """SIGTERM to the process group, SIGKILL after ``wait`` seconds. Pass ``proc`` for a child (it is reaped)."""
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        return
    if proc is not None:
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            pass
    else:
        end = time.time() + wait
        while time.time() < end:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.2)
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
    if proc is not None:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def kill_orphan(world_id: str) -> bool:
    """A process of this world left by an earlier service (its pid file says so) is stopped before a new one starts."""
    info = _read_json(_paths(world_id)["pid"])
    pid = info.get("pid") if info else None
    if isinstance(pid, int) and pid > 1 and _pid_is_ours(pid):
        logger.warning("stopping the left-over process %s of world %s", pid, world_id)
        _kill_group(pid)
        return True
    return False


def alive(world_id: str) -> bool:
    with _proc_lock:
        proc = _procs.get(world_id)
        if proc is None or proc.poll() is not None:
            return False
    status = _read_json(_paths(world_id)["status"])
    return bool(status and status.get("status") == "alive")


def start_process(world_id: str) -> int:
    """Start the world's process on the kept database and wait until it reports ``alive``."""
    with _proc_lock:
        if alive(world_id):
            return _procs[world_id].pid
        paths = _paths(world_id)
        if not os.path.isfile(paths["config"]):
            raise ProcessError("the world has no simulation configuration")
        old = _procs.pop(world_id, None)
        if old is not None and old.poll() is None:
            _kill_group(old.pid, proc=old)
        kill_orphan(world_id)
        for path in (paths["status"], paths["progress"]):
            try:
                os.remove(path)
            except OSError:
                pass
        for folder in (paths["commands"], paths["responses"]):  # commands of a dead process must not run later
            os.makedirs(folder, exist_ok=True)
            for name in os.listdir(folder):
                try:
                    os.remove(os.path.join(folder, name))
                except OSError:
                    pass
        env = os.environ.copy()
        env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})
        env.update(models.stage_env())
        if os.environ.get("MIROFISH_ALLOW_DOWNLOADS") != "1":
            env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1"})
            env.pop("AGENTOPS_API_KEY", None)
        log = open(paths["log"], "a", encoding="utf-8")
        log.write(f"\n=== start {store.now()} ===\n")
        log.flush()
        proc = subprocess.Popen([sys.executable, SCRIPT, "--config", paths["config"]], cwd=paths["sim"],
                                stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        log.close()
        _procs[world_id] = proc
        with open(paths["pid"], "w", encoding="utf-8") as handle:
            json.dump({"pid": proc.pid, "started": store.now()}, handle)
    end = time.time() + start_timeout()
    while time.time() < end:
        if proc.poll() is not None:
            raise ProcessError(f"the world's process exited with code {proc.returncode}: {_log_tail(paths['log'])}")
        status = _read_json(paths["status"])
        if status and status.get("status") == "alive":
            return proc.pid
        time.sleep(0.3)
    _kill_group(proc.pid, proc=proc)
    raise ProcessError(f"the world's process did not come up in {int(start_timeout())} s: {_log_tail(paths['log'])}")


def stop_process(world_id: str, wait: float = 20.0) -> None:
    """Ask the process to close, then stop it if it does not."""
    with _proc_lock:
        proc = _procs.pop(world_id, None)
    if proc is not None and proc.poll() is None:
        try:
            send(world_id, "close", {}, timeout=min(wait, 15.0), proc=proc)
        except Exception:  # noqa: BLE001 - the group is stopped next
            pass
        try:
            proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            _kill_group(proc.pid, proc=proc)
    try:
        kill_orphan(world_id)
    except Exception:  # noqa: BLE001
        pass


def shutdown_all() -> None:
    with _proc_lock:
        procs = list(_procs.items())
        _procs.clear()
    for _, proc in procs:
        if proc.poll() is None:
            _kill_group(proc.pid, wait=5.0, proc=proc)


atexit.register(shutdown_all)


# ------------------------------------------------------------------ IPC
def send(world_id: str, command_type: str, args: Dict[str, Any], timeout: float,
         proc: Optional[subprocess.Popen] = None, on_tick: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
    """Write a command into the IPC folder and wait for its response (the files of upstream's protocol)."""
    paths = _paths(world_id)
    command_id = str(uuid.uuid4())
    os.makedirs(paths["commands"], exist_ok=True)
    os.makedirs(paths["responses"], exist_ok=True)
    command_file = os.path.join(paths["commands"], f"{command_id}.json")
    response_file = os.path.join(paths["responses"], f"{command_id}.json")
    with open(command_file, "w", encoding="utf-8") as handle:
        json.dump({"command_id": command_id, "command_type": command_type, "args": args,
                   "timestamp": store.now()}, handle, ensure_ascii=False)
    proc = proc or _procs.get(world_id)
    end = time.time() + timeout
    while time.time() < end:
        response = _read_json(response_file)
        if response is not None:
            for path in (command_file, response_file):
                try:
                    os.remove(path)
                except OSError:
                    pass
            if response.get("status") != "completed":
                raise ProcessError(str(response.get("error") or "the command failed"))
            return response.get("result") or {}
        if proc is not None and proc.poll() is not None:
            raise ProcessError(f"the world's process died (code {proc.returncode}): {_log_tail(paths['log'])}")
        if on_tick:
            on_tick()
        time.sleep(0.4)
    try:
        os.remove(command_file)
    except OSError:
        pass
    raise ProcessError(f"the world's process did not answer {command_type} in {int(timeout)} s")


def interview(world_id: str, interviews: List[Dict[str, Any]], timeout: float = 120.0) -> Dict[str, Any]:
    """Batch interview through the live process (starts it first when it is gone)."""
    start_process(world_id)
    return send(world_id, "batch_interview", {"interviews": interviews, "platform": "reddit"}, timeout)


# ------------------------------------------------------------------ seeds
def add_seeds(world_id: str, seeds: List[Dict[str, str]], round_num: int, report: Report,
              wait_seconds: Optional[float] = None) -> int:
    """New seed texts are extracted into the same graph as episodes marked ``seed``; waits until they are read."""
    if not seeds:
        return 0
    from ..config import Config
    from ..local_graph.client import get_local_zep
    from ..services.text_processor import TextProcessor

    state = store.load(world_id)
    graph_id = (state.get("ids") or {}).get("graph_id")
    if not graph_id:
        raise ProcessError("the world has no graph")
    usage.register_graph_scope(graph_id, store.world_dir(world_id))
    client = get_local_zep()
    uuids: List[str] = []
    for seed in seeds:
        chunks = TextProcessor.split_text(seed["text"], chunk_size=Config.DEFAULT_CHUNK_SIZE,
                                          overlap=min(Config.DEFAULT_CHUNK_OVERLAP, Config.DEFAULT_CHUNK_SIZE // 4))
        for index, chunk in enumerate(chunks):
            episode = client.graph.add(
                graph_id=graph_id, data=chunk, type="text", source_description=f"seed: {seed['name']}",
                metadata={"origin": "seed", "kind": "seed", "seed_name": seed["name"], "round": round_num,
                          "chunk": index})
            uuids.append(getattr(episode, "uuid_", None) or getattr(episode, "uuid", None))
    pending = {u for u in uuids if u}
    limit = time.time() + (wait_seconds if wait_seconds is not None else _env_number("MIROFISH_WORLD_SEED_WAIT", 300))
    total = max(1, len(pending))
    while pending and time.time() < limit:
        for episode_id in list(pending):
            try:
                episode = client.graph.episode.get(uuid_=episode_id)
            except Exception:  # noqa: BLE001
                continue
            if getattr(episode, "processed", False):
                pending.discard(episode_id)
        report(10 + int(25 * (total - len(pending)) / total), "seeds", f"{total - len(pending)} of {total} seed chunks read")
        if pending:
            time.sleep(0.5)
    if pending:
        logger.warning("world %s: %d seed chunks are still being read; the advance goes on", world_id, len(pending))
    return len(uuids)


# ------------------------------------------------------------------ run_state.json for the upstream pages
def write_run_state(world_id: str, running: bool, round_now: int, actions_total: int = 0) -> None:
    """Keep ``run_state.json`` of the simulation current so the upstream routes and embed pages see the world."""
    try:
        from ..services.simulation_runner import RunnerStatus, SimulationRunner, SimulationRunState

        state = store.load(world_id)
        sim_id = (state.get("ids") or {}).get("simulation_id")
        if not sim_id:
            return
        run = SimulationRunState(
            simulation_id=sim_id, runner_status=RunnerStatus.RUNNING if running else RunnerStatus.COMPLETED,
            current_round=round_now, total_rounds=max(round_now, 1), reddit_current_round=round_now,
            reddit_running=running, reddit_completed=not running, reddit_actions_count=actions_total,
            started_at=state.get("created_at"), completed_at=None if running else store.now())
        SimulationRunner._save_run_state(run)
        SimulationRunner._sync_simulation_status(sim_id, run.runner_status)
    except Exception:  # noqa: BLE001 - a projection for other pages; never breaks an advance
        logger.debug("could not write run_state.json for %s", world_id, exc_info=True)


# ------------------------------------------------------------------ the advance
def execute_advance(world_id: str, body: Dict[str, Any], report: Report,
                    pulse_fn: Optional[Callable[..., Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Seeds -> process (events, rounds, digests, notes) -> pulse. The world must be claimed (``claim_advance``).

    Ends with ``store.finish_advance`` in every case; an error leaves the world ``ready`` with ``error`` set
    and is raised again for the task.
    """
    try:
        state = store.load(world_id)
        start_round = int(state.get("round") or 0)
        settings = dict(state.get("settings") or {})
        folder = store.world_dir(world_id)
        sim_id = (state.get("ids") or {}).get("simulation_id")
        report(3, "start", "starting the world's process" if not alive(world_id) else "the world's process is alive")
        write_run_state(world_id, True, start_round, int(state.get("actions_total") or 0))
        start_process(world_id)
        report(8, "seeds", "reading new seeds" if body["seeds"] else "no new seeds")
        added = add_seeds(world_id, body["seeds"], start_round + 1, report)

        def tick() -> None:
            info = _read_json(_paths(world_id)["progress"]) or {}
            of = max(1, int(info.get("of") or body["rounds"]))
            report(40 + int(45 * int(info.get("done") or 0) / of), "rounds",
                   f"round {int(info.get('round') or start_round + 1)} of {start_round + body['rounds']}")

        report(40, "rounds", f"running {body['rounds']} round(s)")
        result = send(world_id, "advance", {"start_round": start_round, "rounds": body["rounds"],
                                            "events": body["events"]}, advance_timeout(), on_tick=tick)
        end_round = int(result.get("end_round") or start_round + body["rounds"])
        report(88, "pulse", "asking the sample of personas")
        take = pulse_fn
        if take is None:
            from .pulse import take_pulse as take
        pulse_settings = dict(settings, simulation_id=sim_id)
        pulse = take(folder, end_round, pulse_settings, actions=result.get("actions"), scope_dir=folder)
        store.append_pulse(world_id, pulse)
        total = int(state.get("actions_total") or 0) + int((result.get("actions") or {}).get("total") or 0)
        store.update(world_id, actions_total=total)
        store.finish_advance(world_id, round_now=end_round, pulse=pulse)
        write_run_state(world_id, False, end_round, total)
        report(100, "done", "advance finished")
        return {"world_id": world_id, "round": end_round, "seeds_added": added, "events": len(body["events"]),
                "actions": result.get("actions"), "acted": result.get("acted"), "pulse": pulse}
    except Exception as error:
        logger.error("advance of world %s failed: %s", world_id, error)
        try:
            store.finish_advance(world_id, error=str(error)[:500])
            write_run_state(world_id, False, int(store.load(world_id).get("round") or 0))
        except store.WorldError:
            pass  # deleted meanwhile
        raise


def effective_settings(state: Dict[str, Any]) -> Dict[str, Any]:
    return resolve(state.get("settings"), state.get("requirement") or "")
