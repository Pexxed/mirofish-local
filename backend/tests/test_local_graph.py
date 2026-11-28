# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""Tests for the local graph store (no network, fake extractor)."""

import os
import subprocess
import sys
import time

import pytest

from app.local_graph.client import LocalZep
from app.local_graph.compat import (
    BatchAddItem, EdgeModel, EntityEdgeSourceTarget, EntityModel, EntityText, NotFoundError,
)
from app.local_graph.extract import merge_summary, parse_extraction
from app.local_graph.search import tokenize_query
from app.local_graph.store import LocalGraphStore

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fake_extractor(text, ontology):
    if "boom" in text:
        raise RuntimeError("llm down")
    if "Alice" in text:
        return {
            "entities": [
                {"name": "Alice", "type": "Person", "summary": "Alice is the CEO of Acme.",
                 "attributes": {"role": "CEO", "ignored": "x"}},
                {"name": "Acme", "type": "Company", "summary": "Acme builds rockets."},
            ],
            "relations": [{"source": "alice", "target": "ACME", "type": "works_for",
                           "fact": "Alice works for Acme as CEO."}],
        }
    return {"entities": [{"name": "Bob", "type": "Person", "summary": "Bob is an engineer."},
                         {"name": "张三", "type": "Person", "summary": "张三是首席执行官"}],
            "relations": [{"source": "Bob", "target": "Acme", "type": "unknown_kind",
                           "fact": "Bob builds engines at Acme."}]}


class Person(EntityModel):
    """A person."""
    role: EntityText = None


class Company(EntityModel):
    """A company."""


class WorksFor(EdgeModel):
    """Employment."""


@pytest.fixture()
def db_path(tmp_path):
    return str(tmp_path / "g.sqlite3")


@pytest.fixture()
def zep(db_path):
    client = LocalZep(store=LocalGraphStore(db_path), extractor=fake_extractor)
    yield client
    client.close()


def wait_processed(zep, uuids, timeout=10):
    end = time.time() + timeout
    pending = set(uuids)
    while pending and time.time() < end:
        pending = {u for u in pending if not zep.graph.episode.get(uuid_=u).processed}
        time.sleep(0.05)
    assert not pending, "episodes were not processed in time"


def build(zep, graph_id="g1"):
    zep.graph.create(graph_id=graph_id, name="t", description="d")
    zep.graph.set_ontology(
        graph_ids=[graph_id],
        entities={"Person": Person, "Company": Company},
        edges={"WORKS_FOR": (WorksFor, [EntityEdgeSourceTarget(source="Person", target="Company")])},
    )
    batch = zep.batch.create(metadata={"graph_id": graph_id})
    items = zep.batch.add(batch_id=batch.batch_id, items=[
        BatchAddItem(type="graph_episode", graph_id=graph_id, data="Alice leads Acme.", data_type="text"),
        BatchAddItem(type="graph_episode", graph_id=graph_id, data="Bob works at Acme.", data_type="text"),
    ])
    return batch.batch_id, [i.episode_uuid for i in items]


def test_batch_flow_and_paging(zep):
    batch_id, uuids = build(zep)
    assert zep.batch.get(batch_id=batch_id).status == "draft"
    time.sleep(0.3)
    assert not zep.graph.episode.get(uuid_=uuids[0]).processed  # held until process()
    zep.batch.process(batch_id=batch_id)
    wait_processed(zep, uuids)
    summary = zep.batch.get(batch_id=batch_id)
    assert summary.status == "succeeded" and summary.progress.succeeded_items == 2
    items = zep.batch.list_items(batch_id=batch_id, limit=1)
    assert len(items.items) == 1 and items.next_cursor == 0
    rest = zep.batch.list_items(batch_id=batch_id, limit=1, cursor=items.next_cursor)
    assert rest.items[0].sequence_index == 1 and rest.next_cursor is None
    assert zep.batch.list(limit=10).batches[0].batch_id == batch_id

    # paging with the cursor header
    seen, cursor = [], None
    while True:
        kwargs = {"limit": 1}
        if cursor:
            kwargs["cursor"] = cursor
        page = zep.graph.node.with_raw_response.get_by_graph_id("g1", **kwargs)
        seen.extend(page.data)
        cursor = page.headers.get("zep-next-cursor")
        if cursor is None:
            break
    assert sorted(n.name for n in seen) == ["Acme", "Alice", "Bob", "张三"]
    alice = next(n for n in seen if n.name == "Alice")
    assert alice.labels == ["Entity", "Person"] and alice.attributes == {"role": "CEO"}
    assert alice.uuid_ == alice.uuid
    edges = zep.graph.edge.with_raw_response.get_by_graph_id("g1", limit=100).data
    assert {e.name for e in edges} == {"WORKS_FOR", "RELATES_TO"}  # unknown type falls back
    works = next(e for e in edges if e.name == "WORKS_FOR")
    assert works.fact == "Alice works for Acme as CEO." and works.episodes == [uuids[0]]
    assert works.valid_at and works.invalid_at is None


