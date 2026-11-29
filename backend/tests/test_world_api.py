# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""The world API, the store and the advance orchestration. Stub model, stand-in process, no network."""

import io
import json
import os
import signal
import threading
import time
from types import SimpleNamespace

import pytest

import app.local_graph.client as graph_client
from app import create_app
from app.config import Config
from app.local_graph.client import LocalZep
from app.local_graph.store import LocalGraphStore
from app.models.project import ProjectManager
from app.models.task import TaskManager
from app.services.simulation_manager import SimulationManager
from app.services.simulation_runner import SimulationRunner
from app.world import builder, runner, store, usage
from app.world import settings as world_settings
from test_world_population import ENTITIES, FakeModel

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_world_process.py")
SEED = b"# New Brew\nA cold brew coffee in a can. Price 3 euro. Sold in cafes and shops.\n"


def extractor(text, ontology):
    return {"entities": [{"name": f"Ent{abs(hash(text)) % 999}", "type": "", "summary": "x"}], "relations": []}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for name in ["LLM_MODEL_NAME", "LLM_MODEL_PERSONAS", "LLM_MODEL_ACTIONS", "LLM_MODEL_PULSE"] + list(
            world_settings.ENV.values()) + ["MIROFISH_PLATFORMS"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MIROFISH_WORLDS_DIR", str(tmp_path / "worlds"))
    monkeypatch.setenv("MIROFISH_WORLD_START_TIMEOUT", "30")
    sims = tmp_path / "simulations"
    sims.mkdir()
    monkeypatch.setattr(SimulationManager, "SIMULATION_DATA_DIR", str(sims))
    monkeypatch.setattr(SimulationRunner, "RUN_STATE_DIR", str(sims))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(runner, "SCRIPT", FAKE)
    zep = LocalZep(store=LocalGraphStore(str(tmp_path / "g.sqlite3")), extractor=extractor)
    monkeypatch.setattr(graph_client, "_CLIENT", zep)
    monkeypatch.setattr(graph_client, "_CLIENT_PID", os.getpid())
    import app.local_graph as local_graph
    import app.utils.llm_client as llm_client

    monkeypatch.setattr(local_graph, "resume_pending", lambda: None)
    monkeypatch.setattr(SimulationRunner, "register_cleanup", classmethod(lambda cls: None))
    model = FakeModel()
    monkeypatch.setattr(llm_client, "OpenAI", lambda **kw: SimpleNamespace(chat=SimpleNamespace(completions=model)))
    monkeypatch.setattr(Config, "LLM_API_KEY", "k")

    def fake_ontology(world_id, name, requirement, files, folder, report):
        report(5, "ontology", "fake")
        project = ProjectManager.create_project(name=name)
        project.simulation_requirement = requirement
        ProjectManager.save_project(project)
        store.update(world_id, ids={"project_id": project.project_id, "graph_id": None, "simulation_id": None})
        return project.project_id

    def fake_graph(world_id, project_id, name, folder, report):
        report(30, "graph", "fake")
        zep.graph.create(graph_id="g_test", name=name, description="d")
        project = ProjectManager.get_project(project_id)
        project.graph_id = "g_test"
        ProjectManager.save_project(project)
        ids = dict(store.load(world_id)["ids"], graph_id="g_test")
        store.update(world_id, ids=ids)
        usage.register_graph_scope("g_test", folder)
        return "g_test"

    monkeypatch.setattr(builder, "_ontology", fake_ontology)
    monkeypatch.setattr(builder, "_graph", fake_graph)
    from app.services.zep_entity_reader import ZepEntityReader

    monkeypatch.setattr(ZepEntityReader, "filter_defined_entities",
                        lambda self, graph_id, **kw: SimpleNamespace(entities=ENTITIES))
    seen = []
    original = TaskManager.update_task

    def spy(self, task_id, *a, **kw):
        if kw.get("progress_detail"):
            seen.append((task_id, kw["progress_detail"].get("stage")))
        return original(self, task_id, *a, **kw)

    monkeypatch.setattr(TaskManager, "update_task", spy)
    app = create_app()
    app.config.update(TESTING=True)
    store._ACTIVE.clear()
    yield SimpleNamespace(client=app.test_client(), model=model, zep=zep, sims=sims, stages=seen, tmp=tmp_path)
    for world_id in list(runner._procs):
        runner.stop_process(world_id, wait=3)
    store._ACTIVE.clear()
    zep.close()


def wait_task(client, task_id, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        data = client.get(f"/api/graph/task/{task_id}").get_json()["data"]
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.05)
    raise AssertionError("task did not finish")


def make_world(env, **settings):
    body = {"requirement": "Will students buy a canned cold brew?", "name": "Brew",
            "settings": json.dumps({"population": 12, "leaders_max": 3, "seed": 1, **settings}),
            "files": (io.BytesIO(SEED), "seed-newbrew.md")}
    response = env.client.post("/api/world", data=body, content_type="multipart/form-data")
    assert response.status_code == 200, response.get_json()
    data = response.get_json()["data"]
    assert data["world_id"].startswith("w_") and len(data["world_id"]) == 14
    task = wait_task(env.client, data["task_id"])
    assert task["status"] == "completed", task
    return data["world_id"], data["task_id"]


def advance(env, world_id, **body):
    response = env.client.post(f"/api/world/{world_id}/advance", json=body)
    return response


def run_advance(env, world_id, **body):
    response = advance(env, world_id, **body)
    assert response.status_code == 200, response.get_json()
    return wait_task(env.client, response.get_json()["data"]["task_id"])


# ------------------------------------------------------------------ store
def test_store_round_trip_ids_and_stage_machine(env):
    state = store.create("Name", "Req", {"population": 5})
    world_id = state["world_id"]
    assert store.valid_id(world_id) and not store.valid_id("w_xyz") and not store.valid_id("../x")
    assert store.load(world_id)["stage"] == "building" and store.load(world_id)["settings"] == {"population": 5}
    store.finish_build(world_id, True)
    assert store.claim_advance(world_id)["stage"] == "advancing"
    with pytest.raises(store.Conflict):
        store.claim_advance(world_id)
    assert store.pause(world_id)["pause_pending"] is True
    done = store.finish_advance(world_id, round_now=2, pulse={"round": 2})
    assert (done["stage"], done["round"], done["last_pulse"], done["pause_pending"]) == ("paused", 2, {"round": 2}, False)
    with pytest.raises(store.Conflict):
        store.claim_advance(world_id)
    assert store.resume(world_id)["stage"] == "ready"
    store.append_pulse(world_id, {"round": 1})
    store.append_pulse(world_id, {"round": 2})
    assert [p["round"] for p in store.read_pulses(world_id)] == [1, 2]
    store.delete(world_id)
    with pytest.raises(store.NotFound):
        store.load(world_id)


def test_store_repairs_stages_a_dead_process_left(env):
    a = store.create("A", "r", {})["world_id"]
    store._ACTIVE.clear()  # a restart: nothing runs in this process
    assert store.recover(a)["stage"] == "failed" and "restart" in store.load(a)["error"]
    b = store.create("B", "r", {})["world_id"]
    store.finish_build(b, True)
    store.claim_advance(b)
    store._ACTIVE.clear()
    state = store.recover(b)
    assert state["stage"] == "ready" and "restart" in state["error"]
    store.claim_advance(b)  # usable again


@pytest.mark.parametrize("body", [
    {"rounds": 0}, {"rounds": 6}, {"rounds": "2"}, {"rounds": True}, {"rounds": 1.5}, [],
    {"events": [{"kind": "news", "text": "x"}] * 6},
    {"events": [{"kind": "gossip", "text": "x"}]}, {"events": [{"kind": "news", "text": "x" * 501}]},
    {"events": [{"kind": "news", "text": "  "}]}, {"events": ["news"]}, {"events": "news"},
    {"seeds": [{"name": "a", "text": "t"}] * 3}, {"seeds": [{"name": "a", "text": "t" * 6001}]},
    {"seeds": [{"name": "a"}]}, {"seeds": [5]},
])
def test_validate_advance_rejects(body):
    with pytest.raises(store.Invalid):
        store.validate_advance(body)


def test_validate_advance_accepts_limits():
    out = store.validate_advance({"rounds": 5, "events": [{"kind": k, "text": "t" * 500} for k in store.EVENT_KINDS],
                                  "seeds": [{"name": "n", "text": "s" * 6000}, "plain text"]})
    assert out["rounds"] == 5 and len(out["events"]) == 5 and out["seeds"][1] == {"name": "seed", "text": "plain text"}
    assert store.validate_advance({}) == {"rounds": 1, "events": [], "seeds": []}


# ------------------------------------------------------------------ create
def test_create_validation(env):
    c = env.client
    post = lambda **kw: c.post("/api/world", data=kw, content_type="multipart/form-data")  # noqa: E731
    assert post(files=(io.BytesIO(SEED), "a.md")).status_code == 400  # no requirement
    assert post(requirement="r").status_code == 400  # no file
    assert post(requirement="r", files=(io.BytesIO(b"x"), "a.exe")).status_code == 400
    assert post(requirement="r", files=(io.BytesIO(b"x" * 300000), "a.md")).status_code == 400
    assert post(requirement="r", settings="[1]", files=(io.BytesIO(SEED), "a.md")).status_code == 400
    assert post(requirement="r", settings="{bad", files=(io.BytesIO(SEED), "a.md")).status_code == 400
    assert not os.path.isdir(store.root()) or os.listdir(store.root()) == []  # nothing left behind


def test_build_reports_stages_and_writes_the_world(env):
    world_id, task_id = make_world(env)
    stages = [s for t, s in env.stages if t == task_id]
    order = [s for i, s in enumerate(stages) if s not in stages[:i]]
    assert order == ["ontology", "graph", "population", "config", "environment"]
    data = env.client.get(f"/api/world/{world_id}").get_json()["data"]
    assert (data["stage"], data["round"], data["last_pulse"], data["error"]) == ("ready", 0, None, None)
    assert data["population"]["total"] == 12 and data["population"]["leaders"] == 3
    assert data["population"]["segments"] and set(data["population"]["segments"][0]) == {"id", "name", "share"}
    assert data["ids"]["project_id"].startswith("proj_") and data["ids"]["graph_id"] == "g_test"
    sim_id = data["ids"]["simulation_id"]
    assert sim_id.startswith("sim_")
    folder = store.world_dir(world_id)
    for name in ("world.json", "population.json", "usage.json"):
        assert os.path.isfile(os.path.join(folder, name)), name
    for name in ("simulation_config.json", "reddit_profiles.json", "state.json"):
        assert os.path.isfile(os.path.join(folder, "simulation", name)), name
    link = env.sims / sim_id
    assert link.is_symlink() and os.path.samefile(link, os.path.join(folder, "simulation"))
    config = json.load(open(os.path.join(folder, "simulation", "simulation_config.json")))
    assert config["graph_id"] == "g_test" and config["simulation_id"] == sim_id
    assert [a["role"] for a in config["agent_configs"]].count("leader") == 3 and config["agent_configs"][-1]["role"] == "newswire"
    assert data["usage"]["personas"]["calls"] >= 3  # segments, leaders, crowd
    assert runner.alive(world_id)
    # the upstream route sees the world's simulation
    assert env.client.get(f"/api/simulation/{sim_id}").status_code == 200
    # the default platform list is reduced to reddit
    assert data["settings"]["platforms"] == ["reddit"]


def test_failed_build_marks_the_world_failed(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(builder, "_graph", boom)
    response = env.client.post("/api/world", data={"requirement": "r", "files": (io.BytesIO(SEED), "a.md")},
                               content_type="multipart/form-data")
    data = response.get_json()["data"]
    task = wait_task(env.client, data["task_id"])
    assert task["status"] == "failed" and "model down" in task["error"]
    world = env.client.get(f"/api/world/{data['world_id']}").get_json()["data"]
    assert world["stage"] == "failed" and "model down" in world["error"]
    assert env.client.post(f"/api/world/{data['world_id']}/advance", json={}).status_code == 409


# ------------------------------------------------------------------ errors
def test_unknown_world_and_bad_ids(env):
    c = env.client
    for path, method in [("", "get"), ("/pulses", "get"), ("/export", "get"), ("/pause", "post"), ("/resume", "post"),
                         ("", "delete"), ("/advance", "post"), ("/report", "post")]:
        for world_id in ("w_000000000000", "nope", "w_..%2f..%2fx"):
            r = getattr(c, method)(f"/api/world/{world_id}{path}")
            assert r.status_code == 404, (method, path, world_id, r.status_code)
            if world_id != "w_..%2f..%2fx":  # that path matches no route at all
                assert r.get_json()["success"] is False


def test_advance_validation_errors_are_400(env):
    world_id, _ = make_world(env)
    for body in ({"rounds": 9}, {"events": [{"kind": "x", "text": "t"}]}, {"seeds": [{"name": "n", "text": "t" * 7000}]}):
        r = advance(env, world_id, **body)
        assert r.status_code == 400 and r.get_json()["error"]
    assert env.client.post(f"/api/world/{world_id}/advance", data="not json", content_type="text/plain").status_code == 400
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["stage"] == "ready"  # nothing was claimed


# ------------------------------------------------------------------ advance
def test_advance_runs_seeds_events_rounds_and_a_pulse(env):
    world_id, _ = make_world(env)
    sim = os.path.join(store.world_dir(world_id), "simulation")
    task = run_advance(env, world_id, rounds=2, events=[{"kind": "price", "text": "Price drops to 2 euro."}],
                       seeds=[{"name": "Review", "text": "A blogger loved the taste. " * 20}])
    assert task["status"] == "completed", task
    result = task["result"]
    assert result["round"] == 2 and result["seeds_added"] >= 1 and result["pulse"]["method"] == "pulse"
    assert result["pulse"]["round"] == 2 and result["pulse"]["actions"]["total"] == 6
    stages = [s for t, s in env.stages if t == task["task_id"]]
    assert "seeds" in stages and "rounds" in stages and "pulse" in stages
    sent = [json.loads(l) for l in open(os.path.join(sim, "fake_advances.jsonl"))]
    assert sent == [{"start_round": 0, "rounds": 2, "events": [{"kind": "price", "text": "Price drops to 2 euro."}]}]
    # the seed went into the same graph as episodes marked seed
    episodes = env.zep.store.all_episodes("g_test")
    seeds = [e for e in episodes if e["metadata"].get("origin") == "seed"]
    assert seeds and all(e["metadata"]["seed_name"] == "Review" and e["metadata"]["round"] == 1 for e in seeds)
    assert all(e["processed"] for e in seeds)  # the advance waited until they were read
    world = env.client.get(f"/api/world/{world_id}").get_json()["data"]
    assert world["stage"] == "ready" and world["round"] == 2 and world["last_pulse"]["round"] == 2
    assert world["usage"]["pulse"]["calls"] >= 2  # 12 sampled personas, 6 per call
    pulses = env.client.get(f"/api/world/{world_id}/pulses").get_json()["data"]["pulses"]
    assert [p["round"] for p in pulses] == [2]
    assert {"simulation_id", "method", "round", "sample", "asked", "answered", "answers", "actions", "created_at"} <= set(pulses[0])
    # the next advance continues the count
    run_advance(env, world_id, rounds=1)
    sent = [json.loads(l) for l in open(os.path.join(sim, "fake_advances.jsonl"))]
    assert sent[1]["start_round"] == 2
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["round"] == 3
    assert [p["round"] for p in env.client.get(f"/api/world/{world_id}/pulses").get_json()["data"]["pulses"]] == [2, 3]
    # run_state.json lets the upstream routes see it
    status = env.client.get(f"/api/simulation/{world['ids']['simulation_id']}/run-status").get_json()["data"]
    assert status["runner_status"] == "completed" and status["current_round"] == 3


def test_one_advance_at_a_time_pause_and_resume(env):
    world_id, _ = make_world(env)
    sim = os.path.join(store.world_dir(world_id), "simulation")
    open(os.path.join(sim, "fake_slow"), "w").write("1.5")
    first = advance(env, world_id, rounds=1)
    assert first.status_code == 200
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["stage"] == "advancing"
    second = advance(env, world_id, rounds=1)
    assert second.status_code == 409 and "already running" in second.get_json()["error"]
    paused = env.client.post(f"/api/world/{world_id}/pause").get_json()["data"]
    assert paused == {"stage": "advancing", "pause_pending": True}  # a running advance finishes
    assert wait_task(env.client, first.get_json()["data"]["task_id"])["status"] == "completed"
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["stage"] == "paused"
    blocked = advance(env, world_id, rounds=1)
    assert blocked.status_code == 409 and "paused" in blocked.get_json()["error"]
    assert env.client.post(f"/api/world/{world_id}/resume").get_json()["data"]["stage"] == "ready"
    os.remove(os.path.join(sim, "fake_slow"))
    assert run_advance(env, world_id, rounds=1)["status"] == "completed"
    # pause on a ready world is immediate; pause on a paused world is fine; resume on a ready world is a no-op
    assert env.client.post(f"/api/world/{world_id}/pause").get_json()["data"]["stage"] == "paused"
    assert env.client.post(f"/api/world/{world_id}/pause").get_json()["data"]["stage"] == "paused"
    assert env.client.post(f"/api/world/{world_id}/resume").get_json()["data"]["stage"] == "ready"
    assert env.client.post(f"/api/world/{world_id}/resume").get_json()["data"]["stage"] == "ready"


def test_pause_and_resume_while_building_are_409(env):
    state = store.create("B", "r", {})
    assert env.client.post(f"/api/world/{state['world_id']}/pause").status_code == 409
    assert env.client.post(f"/api/world/{state['world_id']}/resume").status_code == 409


def test_failed_advance_keeps_the_world_usable(env):
    world_id, _ = make_world(env)
    sim = os.path.join(store.world_dir(world_id), "simulation")
    open(os.path.join(sim, "fake_fail"), "w").write("1")
    task = run_advance(env, world_id, rounds=1)
    assert task["status"] == "failed" and "model is down" in task["error"]
    world = env.client.get(f"/api/world/{world_id}").get_json()["data"]
    assert world["stage"] == "ready" and world["round"] == 0 and "model is down" in world["error"]
    os.remove(os.path.join(sim, "fake_fail"))
    assert run_advance(env, world_id, rounds=1)["status"] == "completed"
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["error"] is None


def test_restart_starts_the_process_again_and_the_round_count_continues(env):
    world_id, _ = make_world(env)
    sim = os.path.join(store.world_dir(world_id), "simulation")
    run_advance(env, world_id, rounds=2)
    first_pid = runner._procs[world_id].pid
    # the service dies: its process handles are gone, the child is gone, the stage says advancing
    proc = runner._procs.pop(world_id)
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    store.update(world_id, stage="advancing")
    store._ACTIVE.clear()
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["stage"] == "ready"  # repaired on load
    task = run_advance(env, world_id, rounds=1, events=[{"kind": "news", "text": "A review appeared."}])
    assert task["status"] == "completed" and task["result"]["round"] == 3
    starts = open(os.path.join(sim, "fake_starts.log")).read().split()
    assert len(starts) == 2 and runner._procs[world_id].pid != first_pid
    sent = [json.loads(l) for l in open(os.path.join(sim, "fake_advances.jsonl"))]
    assert sent[-1]["start_round"] == 2 and sent[-1]["events"][0]["kind"] == "news"


def test_the_process_dying_mid_advance_fails_the_task_and_the_next_advance_restarts_it(env):
    world_id, _ = make_world(env)
    sim = os.path.join(store.world_dir(world_id), "simulation")
    open(os.path.join(sim, "fake_die"), "w").write("1")
    task = run_advance(env, world_id, rounds=1)
    assert task["status"] == "failed" and "died" in task["error"]
    assert env.client.get(f"/api/world/{world_id}").get_json()["data"]["stage"] == "ready"
    os.remove(os.path.join(sim, "fake_die"))
    assert run_advance(env, world_id, rounds=1)["status"] == "completed"
    assert len(open(os.path.join(sim, "fake_starts.log")).read().split()) == 2


# ------------------------------------------------------------------ export, delete, report
def test_export_has_what_judging_needs(env):
    world_id, _ = make_world(env)
    sim = os.path.join(store.world_dir(world_id), "simulation")
    os.makedirs(os.path.join(sim, "reddit"), exist_ok=True)
    with open(os.path.join(sim, "reddit", "actions.jsonl"), "w") as handle:
        handle.write(json.dumps({"event_type": "round_start", "round": 1}) + "\n")
        handle.write(json.dumps({"round": 1, "agent_id": 0, "agent_name": "A", "action_type": "CREATE_POST",
                                 "action_args": {"content": "hello there"}}) + "\n")
    run_advance(env, world_id, rounds=1)
    data = env.client.get(f"/api/world/{world_id}/export").get_json()["data"]
    assert {"world_id", "stage", "round", "ids", "settings", "graph", "population", "actions", "pulses", "usage",
            "report_id", "actions_total"} <= set(data)
    assert data["graph"]["graph_id"] == "g_test" and "stats" in data["graph"] and "nodes" in data["graph"]
    assert data["population"]["total"] == 12 and data["actions"][0]["action_args"]["content"] == "hello there"
    assert len(data["actions"]) == 1 and len(data["pulses"]) == 1 and data["report_id"] is None
    assert data["usage"]["pulse"]["calls"] >= 1


def test_delete_removes_folder_process_graph_project_and_link(env):
    world_id, _ = make_world(env)
    data = env.client.get(f"/api/world/{world_id}").get_json()["data"]
    proc = runner._procs[world_id]
    folder = store.world_dir(world_id)
    sim_id, project_id = data["ids"]["simulation_id"], data["ids"]["project_id"]
    assert env.client.delete(f"/api/world/{world_id}").get_json()["data"] == {"deleted": True}
    assert not os.path.exists(folder)
    assert not os.path.lexists(env.sims / sim_id)
    assert ProjectManager.get_project(project_id) is None
    assert not env.zep.store.graph_exists("g_test")
    proc.wait(timeout=10)
    assert proc.poll() is not None and world_id not in runner._procs
    assert env.client.get(f"/api/world/{world_id}").status_code == 404
    assert env.client.delete(f"/api/world/{world_id}").status_code == 404


def test_report_is_on_request_only_english_and_counted_in_the_world(env, monkeypatch):
    import app.services.report_agent as report_agent
    import app.world.report as world_report

    monkeypatch.setattr(report_agent.ReportManager, "REPORTS_DIR", str(env.tmp / "reports"))
    monkeypatch.setattr(world_report, "local_graph_search", lambda graph_id: (lambda q: ["Students like cold brew"]))
    env.model.override["report_plan"] = lambda inp: {"title": "Brew report", "summary": "One line.", "sections": [
        {"title": "Price", "query": "price cheap"}, {"title": "Taste", "query": "taste flavour"}]}
    env.model.override["report_section"] = lambda inp: "People find the price fair."
    world_id, _ = make_world(env)
    run_advance(env, world_id, rounds=1)
    assert "report_plan" not in env.model.markers()  # nothing was written by building or advancing
    response = env.client.post(f"/api/world/{world_id}/report")
    data = response.get_json()["data"]
    assert response.status_code == 200 and data["report_id"].startswith("report_")
    task = wait_task(env.client, data["task_id"])
    assert task["status"] == "completed" and task["result"]["report_id"] == data["report_id"]
    markers = env.model.markers()
    assert markers.count("report_plan") == 1 and markers.count("report_section") == 2
    plan_prompt = [r for r in env.model.requests if r[0] == "report_plan"][0][2]
    assert "English" in plan_prompt[-1]["content"] and "English" in plan_prompt[0]["content"]
    full = open(env.tmp / "reports" / data["report_id"] / "full_report.md", encoding="utf-8").read()
    assert full.startswith("# Brew report") and "## Price" in full and "People find the price fair." in full
    world = env.client.get(f"/api/world/{world_id}").get_json()["data"]
    assert world["report_id"] == data["report_id"]
    assert world["usage"]["report"]["calls"] == 3
    assert env.client.get(f"/api/world/{world_id}/export").get_json()["data"]["report_id"] == data["report_id"]


def test_report_is_refused_while_advancing_or_building(env):
    state = store.create("B", "r", {})
    assert env.client.post(f"/api/world/{state['world_id']}/report").status_code == 409


def test_meta_lists_the_world_capability(env):
    assert "world" in env.client.get("/api/meta").get_json()["data"]["capabilities"]
