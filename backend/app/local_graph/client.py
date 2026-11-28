# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""``LocalZep``: duck-typed replacement for the part of ``zep_cloud.Zep`` the back end uses.

Surface (all that the back end calls):
  graph.create/get/delete/set_ontology/add/search
  graph.episode.get / get_by_graph_id
  graph.node.get / get_edges / get_by_graph_id / with_raw_response.get_by_graph_id
  graph.edge.get / get_by_graph_id / with_raw_response.get_by_graph_id
  batch.create/add/process/get/list/list_items
"""

from __future__ import annotations

import os
import threading
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional

from . import search as search_mod
from .compat import ApiError, NotFoundError
from .extract import Extractor
from .store import LocalGraphStore, get_store
from .worker import WorkerPool

NEXT_CURSOR_HEADER = "zep-next-cursor"
DEFAULT_PAGE = 100


def _node_obj(d: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        uuid_=d["uuid"], uuid=d["uuid"], graph_id=d["graph_id"], name=d["name"],
        labels=list(d["labels"]), summary=d["summary"], attributes=dict(d["attributes"]),
        created_at=d["created_at"],
    )


def _edge_obj(d: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        uuid_=d["uuid"], uuid=d["uuid"], graph_id=d["graph_id"], name=d["name"], fact=d["fact"],
        source_node_uuid=d["source_node_uuid"], target_node_uuid=d["target_node_uuid"],
        attributes=dict(d["attributes"]), created_at=d["created_at"], valid_at=d["valid_at"],
        invalid_at=d["invalid_at"], expired_at=d["expired_at"], episodes=list(d["episodes"]),
    )


def _episode_obj(d: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        uuid_=d["uuid"], uuid=d["uuid"], graph_id=d["graph_id"], content=d["data"], data=d["data"],
        source=d["type"], type=d["type"], source_description=d["source_description"],
        metadata=dict(d["metadata"]), processed=d["processed"], created_at=d["created_at"],
        error=d["error"],
    )


def _graph_obj(d: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(graph_id=d["graph_id"], name=d["name"], description=d["description"],
                           created_at=d["created_at"], uuid_=d["graph_id"])


def _parse_cursor(cursor: Any) -> Optional[int]:
    if cursor is None or cursor == "":
        return None
    try:
        return int(cursor)
    except (TypeError, ValueError):
        raise ApiError(status_code=400, body=f"invalid cursor: {cursor!r}")


class _Base:
    def __init__(self, owner: "LocalZep"):
        self._owner = owner

    @property
    def store(self) -> LocalGraphStore:
        return self._owner.store

    def _require_graph(self, graph_id: str) -> None:
        if not graph_id or not self.store.graph_exists(graph_id):
            raise NotFoundError(body=f"graph not found: {graph_id}")


def _page(rows: List[Dict[str, Any]], limit: int, to_obj) -> SimpleNamespace:
    more = len(rows) > limit
    rows = rows[:limit]
    headers = {NEXT_CURSOR_HEADER: str(rows[-1]["_rowid"])} if more and rows else {}
    return SimpleNamespace(data=[to_obj(r) for r in rows], headers=headers)


class _NodeResource(_Base):
    def __init__(self, owner):
        super().__init__(owner)
        self.with_raw_response = SimpleNamespace(get_by_graph_id=self._raw_page)

    def get(self, uuid_: str, **_: Any):
        row = self.store.get_node(uuid_)
        if row is None:
            raise NotFoundError(body=f"node not found: {uuid_}")
        return _node_obj(row)

    def get_edges(self, node_uuid: str, **_: Any):
        if self.store.get_node(node_uuid) is None:
            raise NotFoundError(body=f"node not found: {node_uuid}")
        return [_edge_obj(r) for r in self.store.edges_for_node(node_uuid)]

    def _raw_page(self, graph_id: str, *, limit: Optional[int] = None, cursor: Any = None,
                  uuid_cursor: Any = None, **_: Any):
        self._require_graph(graph_id)
        size = max(1, int(limit or DEFAULT_PAGE))
        after = _parse_cursor(cursor if cursor is not None else uuid_cursor)
        return _page(self.store.list_nodes(graph_id, size + 1, after), size, _node_obj)

    def get_by_graph_id(self, graph_id: str, **kwargs: Any):
        return self._raw_page(graph_id, **kwargs).data


class _EdgeResource(_Base):
    def __init__(self, owner):
        super().__init__(owner)
        self.with_raw_response = SimpleNamespace(get_by_graph_id=self._raw_page)

    def get(self, uuid_: str, **_: Any):
        row = self.store.get_edge(uuid_)
        if row is None:
            raise NotFoundError(body=f"edge not found: {uuid_}")
        return _edge_obj(row)

    def _raw_page(self, graph_id: str, *, limit: Optional[int] = None, cursor: Any = None,
                  uuid_cursor: Any = None, **_: Any):
        self._require_graph(graph_id)
        size = max(1, int(limit or DEFAULT_PAGE))
        after = _parse_cursor(cursor if cursor is not None else uuid_cursor)
        return _page(self.store.list_edges(graph_id, size + 1, after), size, _edge_obj)

    def get_by_graph_id(self, graph_id: str, **kwargs: Any):
        return self._raw_page(graph_id, **kwargs).data


class _EpisodeResource(_Base):
    def get(self, uuid_: str, **_: Any):
        row = self.store.get_episode(uuid_)
        if row is None:
            raise NotFoundError(body=f"episode not found: {uuid_}")
        return _episode_obj(row)

    def get_by_graph_id(self, graph_id: str, lastn: Optional[int] = None, **_: Any):
        self._require_graph(graph_id)
        rows = self.store.all_episodes(graph_id)
        if lastn:
            rows = rows[-int(lastn):]
        return SimpleNamespace(episodes=[_episode_obj(r) for r in rows])


def _ontology_from_sdk(entities: Optional[dict], edges: Optional[dict]) -> Dict[str, Any]:
    def attrs_of(cls: Any) -> List[Dict[str, str]]:
        out = []
        for name, field in (getattr(cls, "model_fields", None) or {}).items():
            out.append({"name": name, "description": getattr(field, "description", None) or name})
        return out

    entity_types = [
        {"name": name, "description": (cls.__doc__ or "").strip(), "attributes": attrs_of(cls)}
        for name, cls in (entities or {}).items()
    ]
    edge_types = []
    for name, value in (edges or {}).items():
        cls, pairs = value if isinstance(value, (tuple, list)) else (value, [])
        edge_types.append({
            "name": name,
            "description": (getattr(cls, "__doc__", "") or "").strip(),
            "attributes": attrs_of(cls),
            "source_targets": [
                {"source": getattr(p, "source", None) or "Entity",
                 "target": getattr(p, "target", None) or "Entity"} for p in pairs or []
            ],
        })
    return {"entity_types": entity_types, "edge_types": edge_types}


class _GraphResource(_Base):
    def __init__(self, owner):
        super().__init__(owner)
        self.node = _NodeResource(owner)
        self.edge = _EdgeResource(owner)
        self.episode = _EpisodeResource(owner)

    def create(self, graph_id: str, name: Optional[str] = None, description: Optional[str] = None, **_: Any):
        if not graph_id:
            raise ApiError(status_code=400, body="graph_id is required")
        if self.store.graph_exists(graph_id):
            raise ApiError(status_code=400, body=f"graph already exists: {graph_id}")
        return _graph_obj(self.store.create_graph(graph_id, name, description))

    def get(self, graph_id: str, **_: Any):
        row = self.store.get_graph(graph_id)
        if row is None:
            raise NotFoundError(body=f"graph not found: {graph_id}")
        return _graph_obj(row)

    def delete(self, graph_id: str, **_: Any):
        self._require_graph(graph_id)
        self.store.delete_graph(graph_id)
        return SimpleNamespace(message="Graph deleted")

    def set_ontology(self, entities: Optional[dict] = None, edges: Optional[dict] = None,
                     graph_ids: Optional[Iterable[str]] = None, **_: Any):
        ids = list(graph_ids or [])
        for gid in ids:
            self._require_graph(gid)
        ontology = _ontology_from_sdk(entities, edges)
        for gid in ids:
            self.store.set_ontology(gid, ontology)
        return SimpleNamespace(message="Ontology set")

    def add(self, graph_id: Optional[str] = None, data: str = "", type: str = "text",
            created_at: Optional[str] = None, source_description: Optional[str] = None,
            metadata: Optional[dict] = None, **_: Any):
        self._require_graph(graph_id or "")
        if not isinstance(data, str) or not data.strip():
            raise ApiError(status_code=400, body="data must be a non-empty string")
        row = self.store.add_episode(graph_id, data, type, source_description, metadata, created_at)
        self._owner.notify_worker()
        return _episode_obj(row)

    def search(self, query: str, graph_id: Optional[str] = None, limit: Optional[int] = 10,
               scope: str = "edges", reranker: Optional[str] = None, **_: Any):
        self._require_graph(graph_id or "")
        if not isinstance(query, str) or not query.strip():
            raise ApiError(status_code=400, body="query must be a non-empty string")
        if scope not in ("edges", "nodes", "episodes", "both"):
            raise ApiError(status_code=400, body=f"unsupported scope: {scope}")
        size = max(1, min(int(limit or 10), 50))
        query = query.strip()[:400]
        edges = nodes = episodes = None
        if scope in ("edges", "both"):
            edges = [_edge_obj(r) for r in search_mod.search_edges(self.store, graph_id, query, size)]
        if scope in ("nodes", "both"):
            nodes = [_node_obj(r) for r in search_mod.search_nodes(self.store, graph_id, query, size)]
        if scope == "episodes":
            episodes = [_episode_obj(r) for r in search_mod.search_episodes(self.store, graph_id, query, size)]
        return SimpleNamespace(edges=edges, nodes=nodes, episodes=episodes)


class _BatchResource(_Base):
    def _summary(self, batch_id: str) -> SimpleNamespace:
        row = self.store.get_batch_row(batch_id)
        if row is None:
            raise NotFoundError(body=f"batch not found: {batch_id}")
        items = self.store.batch_items(batch_id)
        total = len(items)
        done = sum(1 for i in items if i["status"] == "succeeded")
        failed = sum(1 for i in items if i["status"] == "failed")
        pending = total - done - failed
        if row["status"] == "draft":
            status = "draft"
        elif pending:
            status = "processing"
        elif failed == 0:
            status = "succeeded"
        elif done == 0:
            status = "failed"
        else:
            status = "partial"
        progress = SimpleNamespace(
            total_items=total, succeeded_items=done, failed_items=failed, pending_items=pending,
            percent_complete=100.0 if total == 0 else round(100.0 * (done + failed) / total, 2),
        )
        return SimpleNamespace(batch_id=batch_id, status=status, metadata=row["metadata"],
                               created_at=row["created_at"], progress=progress)

    def create(self, metadata: Optional[dict] = None, **_: Any):
        return self._summary(self.store.create_batch(metadata)["batch_id"])

    def add(self, batch_id: str, items: Iterable[Any], **_: Any):
        row = self.store.get_batch_row(batch_id)
        if row is None:
            raise NotFoundError(body=f"batch not found: {batch_id}")
        if row["status"] != "draft":
            raise ApiError(status_code=400, body="batch is no longer a draft")
        prepared = []
        for item in items:
            get = (lambda k, d=None: item.get(k, d)) if isinstance(item, dict) else (lambda k, d=None: getattr(item, k, d))
            gid = get("graph_id")
            self._require_graph(gid or "")
            data = get("data")
            if not isinstance(data, str) or not data.strip():
                raise ApiError(status_code=400, body="item data must be a non-empty string")
            prepared.append({"graph_id": gid, "data": data, "type": get("data_type") or "text",
                             "source_description": get("source_description"),
                             "metadata": get("metadata"), "created_at": get("created_at")})
        created = self.store.add_batch_items(batch_id, prepared)
        return [self._item_obj(c | {"status": "pending", "error": None}) for c in created]

    def process(self, batch_id: str, **_: Any):
        if self.store.get_batch_row(batch_id) is None:
            raise NotFoundError(body=f"batch not found: {batch_id}")
        self.store.start_batch(batch_id)
        self._owner.notify_worker()
        return self._summary(batch_id)

    def get(self, batch_id: str, **_: Any):
        return self._summary(batch_id)

    def list(self, limit: Optional[int] = None, cursor: Any = None, **_: Any):
        size = max(1, int(limit or DEFAULT_PAGE))
        rows = self.store.list_batch_rows(size + 1, _parse_cursor(cursor))
        more = len(rows) > size
        rows = rows[:size]
        return SimpleNamespace(
            batches=[self._summary(r["batch_id"]) for r in rows],
            next_cursor=rows[-1]["_rowid"] if more and rows else None,
        )

    def list_items(self, batch_id: str, limit: Optional[int] = None, cursor: Any = None, **_: Any):
        if self.store.get_batch_row(batch_id) is None:
            raise NotFoundError(body=f"batch not found: {batch_id}")
        size = max(1, int(limit or DEFAULT_PAGE))
        after = _parse_cursor(cursor)
        rows = self.store.batch_items(batch_id, size + 1, -1 if after is None else after)
        more = len(rows) > size
        rows = rows[:size]
        return SimpleNamespace(
            items=[self._item_obj(r) for r in rows],
            next_cursor=rows[-1]["sequence_index"] if more and rows else None,
        )

    @staticmethod
    def _item_obj(d: Dict[str, Any]) -> SimpleNamespace:
        return SimpleNamespace(
            sequence_index=d["sequence_index"], episode_uuid=d["episode_uuid"],
            source_uuid=d["episode_uuid"], graph_id=d["graph_id"], status=d["status"],
            error=d["error"], type="graph_episode",
        )


class LocalZep:
    """Process-local handle on the SQLite graph; see module docstring for the surface."""

    def __init__(self, store: Optional[LocalGraphStore] = None, extractor: Optional[Extractor] = None,
                 start_workers: bool = True):
        self.store = store or get_store()
        self._extractor = extractor
        self._start_workers = start_workers
        self._pool: Optional[WorkerPool] = None
        self._pool_lock = threading.Lock()
        self.graph = _GraphResource(self)
        self.batch = _BatchResource(self)

    @property
    def pool(self) -> WorkerPool:
        with self._pool_lock:
            if self._pool is None:
                self._pool = WorkerPool(self.store, self._extractor)
            return self._pool

    def notify_worker(self) -> None:
        if self._start_workers:
            self.pool.notify()

    def close(self) -> None:
        if self._pool is not None:
            self._pool.stop()


_CLIENT: Optional[LocalZep] = None
_CLIENT_PID: Optional[int] = None
_CLIENT_LOCK = threading.Lock()


def get_local_zep() -> LocalZep:
    """Process-wide client (re-created in a forked child)."""
    global _CLIENT, _CLIENT_PID
    with _CLIENT_LOCK:
        if _CLIENT is None or _CLIENT_PID != os.getpid():
            _CLIENT, _CLIENT_PID = LocalZep(), os.getpid()
        return _CLIENT


def reset_local_zep() -> None:
    global _CLIENT, _CLIENT_PID
    with _CLIENT_LOCK:
        if _CLIENT is not None and _CLIENT_PID == os.getpid():
            _CLIENT.close()
        _CLIENT, _CLIENT_PID = None, None


def resume_pending() -> int:
    """Start-up hook: free claims of dead processes and process what they left behind."""
    client = get_local_zep()
    client.store.release_dead_claims(include_self=True)
    pending = client.store.pending_episode_count()
    if pending:
        client.notify_worker()
    return pending