def test_entities_merge_case_insensitively(zep):
    batch_id, uuids = build(zep)
    zep.batch.process(batch_id=batch_id)
    wait_processed(zep, uuids)
    e = zep.graph.add(graph_id="g1", type="text", data="Alice again", created_at="2026-01-01T00:00:00+00:00")
    wait_processed(zep, [e.uuid_])
    nodes = zep.graph.node.get_by_graph_id("g1")
    assert [n.name for n in nodes].count("Alice") == 1
    alice = next(n for n in nodes if n.name == "Alice")
    assert alice.summary == "Alice is the CEO of Acme."  # same summary not duplicated
    edges = zep.graph.edge.get_by_graph_id("g1")
    assert len([x for x in edges if x.name == "WORKS_FOR"]) == 1  # deduped
    assert len(next(x for x in edges if x.name == "WORKS_FOR").episodes) == 2  # first + second episode


def test_search_scopes_and_fallbacks(zep):
    batch_id, uuids = build(zep)
    zep.batch.process(batch_id=batch_id)
    wait_processed(zep, uuids)
    r = zep.graph.search(graph_id="g1", query="Alice CEO", limit=5, scope="edges", reranker="rrf")
    assert [e.fact for e in r.edges] == ["Alice works for Acme as CEO."]
    n = zep.graph.search(graph_id="g1", query="engineer", scope="nodes", limit=5)
    assert [x.name for x in n.nodes] == ["Bob"]
    cjk = zep.graph.search(graph_id="g1", query="首席执行官", scope="nodes")
    assert [x.name for x in cjk.nodes] == ["张三"]
    short = zep.graph.search(graph_id="g1", query="Bo", scope="nodes")  # LIKE fallback (2 chars)
    assert [x.name for x in short.nodes] == ["Bob"]
    ep = zep.graph.search(graph_id="g1", query="leads Acme", scope="episodes")
    assert ep.episodes and ep.episodes[0].uuid_ == uuids[0]
    nasty = zep.graph.search(graph_id="g1", query='"; DROP TABLE nodes; -- \' OR 1=1 * ( ) NEAR', scope="edges")
    assert nasty.edges == []
    assert zep.graph.node.get_by_graph_id("g1")  # table still there
    assert zep.graph.search(graph_id="g1", query="zzzz nothing", scope="both").nodes == []
    with pytest.raises(Exception):
        zep.graph.search(graph_id="g1", query="   ")


def test_tokenizer():
    fts, like = tokenize_query("who is Alice? 首席执行官!")
    assert "alice" in fts and "首席执" in fts and "席执行" in fts and "首席执行官" in like
    assert tokenize_query("") == ([], [])


def test_node_get_and_edges(zep):
    batch_id, uuids = build(zep)
    zep.batch.process(batch_id=batch_id)
    wait_processed(zep, uuids)
    acme = next(n for n in zep.graph.node.get_by_graph_id("g1") if n.name == "Acme")
    got = zep.graph.node.get(uuid_=acme.uuid_)
    assert got.name == "Acme" and got.labels == ["Entity", "Company"]
    assert len(zep.graph.node.get_edges(node_uuid=acme.uuid_)) == 2
    with pytest.raises(NotFoundError):
        zep.graph.node.get(uuid_="nope")
    with pytest.raises(NotFoundError):
        zep.graph.episode.get(uuid_="nope")


def test_extraction_failure_marks_episode_processed_with_error(zep):
    zep.graph.create(graph_id="g2", name="x")
    e = zep.graph.add(graph_id="g2", type="text", data="boom")
    wait_processed(zep, [e.uuid_])
    assert "llm down" in zep.graph.episode.get(uuid_=e.uuid_).error
    batch = zep.batch.create()
    items = zep.batch.add(batch_id=batch.batch_id, items=[
        BatchAddItem(graph_id="g2", data="boom"), BatchAddItem(graph_id="g2", data="Bob here")])
    zep.batch.process(batch_id=batch.batch_id)
    wait_processed(zep, [i.episode_uuid for i in items])
    assert zep.batch.get(batch_id=batch.batch_id).status == "partial"
    listed = zep.batch.list_items(batch_id=batch.batch_id).items
    assert [i.status for i in listed] == ["failed", "succeeded"] and listed[0].error


