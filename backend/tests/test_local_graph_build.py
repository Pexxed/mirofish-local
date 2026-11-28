# Added by the mirofish-local fork (2026-11-28): tests for package F1 (graph build hardening). AGPL-3.0.
"""Failed-chunk tolerance, claim renewal and the chunk size default (no network, fake extractors)."""

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from flask import Flask

from app.api import graph as graph_api
from app.config import Config
from app.local_graph.client import LocalZep
from app.local_graph.compat import BatchAddItem
from app.local_graph.extract import parse_extraction, process_episode
from app.local_graph.store import LocalGraphStore
from app.models.project import Project, ProjectStatus
from app.services.graph_builder import BatchSubmission, GraphBuilderService

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ok_extractor(text, ontology):
    if "boom" in text:
        raise RuntimeError("llm down")
    return {"entities": [{"name": f"Ent{text[:4]}", "type": "", "summary": "x"}], "relations": []}


def make_builder(client):
    builder = GraphBuilderService.__new__(GraphBuilderService)
    builder.client = client
    builder.last_failed_chunks = 0
    builder.last_total_chunks = 0
    return builder


def submit(zep, chunks, graph_id="g1"):
    zep.graph.create(graph_id=graph_id, name="t", description="d")
    batch = zep.batch.create(metadata={})
    zep.batch.add(batch_id=batch.batch_id, items=[
        BatchAddItem(type="graph_episode", graph_id=graph_id, data=c, data_type="text") for c in chunks
    ])
    zep.batch.process(batch_id=batch.batch_id)
    return BatchSubmission(batch.batch_id, "op", [], len(chunks))


@pytest.fixture()
def zep(tmp_path):
    client = LocalZep(store=LocalGraphStore(str(tmp_path / "g.sqlite3")), extractor=ok_extractor)
    yield client
    client.close()


# --------------------------------------------------------- failed-chunk share
def test_share_of_failed_chunks_is_tolerated(zep):
    sub = submit(zep, ["aaaa one", "boom two", "cccc three", "dddd four"])  # 1 of 4 = 25%
    builder = make_builder(zep)
    episodes = builder._wait_for_batch(sub, timeout=10, max_failed_share=0.25)
    assert len(episodes) == 3
    assert (builder.last_failed_chunks, builder.last_total_chunks) == (1, 4)
    assert builder.chunk_failure_note() == "Graph built; 1 of 4 chunks could not be read"


def test_above_the_share_the_build_fails(zep):
    sub = submit(zep, ["aaaa one", "boom two", "boom three", "dddd four"])  # 2 of 4 = 50%
    with pytest.raises(RuntimeError, match="ended as partial; failed_items=2"):
        make_builder(zep)._wait_for_batch(sub, timeout=10, max_failed_share=0.25)


def test_share_zero_is_strict_and_all_failed_always_fails(zep):
    sub = submit(zep, ["aaaa one", "boom two"])
    with pytest.raises(RuntimeError, match="ended as partial"):
        make_builder(zep)._wait_for_batch(sub, timeout=10, max_failed_share=0.0)
    sub2 = submit(zep, ["boom a", "boom b"], graph_id="g2")
    with pytest.raises(RuntimeError, match="ended as failed"):
        make_builder(zep)._wait_for_batch(sub2, timeout=10, max_failed_share=0.9)


def test_clean_batch_leaves_no_note(zep):
    sub = submit(zep, ["aaaa one", "bbbb two"])
    builder = make_builder(zep)
    assert len(builder._wait_for_batch(sub, timeout=10)) == 2
    assert builder.chunk_failure_note() == ""


def test_default_share_comes_from_config(zep, monkeypatch):
    monkeypatch.setattr(Config, "MAX_FAILED_CHUNK_SHARE", 0.0)
    sub = submit(zep, ["aaaa one", "boom two", "cccc three", "dddd four"])
    with pytest.raises(RuntimeError, match="ended as partial"):
        make_builder(zep)._wait_for_batch(sub, timeout=10)


