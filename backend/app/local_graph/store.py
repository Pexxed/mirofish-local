# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""SQLite storage for the local graph (one file per installation).

The file is opened in WAL mode with a busy timeout so that the Flask process
and the simulation subprocess can both write to it. Every thread owns its own
connection; connections are re-created after a fork.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid as uuid_lib
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS graphs (
    graph_id TEXT PRIMARY KEY,
    name TEXT,
    description TEXT,
    ontology TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS episodes (
    uuid TEXT PRIMARY KEY,
    graph_id TEXT NOT NULL,
    data TEXT NOT NULL,
    type TEXT,
    source_description TEXT,
    metadata TEXT,
    processed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    error TEXT,
    hold INTEGER NOT NULL DEFAULT 0,
    claimed_pid INTEGER,
    claimed_at REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    claim_token TEXT
);
CREATE INDEX IF NOT EXISTS episodes_pending ON episodes(processed, hold);
CREATE INDEX IF NOT EXISTS episodes_graph ON episodes(graph_id);
CREATE TABLE IF NOT EXISTS nodes (
    uuid TEXT PRIMARY KEY,
    graph_id TEXT NOT NULL,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    labels TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    attributes TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS nodes_graph_name ON nodes(graph_id, name_norm);
CREATE TABLE IF NOT EXISTS edges (
    uuid TEXT PRIMARY KEY,
    graph_id TEXT NOT NULL,
    name TEXT NOT NULL,
    fact TEXT NOT NULL,
    source_node_uuid TEXT NOT NULL,
    target_node_uuid TEXT NOT NULL,
    attributes TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    valid_at TEXT,
    invalid_at TEXT,
    expired_at TEXT,
    episodes TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS edges_graph ON edges(graph_id);
CREATE INDEX IF NOT EXISTS edges_source ON edges(source_node_uuid);
CREATE INDEX IF NOT EXISTS edges_target ON edges(target_node_uuid);
CREATE TABLE IF NOT EXISTS batches (
    batch_id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'draft',
    metadata TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS batch_items (
    batch_id TEXT NOT NULL,
    sequence_index INTEGER NOT NULL,
    episode_uuid TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    PRIMARY KEY (batch_id, sequence_index)
);
CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
    uuid UNINDEXED, graph_id UNINDEXED, name, summary, tokenize='trigram'
);
CREATE VIRTUAL TABLE IF NOT EXISTS edges_fts USING fts5(
    uuid UNINDEXED, graph_id UNINDEXED, fact, name, tokenize='trigram'
);
CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
    uuid UNINDEXED, graph_id UNINDEXED, data, tokenize='trigram'
);
"""


def claim_lease_seconds() -> float:
    """How long a claim on an episode lasts without renewal (env LOCAL_GRAPH_CLAIM_LEASE_SECONDS)."""
    try:
        return max(0.05, float(os.environ.get("LOCAL_GRAPH_CLAIM_LEASE_SECONDS", "900")))
    except ValueError:
        return 900.0


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_uuid() -> str:
    return str(uuid_lib.uuid4())


def normalise_name(name: str) -> str:
    """Case-insensitive, whitespace-collapsed key used to merge entities."""
    return " ".join(str(name or "").casefold().split())


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def default_db_path() -> str:
    override = os.environ.get("LOCAL_GRAPH_DB")
    if override:
        return os.path.abspath(override)
    from ..config import Config  # imported lazily to keep this module standalone

    return os.path.abspath(os.path.join(Config.UPLOAD_FOLDER, "local_graph.sqlite3"))


class LocalGraphStore:
    """Thread-safe access to the SQLite file."""

    def __init__(self, path: Optional[str] = None):
        self.path = os.path.abspath(path) if path else default_db_path()
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._local = threading.local()
        self._init_lock = threading.Lock()
        with self._init_lock:
            self._init_schema()

    # ------------------------------------------------------------------ conn
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        state = self._local
        if getattr(state, "conn", None) is None or getattr(state, "pid", None) != os.getpid():
            state.conn = self._connect()
            state.pid = os.getpid()
            state.depth = 0
        return state.conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA)
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(episodes)").fetchall()}
            if "claim_token" not in columns:  # database made before claim renewal existed
                conn.execute("ALTER TABLE episodes ADD COLUMN claim_token TEXT")
        finally:
            conn.close()

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None and getattr(self._local, "pid", None) == os.getpid():
            conn.close()
        self._local.conn = None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """BEGIN IMMEDIATE transaction; nested calls join the outer one."""
        conn = self.conn
        if self._local.depth > 0:
            self._local.depth += 1
            try:
                yield conn
            finally:
                self._local.depth -= 1
            return
        conn.execute("BEGIN IMMEDIATE")
        self._local.depth = 1
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
        finally:
            self._local.depth = 0

    # ---------------------------------------------------------------- graphs
    def graph_exists(self, graph_id: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM graphs WHERE graph_id=?", (graph_id,)
        ).fetchone() is not None

    def create_graph(self, graph_id: str, name: Optional[str], description: Optional[str]) -> dict:
        now = utcnow_iso()
        with self.transaction() as c:
            c.execute(
                "INSERT INTO graphs(graph_id,name,description,created_at) VALUES(?,?,?,?)",
                (graph_id, name, description, now),
            )
        return self.get_graph(graph_id)  # type: ignore[return-value]

    def get_graph(self, graph_id: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM graphs WHERE graph_id=?", (graph_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["ontology"] = _loads(out.get("ontology"), None)
        return out

    def delete_graph(self, graph_id: str) -> None:
        with self.transaction() as c:
            c.execute("DELETE FROM nodes_fts WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM edges_fts WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM episodes_fts WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM nodes WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM edges WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM batch_items WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM episodes WHERE graph_id=?", (graph_id,))
            c.execute("DELETE FROM graphs WHERE graph_id=?", (graph_id,))

    def set_ontology(self, graph_id: str, ontology: dict) -> None:
        with self.transaction() as c:
            c.execute("UPDATE graphs SET ontology=? WHERE graph_id=?", (_dumps(ontology), graph_id))

    def get_ontology(self, graph_id: str) -> dict:
        g = self.get_graph(graph_id)
        return (g or {}).get("ontology") or {"entity_types": [], "edge_types": []}

    # -------------------------------------------------------------- episodes
    def add_episode(
        self,
        graph_id: str,
        data: str,
        type_: str = "text",
        source_description: Optional[str] = None,
        metadata: Optional[dict] = None,
        created_at: Optional[str] = None,
        hold: bool = False,
    ) -> dict:
        ep_uuid = new_uuid()
        with self.transaction() as c:
            c.execute(
                "INSERT INTO episodes(uuid,graph_id,data,type,source_description,metadata,"
                "processed,created_at,hold) VALUES(?,?,?,?,?,?,0,?,?)",
                (ep_uuid, graph_id, data, type_, source_description, _dumps(metadata or {}),
                 created_at or utcnow_iso(), 1 if hold else 0),
            )
            c.execute(
                "INSERT INTO episodes_fts(uuid,graph_id,data) VALUES(?,?,?)",
                (ep_uuid, graph_id, data),
            )
        return self.get_episode(ep_uuid)  # type: ignore[return-value]

    def get_episode(self, ep_uuid: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM episodes WHERE uuid=?", (ep_uuid,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["metadata"] = _loads(out.get("metadata"), {})
        out["processed"] = bool(out["processed"])
        return out

    def pending_episode_count(self) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM episodes WHERE processed=0 AND hold=0"
        ).fetchone()[0]

    def claim_next_episode(self, lease_seconds: Optional[float] = None, max_attempts: int = 3) -> Optional[dict]:
        """Atomically claim one runnable episode (oldest first).

        The returned dict carries a fresh ``claim_token``. Only the holder of that
        token may renew the claim or finish the episode.
        """
        lease = claim_lease_seconds() if lease_seconds is None else lease_seconds
        now = time.time()
        token = new_uuid()
        while True:
            with self.transaction() as c:
                row = c.execute(
                    "SELECT uuid, attempts, claimed_pid, claimed_at FROM episodes "
                    "WHERE processed=0 AND hold=0 AND (claimed_pid IS NULL OR claimed_at < ?) "
                    "ORDER BY rowid LIMIT 1",
                    (now - lease,),
                ).fetchone()
                if row is None:
                    return None
                if row["attempts"] >= max_attempts:
                    c.execute(
                        "UPDATE episodes SET processed=1, error=?, claimed_pid=NULL, claim_token=NULL "
                        "WHERE uuid=?",
                        ("abandoned after repeated worker failures", row["uuid"]),
                    )
                    continue
                c.execute(
                    "UPDATE episodes SET claimed_pid=?, claimed_at=?, claim_token=?, attempts=attempts+1 "
                    "WHERE uuid=?",
                    (os.getpid(), now, token, row["uuid"]),
                )
            return self.get_episode(row["uuid"])

    def renew_claim(self, ep_uuid: str, claim_token: str) -> bool:
        """Extend a claim. False when the claim is no longer ours (taken over, released or finished)."""
        with self.transaction() as c:
            cur = c.execute(
                "UPDATE episodes SET claimed_at=? WHERE uuid=? AND claim_token=? AND processed=0",
                (time.time(), ep_uuid, claim_token),
            )
            return cur.rowcount > 0

    def owns_claim(self, ep_uuid: str, claim_token: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM episodes WHERE uuid=? AND claim_token=? AND processed=0",
            (ep_uuid, claim_token),
        ).fetchone()
        return row is not None

    def finish_episode(self, ep_uuid: str, error: Optional[str] = None,
                       claim_token: Optional[str] = None) -> bool:
        """Mark an episode processed. With a claim token, only if that claim is still ours.

        Returns False (and changes nothing) when the claim was lost.
        """
        sql = "UPDATE episodes SET processed=1, error=?, claimed_pid=NULL, claim_token=NULL WHERE uuid=?"
        params: list[Any] = [error, ep_uuid]
        if claim_token is not None:
            sql += " AND claim_token=? AND processed=0"
            params.append(claim_token)
        with self.transaction() as c:
            return c.execute(sql, params).rowcount > 0

    def release_dead_claims(self, include_self: bool = False) -> int:
        """Free episodes claimed by processes that no longer exist."""
        released = 0
        with self.transaction() as c:
            rows = c.execute(
                "SELECT DISTINCT claimed_pid FROM episodes WHERE processed=0 AND claimed_pid IS NOT NULL"
            ).fetchall()
            for row in rows:
                pid = row[0]
                if pid == os.getpid():
                    dead = include_self
                else:
                    dead = not _pid_alive(pid)
                if dead:
                    cur = c.execute(
                        "UPDATE episodes SET claimed_pid=NULL, claim_token=NULL WHERE processed=0 AND claimed_pid=?",
                        (pid,),
                    )
                    released += cur.rowcount
        return released

    # ----------------------------------------------------------------- nodes
    def find_node_by_name(self, graph_id: str, name: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM nodes WHERE graph_id=? AND name_norm=?",
            (graph_id, normalise_name(name)),
        ).fetchone()
        return self._node_row(row) if row else None

    def insert_node(self, graph_id: str, name: str, labels: list, summary: str,
                    attributes: dict, created_at: Optional[str] = None) -> dict:
        node_uuid = new_uuid()
        with self.transaction() as c:
            c.execute(
                "INSERT INTO nodes(uuid,graph_id,name,name_norm,labels,summary,attributes,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (node_uuid, graph_id, name, normalise_name(name), _dumps(labels), summary,
                 _dumps(attributes), created_at or utcnow_iso()),
            )
            c.execute(
                "INSERT INTO nodes_fts(uuid,graph_id,name,summary) VALUES(?,?,?,?)",
                (node_uuid, graph_id, name, summary),
            )
        return self.get_node(node_uuid)  # type: ignore[return-value]

    def update_node(self, node_uuid: str, labels: list, summary: str, attributes: dict) -> None:
        with self.transaction() as c:
            c.execute(
                "UPDATE nodes SET labels=?, summary=?, attributes=? WHERE uuid=?",
                (_dumps(labels), summary, _dumps(attributes), node_uuid),
            )
            c.execute("UPDATE nodes_fts SET summary=? WHERE uuid=?", (summary, node_uuid))

    @staticmethod
    def _node_row(row: sqlite3.Row) -> dict:
        out = dict(row)
        out["labels"] = _loads(out.get("labels"), [])
        out["attributes"] = _loads(out.get("attributes"), {})
        return out

    def get_node(self, node_uuid: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM nodes WHERE uuid=?", (node_uuid,)).fetchone()
        return self._node_row(row) if row else None

    def list_nodes(self, graph_id: str, limit: int, after_rowid: Optional[int] = None) -> list[dict]:
        rows = self.conn.execute(
            "SELECT rowid AS _rowid, * FROM nodes WHERE graph_id=? AND rowid>? ORDER BY rowid LIMIT ?",
            (graph_id, after_rowid or 0, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = self._node_row(r)
            out.append(d)
        return out

    # ----------------------------------------------------------------- edges
    @staticmethod
    def _edge_row(row: sqlite3.Row) -> dict:
        out = dict(row)
        out["attributes"] = _loads(out.get("attributes"), {})
        out["episodes"] = _loads(out.get("episodes"), [])
        return out

    def get_edge(self, edge_uuid: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM edges WHERE uuid=?", (edge_uuid,)).fetchone()
        return self._edge_row(row) if row else None

    def find_edge(self, graph_id: str, source: str, target: str, name: str, fact: str) -> Optional[dict]:
        rows = self.conn.execute(
            "SELECT * FROM edges WHERE graph_id=? AND source_node_uuid=? AND target_node_uuid=?",
            (graph_id, source, target),
        ).fetchall()
        want_name, want_fact = name.casefold(), normalise_name(fact)
        for r in rows:
            if r["name"].casefold() == want_name and normalise_name(r["fact"]) == want_fact:
                return self._edge_row(r)
        return None

    def insert_edge(self, graph_id: str, name: str, fact: str, source: str, target: str,
                    attributes: dict, episodes: list, valid_at: Optional[str]) -> dict:
        edge_uuid = new_uuid()
        now = utcnow_iso()
        with self.transaction() as c:
            c.execute(
                "INSERT INTO edges(uuid,graph_id,name,fact,source_node_uuid,target_node_uuid,"
                "attributes,created_at,valid_at,episodes) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (edge_uuid, graph_id, name, fact, source, target, _dumps(attributes), now,
                 valid_at, _dumps(episodes)),
            )
            c.execute(
                "INSERT INTO edges_fts(uuid,graph_id,fact,name) VALUES(?,?,?,?)",
                (edge_uuid, graph_id, fact, name),
            )
        return self.get_edge(edge_uuid)  # type: ignore[return-value]

    def set_edge_episodes(self, edge_uuid: str, episodes: list) -> None:
        with self.transaction() as c:
            c.execute("UPDATE edges SET episodes=? WHERE uuid=?", (_dumps(episodes), edge_uuid))

    def list_edges(self, graph_id: str, limit: int, after_rowid: Optional[int] = None) -> list[dict]:
        rows = self.conn.execute(
            "SELECT rowid AS _rowid, * FROM edges WHERE graph_id=? AND rowid>? ORDER BY rowid LIMIT ?",
            (graph_id, after_rowid or 0, limit),
        ).fetchall()
        return [self._edge_row(r) for r in rows]

    def edges_for_node(self, node_uuid: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM edges WHERE source_node_uuid=? OR target_node_uuid=? ORDER BY rowid",
            (node_uuid, node_uuid),
        ).fetchall()
        return [self._edge_row(r) for r in rows]

    # --------------------------------------------------------------- batches
    def create_batch(self, metadata: Optional[dict]) -> dict:
        batch_id = new_uuid()
        with self.transaction() as c:
            c.execute(
                "INSERT INTO batches(batch_id,status,metadata,created_at) VALUES(?,?,?,?)",
                (batch_id, "draft", _dumps(metadata or {}), utcnow_iso()),
            )
        return self.get_batch_row(batch_id)  # type: ignore[return-value]

    def get_batch_row(self, batch_id: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM batches WHERE batch_id=?", (batch_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["metadata"] = _loads(out.get("metadata"), {})
        return out

    def list_batch_rows(self, limit: int, after_rowid: Optional[int]) -> list[dict]:
        rows = self.conn.execute(
            "SELECT rowid AS _rowid, * FROM batches WHERE rowid>? ORDER BY rowid LIMIT ?",
            (after_rowid or 0, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metadata"] = _loads(d.get("metadata"), {})
            out.append(d)
        return out

    def add_batch_items(self, batch_id: str, items: list[dict]) -> list[dict]:
        """Create held episodes for the items and link them to the batch."""
        created = []
        with self.transaction() as c:
            start = c.execute(
                "SELECT COALESCE(MAX(sequence_index)+1, 0) FROM batch_items WHERE batch_id=?",
                (batch_id,),
            ).fetchone()[0]
            for offset, item in enumerate(items):
                ep = self.add_episode(
                    item["graph_id"], item["data"], item.get("type", "text"),
                    item.get("source_description"), item.get("metadata"),
                    item.get("created_at"), hold=True,
                )
                c.execute(
                    "INSERT INTO batch_items(batch_id,sequence_index,episode_uuid,graph_id) VALUES(?,?,?,?)",
                    (batch_id, start + offset, ep["uuid"], item["graph_id"]),
                )
                created.append({"sequence_index": start + offset, "episode_uuid": ep["uuid"],
                                "graph_id": item["graph_id"]})
        return created

    def start_batch(self, batch_id: str) -> None:
        with self.transaction() as c:
            c.execute("UPDATE batches SET status='processing' WHERE batch_id=?", (batch_id,))
            c.execute(
                "UPDATE episodes SET hold=0 WHERE uuid IN "
                "(SELECT episode_uuid FROM batch_items WHERE batch_id=?)",
                (batch_id,),
            )

    def batch_items(self, batch_id: str, limit: Optional[int] = None,
                    after_index: int = -1) -> list[dict]:
        sql = (
            "SELECT bi.sequence_index, bi.episode_uuid, bi.graph_id, e.processed, e.error "
            "FROM batch_items bi LEFT JOIN episodes e ON e.uuid=bi.episode_uuid "
            "WHERE bi.batch_id=? AND bi.sequence_index>? ORDER BY bi.sequence_index"
        )
        params: list[Any] = [batch_id, after_index]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        out = []
        for r in self.conn.execute(sql, params).fetchall():
            if r["processed"] is None:  # episode vanished (graph deleted)
                status, error = "failed", "episode no longer exists"
            elif not r["processed"]:
                status, error = "pending", None
            elif r["error"]:
                status, error = "failed", r["error"]
            else:
                status, error = "succeeded", None
            out.append({"sequence_index": r["sequence_index"], "episode_uuid": r["episode_uuid"],
                        "graph_id": r["graph_id"], "status": status, "error": error})
        return out

    # ---------------------------------------------------------------- search
    def fts_nodes(self, graph_id: str, match: str, limit: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT n.* FROM nodes_fts f JOIN nodes n ON n.uuid=f.uuid "
            "WHERE nodes_fts MATCH ? AND f.graph_id=? ORDER BY bm25(nodes_fts, 0, 0, 3.0, 1.0) LIMIT ?",
            (match, graph_id, limit),
        ).fetchall()
        return [self._node_row(r) for r in rows]

    def fts_edges(self, graph_id: str, match: str, limit: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT e.* FROM edges_fts f JOIN edges e ON e.uuid=f.uuid "
            "WHERE edges_fts MATCH ? AND f.graph_id=? ORDER BY bm25(edges_fts, 0, 0, 3.0, 1.0) LIMIT ?",
            (match, graph_id, limit),
        ).fetchall()
        return [self._edge_row(r) for r in rows]

    def fts_episodes(self, graph_id: str, match: str, limit: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT e.* FROM episodes_fts f JOIN episodes e ON e.uuid=f.uuid "
            "WHERE episodes_fts MATCH ? AND f.graph_id=? ORDER BY bm25(episodes_fts) LIMIT ?",
            (match, graph_id, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metadata"] = _loads(d.get("metadata"), {})
            d["processed"] = bool(d["processed"])
            out.append(d)
        return out

    def all_nodes(self, graph_id: str) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM nodes WHERE graph_id=? ORDER BY rowid", (graph_id,)).fetchall()
        return [self._node_row(r) for r in rows]

    def all_edges(self, graph_id: str) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM edges WHERE graph_id=? ORDER BY rowid", (graph_id,)).fetchall()
        return [self._edge_row(r) for r in rows]

    def all_episodes(self, graph_id: str) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM episodes WHERE graph_id=? ORDER BY rowid", (graph_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metadata"] = _loads(d.get("metadata"), {})
            d["processed"] = bool(d["processed"])
            out.append(d)
        return out


def _pid_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


_STORES: dict[tuple[str, int], LocalGraphStore] = {}
_STORES_LOCK = threading.Lock()


def get_store(path: Optional[str] = None) -> LocalGraphStore:
    """Process-wide store for a path (re-created after fork)."""
    resolved = os.path.abspath(path) if path else default_db_path()
    key = (resolved, os.getpid())
    with _STORES_LOCK:
        store = _STORES.get(key)
        if store is None:
            store = LocalGraphStore(resolved)
            _STORES[key] = store
        return store