def test_second_connection_can_enqueue_and_either_worker_finishes(db_path):
    first = LocalZep(store=LocalGraphStore(db_path), extractor=fake_extractor)
    second = LocalZep(store=LocalGraphStore(db_path), extractor=fake_extractor)  # "other process"
    try:
        first.graph.create(graph_id="g3", name="x")
        e = second.graph.add(graph_id="g3", type="text", data="Alice here")
        wait_processed(first, [e.uuid_])
        assert any(n.name == "Alice" for n in first.graph.node.get_by_graph_id("g3"))
    finally:
        first.close()
        second.close()


def test_orphaned_claim_is_recovered(db_path):
    store = LocalGraphStore(db_path)
    store.create_graph("g4", "x", "")
    ep = store.add_episode("g4", "Alice here")
    claimed = store.claim_next_episode()
    assert claimed["uuid"] == ep["uuid"]
    assert store.claim_next_episode() is None  # leased to a live worker
    store.conn.execute("UPDATE episodes SET claimed_pid=2147483000 WHERE uuid=?", (ep["uuid"],))
    assert store.release_dead_claims() == 1
    client = LocalZep(store=store, extractor=fake_extractor)
    try:
        client.notify_worker()
        wait_processed(client, [ep["uuid"]])
    finally:
        client.close()


def test_real_second_process_writes_to_same_file(db_path):
    first = LocalZep(store=LocalGraphStore(db_path), extractor=fake_extractor, start_workers=False)
    first.graph.create(graph_id="g5", name="x")
    code = (
        "import sys\n"
        "from app.local_graph.client import LocalZep\n"
        "from app.local_graph.store import LocalGraphStore\n"
        "ex = lambda t, o: {'entities': [{'name': 'Carol', 'type': 'Person', 'summary': 'Carol is here.'}], 'relations': []}\n"
        "z = LocalZep(store=LocalGraphStore(sys.argv[1]), extractor=ex)\n"
        "e = z.graph.add(graph_id='g5', type='text', data='hello')\n"
        "import time\n"
        "for _ in range(100):\n"
        "    if z.graph.episode.get(uuid_=e.uuid_).processed: break\n"
        "    time.sleep(0.1)\n"
        "print(z.graph.episode.get(uuid_=e.uuid_).processed)\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); exec(sys.argv.pop(1))" % BACKEND_DIR, code, db_path],
                         capture_output=True, text=True, timeout=60, cwd=BACKEND_DIR)
    assert out.stdout.strip() == "True", out.stderr
    assert [n.name for n in first.graph.node.get_by_graph_id("g5")] == ["Carol"]


def test_delete_graph_and_not_found(zep):
    build(zep)
    zep.graph.delete(graph_id="g1")
    for call in (
        lambda: zep.graph.get("g1"),
        lambda: zep.graph.delete(graph_id="g1"),
        lambda: zep.graph.search(graph_id="g1", query="Alice"),
        lambda: zep.graph.node.with_raw_response.get_by_graph_id("g1", limit=10),
        lambda: zep.graph.add(graph_id="g1", type="text", data="x"),
        lambda: zep.batch.get(batch_id="missing"),
    ):
        with pytest.raises(NotFoundError):
            call()
    assert zep.store.conn.execute("SELECT COUNT(*) FROM nodes_fts").fetchone()[0] == 0


def test_parse_extraction_is_defensive():
    assert parse_extraction("not json") == {"entities": [], "relations": []}
    assert parse_extraction('noise {"entities":[{"name":" A  b "}]} tail')["entities"][0]["name"] == "A b"
    assert parse_extraction({"entities": [None, 3, {"type": "x"}], "relations": [{"source": "a"}]}) == {
        "entities": [], "relations": []}
    assert parse_extraction(["Zed"])["entities"][0]["name"] == "Zed"


def test_merge_summary_caps_length():
    merged = merge_summary("First sentence. " * 5, "Newest sentence.", cap=60)
    assert len(merged) <= 60 and merged.endswith("Newest sentence.")