# ------------------------------------------------------ build endpoint, whole
def _project():
    now = datetime.now().isoformat()
    return Project(project_id="proj-1", name="P", status=ProjectStatus.ONTOLOGY_GENERATED,
                   created_at=now, updated_at=now, ontology={"entity_types": [], "edge_types": []})


def run_build(monkeypatch, zep, text, request_json):
    """Call POST /build and run its background task to the end; return (task updates, split sizes)."""
    project, updates, sizes = _project(), [], []

    class Tasks:
        def create_task(self, *_a, **_kw):
            return "build-1"

        def update_task(self, task_id, **kw):
            updates.append(kw)

    pending = []

    class Inline:  # the build thread runs after the request returned (the request holds a lock)
        def __init__(self, *, target, daemon):
            self.target = target

        def start(self):
            pending.append(self.target)

    real_split = graph_api.TextProcessor.split_text

    def spy_split(text_, chunk_size=500, overlap=50):
        sizes.append(chunk_size)
        return real_split(text_, chunk_size=chunk_size, overlap=overlap)

    builder = make_builder(zep)
    builder.task_manager = Tasks()
    monkeypatch.setattr(graph_api.TextProcessor, "split_text", staticmethod(spy_split))
    monkeypatch.setattr(graph_api, "TaskManager", Tasks)
    monkeypatch.setattr(graph_api, "GraphBuilderService", lambda **_kw: builder)
    # Only graph.py sees the inline Thread; the worker and heartbeat threads stay real.
    monkeypatch.setattr(graph_api, "threading", SimpleNamespace(**{**vars(threading), "Thread": Inline}))
    monkeypatch.setattr(graph_api.ProjectManager, "get_project", classmethod(lambda _c, _p: project))
    monkeypatch.setattr(graph_api.ProjectManager, "get_extracted_text", classmethod(lambda _c, _p: text))
    monkeypatch.setattr(graph_api.ProjectManager, "save_project", classmethod(lambda _c, _p: None))
    with Flask(__name__).test_request_context("/api/graph/build", method="POST", json=request_json):
        response = graph_api.build_graph()
    assert not isinstance(response, tuple), response[0].get_json()
    assert response.status_code == 200
    for target in pending:
        target()
    return updates, sizes, project


FOUR_CHUNKS = "".join(c * 100 for c in "abcd")  # no sentence breaks: 4 chunks of 100 at size 100


def test_build_completes_with_note_when_one_chunk_fails(monkeypatch, zep):
    text = "aaaa" + "a" * 96 + "boom" + "b" * 96 + "cccc" + "c" * 96 + "dddd" + "d" * 96
    updates, _, project = run_build(
        monkeypatch, zep, text,
        {"project_id": "proj-1", "chunk_size": 100, "chunk_overlap": 0})
    final = updates[-1]
    assert final["status"].value == "completed"
    assert final["message"] == "Graph built; 1 of 4 chunks could not be read"
    assert final["result"]["chunk_count"] == 4 and final["result"]["failed_chunk_count"] == 1
    assert project.status == ProjectStatus.GRAPH_COMPLETED


def test_build_fails_when_too_many_chunks_fail(monkeypatch, zep):
    text = "aaaa" + "a" * 96 + "boom" + "b" * 96 + "boom" + "c" * 96 + "dddd" + "d" * 96
    updates, _, project = run_build(
        monkeypatch, zep, text,
        {"project_id": "proj-1", "chunk_size": 100, "chunk_overlap": 0})
    assert updates[-1]["status"].value == "failed"
    assert project.status == ProjectStatus.FAILED


def test_build_uses_configured_chunk_size_when_request_has_none(monkeypatch, zep):
    monkeypatch.setattr(Config, "DEFAULT_CHUNK_SIZE", 777)
    _, sizes, _ = run_build(monkeypatch, zep, "a" * 20, {"project_id": "proj-1"})
    assert sizes == [777]
    _, sizes, _ = run_build(monkeypatch, zep, "a" * 20, {"project_id": "proj-1", "chunk_size": 123})
    assert sizes == [123]


