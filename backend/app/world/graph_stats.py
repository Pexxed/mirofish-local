# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Quality of a graph: is it connected, or only a list of names?"""

from __future__ import annotations

from typing import Any, Dict, Iterable


def stats_from(nodes: Iterable[Dict[str, Any]], edges: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts for rows as the local store returns them (``uuid``, ``source_node_uuid``, ``target_node_uuid``)."""
    ids = [n["uuid"] for n in nodes]
    parent = {i: i for i in ids}

    def find(i: str) -> str:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    degree = {i: 0 for i in ids}
    edge_count = 0
    names: Dict[str, int] = {}
    for e in edges:
        edge_count += 1
        a, b = e.get("source_node_uuid"), e.get("target_node_uuid")
        names[e.get("name") or ""] = names.get(e.get("name") or "", 0) + 1
        if a in degree and b in degree:
            parent[find(a)] = find(b)
        for end in (a, b):
            if end in degree:
                degree[end] += 1
    total = len(ids)
    isolated = sum(1 for d in degree.values() if d == 0)
    sizes: Dict[str, int] = {}
    for i in ids:
        root = find(i)
        sizes[root] = sizes.get(root, 0) + 1
    return {
        "nodes": total,
        "edges": edge_count,
        "edges_per_node": round(edge_count / total, 3) if total else 0.0,
        "isolated_nodes": isolated,
        "isolated_share": round(isolated / total, 3) if total else 0.0,
        "components": len(sizes),
        "largest_component": max(sizes.values()) if sizes else 0,
        "edge_types": dict(sorted(names.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def graph_stats(store: Any, graph_id: str) -> Dict[str, Any]:
    return {"graph_id": graph_id, **stats_from(store.all_nodes(graph_id), store.all_edges(graph_id))}
