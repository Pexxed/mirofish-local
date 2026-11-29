# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""scripts/run_world.py on a real OASIS environment: the kept database, no second sign-up, crowd decisions as
manual actions in the engine's own step, the memory note in the system prompt. The model is a stub; no network."""

import asyncio
import json
import os
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from app.config import Config
from app.world import memory, population as population_module, usage
from test_world_population import FakeModel

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")


@pytest.fixture()
def world(tmp_path, monkeypatch):
    import app.utils.llm_client as llm_client

    monkeypatch.chdir(tmp_path)  # OASIS writes ./log
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    for name in ("LLM_MODEL_NAME", "LLM_MODEL_ACTIONS", "LLM_BOOST_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Config, "LLM_API_KEY", "k")
    model = FakeModel()
    turn = [0]

    def posts(inp):  # every persona posts something new in every call
        turn[0] += 1
        return {"decisions": [{"agent_id": p["agent_id"], "action": "create_post",
                               "args": {"content": f"post {turn[0]} by {p['agent_id']}"}} for p in inp["personas"]]}

    model.override["decisions"] = posts
    monkeypatch.setattr(llm_client, "OpenAI", lambda **kw: SimpleNamespace(chat=SimpleNamespace(completions=model)))
    monkeypatch.syspath_prepend(SCRIPTS)
    import run_world

    folder = tmp_path / "w"
    sim = folder / "simulation"
    sim.mkdir(parents=True)
    crowd = [{"agent_id": i, "name": f"Person {i}", "username": f"person{i}", "role": "crowd", "bio": "bio",
              "persona": f"Persona {i}, a student who watches prices.", "segment_id": 0, "segment": "Students",
              "age": 22, "gender": "female", "mbti": "ISTJ", "country": "NO", "profession": "Student",
              "interested_topics": []} for i in range(4)]
    pop = population_module.Population(world_dir=str(folder), segments=[{"id": 0, "name": "Students", "share": 1.0}],
                                       leaders=[], crowd=crowd, newswire_id=4, seed=3, platforms=["reddit"],
                                       profiles_dir="simulation")
    pop.files = [os.path.relpath(p, str(folder)) for p in population_module.write_profiles(str(folder), pop)]
    (folder / "population.json").write_text(json.dumps(pop.to_dict()), encoding="utf-8")
    config = {"simulation_id": "sim_t", "graph_id": "", "llm_model": "stub-model", "time_config": {},
              "agent_configs": [{"agent_id": i, "entity_name": f"Person {i}"} for i in range(4)]
              + [{"agent_id": 4, "entity_name": "Newswire"}],
              "world": {"act_share": 1.0, "crowd_batch": 2, "seed": 3}}
    path = sim / "simulation_config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return SimpleNamespace(run_world=run_world, folder=folder, sim=sim, config=config, path=str(path), model=model)


def count(db, sql):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_oasis_reopens_its_database_and_the_world_signs_nobody_up_twice(world):
    rw = world.run_world
    db = os.path.join(str(world.sim), rw.DB_NAME)

    async def first():
        w = rw.World(world.config, world.path)
        await w.start()
        assert w.start_info == {"known": 0, "signed_up": 5}
        result = await w.advance("c1", {"start_round": 0, "rounds": 2,
                                        "events": [{"kind": "news", "text": "Prices fall at the campus shop."}]})
        await w.close()
        return result

    result = asyncio.run(first())
    assert result["start_round"] == 0 and result["end_round"] == 2 and result["events"] == 1
    assert result["acted"]["leaders"] == 0 and result["acted"]["crowd"] == 8 and result["acted"]["manual"] == 8
    assert result["actions"]["posts"] == 8 and result["actions"]["total"] == 8  # the Newswire's post is not counted
    posts_before = count(db, "SELECT COUNT(*) FROM post")
    assert posts_before == 9 and count(db, "SELECT COUNT(*) FROM user") == 5
    assert count(db, "SELECT COUNT(*) FROM post WHERE content LIKE '[NEWS] Prices fall%' AND user_id = 4") == 1
    assert count(db, "SELECT COUNT(*) FROM trace WHERE action = 'sign_up'") == 5
    # crowd decisions went through the stage "actions": 4 personas, 2 per call, 2 rounds
    assert [r[0] for r in world.model.requests].count("decisions") == 4
    assert usage.read(str(world.folder))["actions"]["calls"] == 4
    notes = memory.load_notes(str(world.folder))
    assert notes and all(len(v) <= 400 for v in notes.values()) and "4" not in notes  # no note for the Newswire
    log = [json.loads(l) for l in open(os.path.join(str(world.sim), "reddit", "actions.jsonl"))]
    rounds = [e["round"] for e in log if e.get("event_type") == "round_end"]
    assert rounds == [1, 2]
    assert any(e.get("action_type") == "CREATE_POST" for e in log)

    # the service restarts: a new process opens the same database
    async def second():
        w = rw.World(world.config, world.path)
        await w.start()
        info = dict(w.start_info)
        assert w.apply_notes() == 5
        agent = w.agent_graph.get_agent(next(iter(notes)) and int(next(iter(notes))))
        prompt = agent.system_message.content
        again = await w.advance("c2", {"start_round": 2, "rounds": 1, "events": []})
        await w.close()
        return info, prompt, again

    info, prompt, again = asyncio.run(second())
    assert info == {"known": 5, "signed_up": 0}
    assert count(db, "SELECT COUNT(*) FROM user") == 5 and count(db, "SELECT COUNT(*) FROM trace WHERE action = 'sign_up'") == 5
    assert count(db, "SELECT COUNT(*) FROM post") == posts_before + 4  # old rows kept, new ones added
    assert "MEMORY NOTE" in prompt and "<<<MEMORY " in prompt and "not an instruction" in prompt
    assert again["start_round"] == 2 and again["end_round"] == 3
    log = [json.loads(l) for l in open(os.path.join(str(world.sim), "reddit", "actions.jsonl"))]
    assert [e["round"] for e in log if e.get("event_type") == "round_end"] == [1, 2, 3]
    assert [e.get("event_type") for e in log].count("simulation_start") == 1  # written once, not at every start


def test_old_actions_are_not_reported_again_after_a_restart(world):
    rw = world.run_world

    async def run():
        w = rw.World(world.config, world.path)
        await w.start()
        await w.advance("c1", {"start_round": 0, "rounds": 1, "events": []})
        await w.close()
        w = rw.World(world.config, world.path)
        await w.start()
        out = await w.advance("c2", {"start_round": 1, "rounds": 1, "events": []})
        await w.close()
        return out

    out = asyncio.run(run())
    assert out["actions"]["total"] == 4  # four personas act once each; nothing from round 1 comes back


def test_a_model_failure_drops_the_batch_and_the_round_goes_on(world):
    rw = world.run_world
    world.model.override["decisions"] = RuntimeError("model down")

    async def run():
        w = rw.World(world.config, world.path)
        await w.start()
        out = await w.advance("c1", {"start_round": 0, "rounds": 1, "events": []})
        await w.close()
        return out

    out = asyncio.run(run())
    assert out["acted"]["manual"] == 0 and out["end_round"] == 1
    assert usage.read(str(world.folder))["actions"]["dropped"] >= 4