# ------------------------------------------------------------ chunk-size env
def _config_value(env, expr):
    full_env = {k: v for k, v in os.environ.items() if not k.startswith("MIROFISH_")}
    full_env.update(env)
    out = subprocess.run(
        [sys.executable, "-c", f"from app.config import Config; print({expr})"],
        cwd=BACKEND_DIR, env=full_env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_chunk_size_and_share_env_settings():
    assert _config_value({}, "Config.DEFAULT_CHUNK_SIZE") == "1800"
    assert _config_value({"MIROFISH_CHUNK_SIZE": "1500"}, "Config.DEFAULT_CHUNK_SIZE") == "1500"
    assert _config_value({"MIROFISH_CHUNK_SIZE": "junk"}, "Config.DEFAULT_CHUNK_SIZE") == "1800"
    assert _config_value({"MIROFISH_CHUNK_SIZE": "-5"}, "Config.DEFAULT_CHUNK_SIZE") == "1800"
    assert _config_value({}, "Config.MAX_FAILED_CHUNK_SHARE") == "0.25"
    assert _config_value({"MIROFISH_MAX_FAILED_CHUNKS": "0.5"}, "Config.MAX_FAILED_CHUNK_SHARE") == "0.5"
    assert _config_value({"MIROFISH_MAX_FAILED_CHUNKS": "7"}, "Config.MAX_FAILED_CHUNK_SHARE") == "0.25"
    assert _config_value({}, "Config.DEFAULT_CHUNK_OVERLAP") == "50"


# ------------------------------------------------------------ claim renewal
def _store_with_episode(tmp_path, text="Alice slow"):
    store = LocalGraphStore(str(tmp_path / "c.sqlite3"))
    store.create_graph("g1", "t", "d")
    ep = store.add_episode("g1", text)
    return store, ep["uuid"]


def test_renewed_claim_is_not_taken_by_another_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_GRAPH_CLAIM_LEASE_SECONDS", "0.4")
    store, ep_uuid = _store_with_episode(tmp_path)
    calls = []

    def slow(text, ontology):
        calls.append(1)
        time.sleep(1.6)  # four times the lease
        return {"entities": [{"name": "Alice", "type": "", "summary": "slow one"}], "relations": []}

    claimed = store.claim_next_episode()
    assert claimed["claim_token"]
    result = {}
    t = threading.Thread(target=lambda: result.update(error=process_episode(store, claimed, slow)))
    t.start()
    stolen = []
    deadline = time.time() + 1.5
    while t.is_alive() and time.time() < deadline:
        stolen.append(LocalGraphStore(store.path).claim_next_episode())  # a second worker polling
        time.sleep(0.05)
    t.join()
    assert stolen and all(s is None for s in stolen)
    assert result["error"] is None and len(calls) == 1
    done = store.get_episode(ep_uuid)
    assert done["processed"] and done["error"] is None
    assert store.find_node_by_name("g1", "Alice")["summary"] == "slow one"


def test_without_renewal_the_claim_is_taken_and_stale_result_is_discarded(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_GRAPH_CLAIM_LEASE_SECONDS", "0.3")
    store, ep_uuid = _store_with_episode(tmp_path)
    first = store.claim_next_episode()

    def stale(text, ontology):
        time.sleep(0.8)
        return {"entities": [{"name": "Stale", "type": "", "summary": "old"}], "relations": []}

    result = {}
    # heartbeat so slow that it never fires: this models a worker that stopped renewing
    t = threading.Thread(target=lambda: result.update(
        error=process_episode(store, first, stale, heartbeat_seconds=60)))
    t.start()
    time.sleep(0.5)  # lease (0.3 s) has run out
    second = store.claim_next_episode()
    assert second is not None and second["claim_token"] != first["claim_token"]
    assert second["attempts"] == 2
    fresh = process_episode(store, second, lambda _t, _o: {
        "entities": [{"name": "Fresh", "type": "", "summary": "new"}], "relations": []})
    assert fresh is None
    t.join()
    assert result["error"].startswith("ClaimLost")
    assert store.find_node_by_name("g1", "Stale") is None  # the lost worker wrote nothing
    assert store.find_node_by_name("g1", "Fresh") is not None
    done = store.get_episode(ep_uuid)
    assert done["processed"] and done["error"] is None  # not overwritten by the loser


def test_lost_worker_cannot_finish_or_renew(tmp_path):
    store, ep_uuid = _store_with_episode(tmp_path)
    first = store.claim_next_episode(lease_seconds=0.0)
    time.sleep(0.05)
    second = store.claim_next_episode(lease_seconds=0.0)
    assert second["claim_token"] != first["claim_token"]
    assert store.renew_claim(ep_uuid, first["claim_token"]) is False
    assert store.finish_episode(ep_uuid, "late failure", claim_token=first["claim_token"]) is False
    assert not store.get_episode(ep_uuid)["processed"]
    assert store.renew_claim(ep_uuid, second["claim_token"]) is True
    assert store.finish_episode(ep_uuid, None, claim_token=second["claim_token"]) is True
    assert store.renew_claim(ep_uuid, second["claim_token"]) is False  # finished: nothing to renew


def test_database_made_before_claim_tokens_is_migrated(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.sqlite3")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE episodes (uuid TEXT PRIMARY KEY, graph_id TEXT NOT NULL, data TEXT NOT NULL,"
                 " type TEXT, source_description TEXT, metadata TEXT, processed INTEGER NOT NULL DEFAULT 0,"
                 " created_at TEXT NOT NULL, error TEXT, hold INTEGER NOT NULL DEFAULT 0, claimed_pid INTEGER,"
                 " claimed_at REAL, attempts INTEGER NOT NULL DEFAULT 0)")
    conn.commit()
    conn.close()
    store = LocalGraphStore(path)
    store.create_graph("g1", "t", "d")
    store.add_episode("g1", "hello")
    assert store.claim_next_episode()["claim_token"]


# ------------------------------------------------------------ worker threads
def test_worker_count_env(monkeypatch):
    from app.local_graph.worker import worker_count
    monkeypatch.delenv("LOCAL_GRAPH_WORKERS", raising=False)
    assert worker_count() == 3
    monkeypatch.setenv("LOCAL_GRAPH_WORKERS", "5")
    assert worker_count() == 5
    monkeypatch.setenv("LOCAL_GRAPH_WORKERS", "junk")
    assert worker_count() == 3
    monkeypatch.setenv("LOCAL_GRAPH_WORKERS", "0")
    assert worker_count() == 1


def test_three_workers_process_nine_episodes_exactly_once(tmp_path):
    seen, lock, active, peak = {}, threading.Lock(), [0], [0]

    def counting(text, ontology):
        with lock:
            seen[text] = seen.get(text, 0) + 1
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.15)
        with lock:
            active[0] -= 1
        return {"entities": [{"name": f"Node {text}", "type": "", "summary": "s"},
                             {"name": "Shared", "type": "", "summary": f"seen in {text}"}],
                "relations": [{"source": f"Node {text}", "target": "Shared", "type": "x", "fact": f"{text} sees Shared."}]}

    zep = LocalZep(store=LocalGraphStore(str(tmp_path / "w.sqlite3")), extractor=counting)
    try:
        assert zep.pool.workers == 3
        zep.graph.create(graph_id="g1", name="t", description="d")
        batch = zep.batch.create(metadata={})
        items = zep.batch.add(batch_id=batch.batch_id, items=[
            BatchAddItem(type="graph_episode", graph_id="g1", data=f"ep{i}", data_type="text") for i in range(9)])
        zep.batch.process(batch_id=batch.batch_id)
        end = time.time() + 20
        while time.time() < end and zep.batch.get(batch_id=batch.batch_id).status == "processing":
            time.sleep(0.05)
        summary = zep.batch.get(batch_id=batch.batch_id)
        assert summary.status == "succeeded" and summary.progress.succeeded_items == 9
        assert sorted(seen) == [f"ep{i}" for i in range(9)] and set(seen.values()) == {1}
        assert peak[0] >= 2  # the calls really overlapped
        store = zep.store
        assert len(store.all_nodes("g1")) == 10  # 9 nodes + one Shared, never duplicated
        assert len(store.all_edges("g1")) == 9
        assert all(store.get_episode(i.episode_uuid)["attempts"] == 1 for i in items)
    finally:
        zep.close()


# ------------------------------------------------------------ relations kept
def _names(store, graph_id="g1"):
    nodes = {n["uuid"]: n["name"] for n in store.all_nodes(graph_id)}
    return sorted((nodes[e["source_node_uuid"]], e["name"], nodes[e["target_node_uuid"]])
                  for e in store.all_edges(graph_id))


def _run_episode(tmp_path, answer, ontology=None):
    store = LocalGraphStore(str(tmp_path / "r.sqlite3"))
    store.create_graph("g1", "t", "d")
    if ontology:
        store.set_ontology("g1", ontology)
    store.add_episode("g1", "text")
    ep = store.claim_next_episode()
    assert process_episode(store, ep, lambda _t, _o: answer) is None
    return store


ONTOLOGY = {
    "entity_types": [{"name": "Person", "description": "p"}, {"name": "Company", "description": "c"}],
    "edge_types": [{"name": "WORKS_FOR", "description": "w",
                    "source_targets": [{"source": "Person", "target": "Company"}]}],
}


def test_realistic_relations_are_kept(tmp_path):
    answer = {
        "entities": [
            {"name": "Alice Smith", "type": "person", "summary": "CEO"},
            {"name": "Acme, Inc.", "type": "COMPANY", "summary": "rockets"},
            {"name": "Bob", "type": "Person", "summary": "engineer"},
        ],
        "relations": [
            {"source": "alice  smith", "target": "ACME INC", "type": "works for",       # case, spacing, punctuation
             "fact": "Alice Smith works for Acme."},
            {"source": "Bob", "target": "The Acme Inc", "type": "WORKS_FOR",           # leading article
             "fact": "Bob works for Acme."},
            {"source": "Bob", "target": "Carol", "type": "mentors_loosely",          # unknown type, endpoint not listed
             "fact": "Bob mentors Carol."},
            {"source": "Acme, Inc.", "target": "Alice Smith", "type": "WORKS_FOR",    # violates Person -> Company
             "fact": "Acme employs Alice."},
            {"source": "Bob", "target": "bob", "type": "knows", "fact": "Bob knows Bob."},  # self-loop: dropped
        ],
    }
    store = _run_episode(tmp_path, answer, ONTOLOGY)
    assert _names(store) == [
        ("Acme, Inc.", "RELATES_TO", "Alice Smith"),
        ("Alice Smith", "WORKS_FOR", "Acme, Inc."),
        ("Bob", "RELATES_TO", "Carol"),
        ("Bob", "WORKS_FOR", "Acme, Inc."),
    ]
    assert len(store.all_nodes("g1")) == 4  # Carol created as a bare Entity node, nothing duplicated
    assert store.find_node_by_name("g1", "Carol")["labels"] == ["Entity"]


def test_alternative_key_names_in_the_answer_are_understood(tmp_path):
    answer = {
        "nodes": [{"entity": "Alice", "type": "Person"}, {"entity": "Acme", "type": "Company"}],
        "relationships": [
            {"from": "Alice", "to": "Acme", "relation": "WORKS_FOR", "description": "Alice works for Acme."},
            {"subject": {"name": "Acme"}, "object": {"name": "Alice"}, "predicate": "employs"},
            {"fact": "no endpoints at all"},
        ],
    }
    store = _run_episode(tmp_path, answer, ONTOLOGY)
    parsed = parse_extraction(answer)
    assert len(parsed["entities"]) == 2 and len(parsed["relations"]) == 2
    assert _names(store) == [("Acme", "RELATES_TO", "Alice"), ("Alice", "WORKS_FOR", "Acme")]


def test_relations_across_episodes_reuse_nodes(tmp_path):
    store = _run_episode(tmp_path, {"entities": [{"name": "Alice", "type": "Person"}], "relations": []}, ONTOLOGY)
    store.add_episode("g1", "second")
    ep = store.claim_next_episode()
    answer = {"entities": [], "relations": [{"source": "ALICE", "target": "Zed", "type": "knows", "fact": "x"}]}
    assert process_episode(store, ep, lambda _t, _o: answer) is None
    assert len(store.all_nodes("g1")) == 2 and _names(store) == [("Alice", "RELATES_TO", "Zed")]
