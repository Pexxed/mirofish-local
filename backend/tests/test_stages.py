# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Model per stage, usage per stage, round digests, graph stats, the three endpoints, extraction prompt,
graph debug dump. No network: the OpenAI client is a stub."""

import json
import os
import threading
import time
from types import SimpleNamespace

import pytest

from app import create_app
from app.config import Config
from app.local_graph import extract
from app.local_graph.client import LocalZep
from app.local_graph.store import LocalGraphStore
from app.models.project import ProjectManager
from app.services.simulation_manager import SimulationManager
from app.services.simulation_runner import SimulationRunner
from app.world import digests, graph_stats, models, usage
from app.world.llm import chat_json_stage, chat_stage

STAGE_VARS = ["LLM_MODEL_NAME"] + [models.env_name(s) for s in models.STAGES]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in STAGE_VARS + ["MIROFISH_ROUND_DIGESTS", "MIROFISH_GRAPH_DEBUG"]:
        monkeypatch.delenv(name, raising=False)


# ------------------------------------------------------------------ models
def test_model_for_fallbacks(monkeypatch):
    assert models.model_for("pulse") == models.DEFAULT_MODEL
    monkeypatch.setenv("LLM_MODEL_NAME", "base")
    assert all(models.model_for(s) == "base" for s in models.STAGES)
    monkeypatch.setenv("LLM_MODEL_PULSE", " haiku ")
    assert models.model_for("pulse") == "haiku"
    assert models.model_for("report") == "base"
    monkeypatch.setenv("LLM_MODEL_REPORT", "   ")  # blank counts as unset
    assert models.model_for("report") == "base"
    with pytest.raises(ValueError):
        models.model_for("nope")


def test_stage_env(monkeypatch):
    assert models.stage_env() == {}
    monkeypatch.setenv("LLM_MODEL_ACTIONS", "sonnet")
    monkeypatch.setenv("LLM_MODEL_NAME", "base")
    assert models.stage_env() == {"LLM_MODEL_ACTIONS": "sonnet", "LLM_MODEL_NAME": "base"}
    assert models.env_name("extraction") == "LLM_MODEL_EXTRACTION"


# ------------------------------------------------------------------ usage
def test_usage_record_read(tmp_path):
    folder = str(tmp_path / "scope")
    usage.record(folder, "extraction", "haiku", {"usage": {"prompt_tokens": 10, "completion_tokens": 4}}, 120.7)
    usage.record(folder, "extraction", "sonnet", SimpleNamespace(usage=SimpleNamespace(prompt_tokens=5, completion_tokens=1)), 30)
    usage.record(folder, "extraction", "haiku", None, 10, failed=True)
    usage.record(None, "extraction", "haiku", None, 1)  # no scope: nothing written
    entry = usage.read(folder)["extraction"]
    assert entry == {"calls": 3, "failed": 1, "input_tokens": 15, "output_tokens": 5, "ms": 160,
                     "by_model": {"haiku": 2, "sonnet": 1}}
    assert usage.read(str(tmp_path / "missing"))["actions"]["dropped"] == 0


def test_usage_tokens_of():
    assert usage.tokens_of(None) == (0, 0)
    assert usage.tokens_of({"usage": {"input_tokens": 3, "output_tokens": "x"}}) == (3, 0)
    assert usage.tokens_of({"no": "usage"}) == (0, 0)


def test_usage_locking_threads(tmp_path):
    folder = str(tmp_path)

    def work():
        for _ in range(20):
            usage.record(folder, "pulse", "m", {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}, 1)
            usage.record_dropped(folder, 1)

    threads = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    data = usage.read(folder)
    assert data["pulse"]["calls"] == 120 and data["pulse"]["input_tokens"] == 120
    assert data["actions"]["dropped"] == 120
    assert not [n for n in os.listdir(folder) if n.endswith(".tmp")]


def test_usage_dropped(tmp_path):
    folder = str(tmp_path)
    assert usage.read(folder)["actions"]["dropped"] == 0
    usage.record_dropped(folder, 3)
    usage.record_dropped(folder, 0)
    usage.record_dropped(folder, -2)
    usage.record(folder, "actions", "m", None, 1)
    usage.record_dropped(folder, 2)
    entry = usage.read(folder)["actions"]
    assert entry["dropped"] == 5 and entry["calls"] == 1
    usage.record_dropped(None, 4)  # no scope: no error


def test_usage_scope_is_per_thread(tmp_path):
    seen = []
    with usage.scope("a"):
        t = threading.Thread(target=lambda: seen.append(usage.current_scope()))
        t.start()
        t.join()
        assert usage.current_scope() == "a"
    assert seen == [None] and usage.current_scope() is None


# ------------------------------------------------------------------ LLMClient picks the stage model and records usage
class StubOpenAI:
    instances = []
    default_reply = '{"ok": true}'

    def __init__(self, **kwargs):
        self.requests = []
        self.reply = StubOpenAI.default_reply
        self.fail = False
        StubOpenAI.instances.append(self)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        if self.fail:
            raise RuntimeError("down")
        message = SimpleNamespace(content=self.reply)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
        )


@pytest.fixture()
def stub_openai(monkeypatch):
    import app.utils.llm_client as llm_client

    StubOpenAI.instances = []
    monkeypatch.setattr(StubOpenAI, "default_reply", '{"ok": true}')
    monkeypatch.setattr(llm_client, "OpenAI", StubOpenAI)
    monkeypatch.setattr(Config, "LLM_API_KEY", "k")
    return StubOpenAI


def test_llm_client_stage_model_and_usage(stub_openai, tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_NAME", "base")
    monkeypatch.setenv("LLM_MODEL_PERSONAS", "haiku")
    folder = str(tmp_path)
    assert chat_json_stage("personas", [{"role": "user", "content": "x"}], scope_dir=folder) == {"ok": True}
    assert stub_openai.instances[-1].requests[0]["model"] == "haiku"
    stub_openai.default_reply = "hello"
    assert chat_stage("pulse", [{"role": "user", "content": "x"}], scope_dir=folder) == "hello"
    assert stub_openai.instances[-1].requests[0]["model"] == "base"
    data = usage.read(folder)
    assert data["personas"]["calls"] == 1 and data["personas"]["by_model"] == {"haiku": 1}
    assert data["personas"]["input_tokens"] == 11 and data["personas"]["output_tokens"] == 7
    assert data["pulse"]["by_model"] == {"base": 1}


def test_llm_client_scope_of_thread_and_failure(stub_openai, tmp_path):
    from app.utils.llm_client import LLMClient

    client = LLMClient(stage="actions")
    stub_openai.instances[-1].fail = True
    with usage.scope(str(tmp_path)):
        with pytest.raises(RuntimeError):
            client.chat([{"role": "user", "content": "x"}])
    entry = usage.read(str(tmp_path))["actions"]
    assert entry["calls"] == 1 and entry["failed"] == 1
    # no stage: not counted, model is the configured one
    plain = LLMClient()
    with usage.scope(str(tmp_path)):
        plain.chat([{"role": "user", "content": "x"}])
    assert usage.read(str(tmp_path))["actions"]["calls"] == 1
    assert plain.model == Config.LLM_MODEL_NAME


# ------------------------------------------------------------------ digests
def action(kind, who, **args):
    return {"action_type": kind, "agent_name": who, "action_args": args}


def test_digest_text_and_cap():
    rows = [action("CREATE_POST", "Ann", content="Hello   world"),
            action("CREATE_COMMENT", "Bob", content="Nice", post_author_name="Ann"),
            action("LIKE_POST", "Cy"), action("CREATE_POST", "Dee", content="")]
    text = digests.build_digest("reddit", 2, rows)
    assert text == "Round 2 on reddit: Ann posted: Hello world | Bob commented on Ann's post: Nice"
    assert digests.build_digest("reddit", 1, [action("LIKE_POST", "Cy")]) is None
    big = [action("CREATE_POST", f"A{i}", content="x" * 390) for i in range(40)]
    assert len(digests.build_digest("reddit", 1, big)) <= digests.MAX_DIGEST_CHARS
    assert "simulation" in digests.source_description("reddit", 3)


class FakeClient:
    def __init__(self):
        self.added = []
        self.graph = SimpleNamespace(add=self._add)

    def _add(self, **kw):
        self.added.append(kw)
        return SimpleNamespace(uuid=f"ep{len(self.added)}")


def test_digest_one_per_round_and_platform_marked_simulation():
    client = FakeClient()
    rows = [action("CREATE_POST", "Ann", content="hi")]
    for rnd in (1, 2):
        for platform in ("reddit", "twitter"):
            assert digests.enqueue_digest("g1", platform, rnd, rows, simulation_id="sim", client=client)
    assert len(client.added) == 4
    assert {(a["metadata"]["platform"], a["metadata"]["round"]) for a in client.added} == {
        ("reddit", 1), ("reddit", 2), ("twitter", 1), ("twitter", 2)}
    assert all(a["metadata"]["origin"] == "simulation" and "simulation" in a["source_description"] for a in client.added)
    assert digests.enqueue_digest("g1", "reddit", 3, [], client=client) is None  # empty round: no digest
    assert len(client.added) == 4


def test_digest_off_switch(monkeypatch):
    client = FakeClient()
    rows = [action("CREATE_POST", "Ann", content="hi")]
    for value in ("0", "false", "off", "no"):
        monkeypatch.setenv("MIROFISH_ROUND_DIGESTS", value)
        assert not digests.digests_enabled()
        assert digests.enqueue_digest("g1", "reddit", 1, rows, client=client) is None
    assert client.added == []
    monkeypatch.setenv("MIROFISH_ROUND_DIGESTS", "1")
    assert digests.enqueue_digest("g1", "reddit", 1, rows, client=client)


def test_digest_never_raises():
    class Broken:
        graph = SimpleNamespace(add=lambda **kw: 1 / 0)

    rows = [action("CREATE_POST", "Ann", content="hi")]
    assert digests.enqueue_digest("g1", "reddit", 1, rows, client=Broken()) is None


# ------------------------------------------------------------------ graph stats
def test_stats_from_numbers():
    nodes = [{"uuid": c} for c in "abcdef"]
    edges = [{"source_node_uuid": "a", "target_node_uuid": "b", "name": "KNOWS"},
             {"source_node_uuid": "b", "target_node_uuid": "c", "name": "KNOWS"},
             {"source_node_uuid": "a", "target_node_uuid": "c", "name": "RELATES_TO"},
             {"source_node_uuid": "d", "target_node_uuid": "e", "name": "KNOWS"}]
    stats = graph_stats.stats_from(nodes, edges)
    assert stats["nodes"] == 6 and stats["edges"] == 4
    assert stats["edges_per_node"] == round(4 / 6, 3)
    assert stats["isolated_nodes"] == 1 and stats["isolated_share"] == round(1 / 6, 3)
    assert stats["components"] == 3 and stats["largest_component"] == 3
    assert stats["edge_types"] == {"KNOWS": 3, "RELATES_TO": 1}
    empty = graph_stats.stats_from([], [])
    assert empty["nodes"] == 0 and empty["edges_per_node"] == 0.0 and empty["largest_component"] == 0


def small_extractor(text, ontology):
    return {"entities": [{"name": "Alice", "type": "Person", "summary": "A"},
                         {"name": "Acme", "type": "Company", "summary": "B"},
                         {"name": "Loner", "type": "Person", "summary": "C"}],
            "relations": [{"source": "Alice", "target": "Acme", "type": "works_for", "fact": "Alice works for Acme."}]}


@pytest.fixture()
def local_zep(tmp_path):
    client = LocalZep(store=LocalGraphStore(str(tmp_path / "g.sqlite3")), extractor=small_extractor)
    yield client
    client.close()


def build_small(local_zep, graph_id="g_small"):
    local_zep.graph.create(graph_id=graph_id, name="t", description="d")
    episode = local_zep.graph.add(graph_id=graph_id, type="text", data="Alice works for Acme. Loner.")
    end = time.time() + 10
    while time.time() < end and not local_zep.graph.episode.get(uuid_=episode.uuid_).processed:
        time.sleep(0.05)
    return graph_id


def test_graph_stats_on_local_graph(local_zep):
    gid = build_small(local_zep)
    stats = graph_stats.graph_stats(local_zep.store, gid)
    assert stats["graph_id"] == gid and stats["nodes"] == 3 and stats["edges"] == 1
    assert stats["isolated_nodes"] == 1 and stats["components"] == 2 and stats["largest_component"] == 2


# ------------------------------------------------------------------ endpoints
@pytest.fixture()
def api(tmp_path, monkeypatch, local_zep):
    import app.api.stats as stats_api
    import app.local_graph as local_graph

    sims = tmp_path / "simulations"
    projects = tmp_path / "projects"
    sims.mkdir()
    projects.mkdir()
    monkeypatch.setattr(SimulationManager, "SIMULATION_DATA_DIR", str(sims))
    monkeypatch.setattr(SimulationRunner, "RUN_STATE_DIR", str(sims))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(projects))
    monkeypatch.setattr(local_graph, "resume_pending", lambda: None)
    monkeypatch.setattr(SimulationRunner, "register_cleanup", classmethod(lambda cls: None))
    monkeypatch.setattr(Config, "STATIC_DIR", str(tmp_path / "dist"))
    monkeypatch.setattr(stats_api, "get_local_zep", lambda: local_zep)
    app = create_app()
    app.config.update(TESTING=True)
    client = app.test_client()
    client.sims, client.projects, client.zep = sims, projects, local_zep
    return client


def test_usage_endpoints(api):
    (api.sims / "sim_1").mkdir()
    (api.projects / "proj_1").mkdir()
    usage.record(str(api.sims / "sim_1"), "actions", "haiku", {"usage": {"prompt_tokens": 2, "completion_tokens": 3}}, 5)
    usage.record(str(api.projects / "proj_1"), "extraction", "sonnet", None, 5, failed=True)
    usage.record_dropped(str(api.sims / "sim_1"), 2)
    r = api.get("/api/simulation/sim_1/usage")
    assert r.status_code == 200
    body = r.get_json()["data"]
    assert body["simulation_id"] == "sim_1" and body["usage"]["actions"]["calls"] == 1
    assert body["usage"]["actions"]["dropped"] == 2
    r = api.get("/api/graph/project/proj_1/usage")
    assert r.status_code == 200 and r.get_json()["data"]["usage"]["extraction"]["failed"] == 1
    # a folder without counted calls: 200 with zeros
    (api.sims / "sim_2").mkdir()
    assert api.get("/api/simulation/sim_2/usage").get_json()["data"]["usage"]["actions"]["dropped"] == 0


@pytest.mark.parametrize("path", ["/api/simulation/nope/usage", "/api/graph/project/nope/usage", "/api/graph/nope/stats",
                                  "/api/simulation/bad.id/usage", "/api/graph/project/bad.id/usage",
                                  "/api/graph/bad%20id/stats"])
def test_endpoints_404(api, path):
    r = api.get(path)
    assert r.status_code == 404 and r.get_json()["success"] is False


def test_graph_stats_endpoint(api):
    gid = build_small(api.zep)
    r = api.get(f"/api/graph/{gid}/stats")
    assert r.status_code == 200
    data = r.get_json()["data"]
    assert data["nodes"] == 3 and data["edges"] == 1 and data["isolated_nodes"] == 1


# ------------------------------------------------------------------ extraction prompt and debug dump
def test_extraction_prompt_asks_relations_and_relates_to():
    messages = extract.build_messages("Alice works for Acme.", {"entity_types": [], "edge_types": []})
    system = messages[0]["content"]
    assert "relations" in system and "RELATES_TO" in system
    assert "at least one relation" in system and "Never leave" in system
    assert "Alice works for Acme." in messages[1]["content"]


class RawLLM:
    def chat_json(self, messages, on_raw=None, **kw):
        if on_raw:
            on_raw('{"entities": [], "relations": []}', 1)
        return {"entities": [], "relations": []}


def test_graph_debug_dump_only_when_enabled(tmp_path, monkeypatch):
    folder = str(tmp_path)
    extractor = extract.make_llm_extractor(RawLLM())
    with usage.scope(folder):
        extractor("some text", {})
    assert not os.path.exists(os.path.join(folder, extract.DEBUG_FILE))
    monkeypatch.setenv("MIROFISH_GRAPH_DEBUG", "1")
    with usage.scope(folder):
        extractor("some text", {})
    lines = open(os.path.join(folder, extract.DEBUG_FILE), encoding="utf-8").read().splitlines()
    record = json.loads(lines[0])
    assert len(lines) == 1 and record["attempt"] == 1 and record["input_chars"] == 9
    assert record["raw"] == '{"entities": [], "relations": []}'
    # no scope: nothing is written, nothing fails
    extractor("some text", {})
    assert len(open(os.path.join(folder, extract.DEBUG_FILE)).read().splitlines()) == 1
