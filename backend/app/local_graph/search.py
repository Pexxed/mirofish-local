# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""Query tokenising and FTS5 (bm25) search with a LIKE fallback.

User text is never concatenated into SQL: FTS terms are quoted phrases passed
as one bound parameter, LIKE patterns are bound parameters with escaping.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Tuple

from .store import LocalGraphStore

_CJK = r"぀-ヿ㐀-䶿一-鿿가-힯"
_CJK_RUN = re.compile(f"[{_CJK}]+")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
MAX_TERMS = 48


def tokenize_query(query: str) -> Tuple[List[str], List[str]]:
    """Return ``(fts_terms, like_terms)``.

    FTS terms are at least 3 characters (the trigram tokenizer cannot match less);
    CJK runs are split into overlapping 3-grams. LIKE terms are whole words and
    CJK runs of 1+ characters, used when FTS finds nothing.
    """
    fts: List[str] = []
    like: List[str] = []
    for word in _WORD.findall(query or ""):
        parts: List[str] = []
        pos = 0
        for m in _CJK_RUN.finditer(word):
            if m.start() > pos:
                parts.append(word[pos:m.start()])
            run = m.group(0)
            if len(run) >= 3:
                fts.extend(run[i:i + 3] for i in range(len(run) - 2))
            like.append(run)
            pos = m.end()
        if pos < len(word):
            parts.append(word[pos:])
        for part in parts:
            if len(part) >= 3:
                fts.append(part.casefold())
            if len(part) >= 2:
                like.append(part.casefold())
    # Two-letter Latin words match almost any text as substrings; keep them only
    # when nothing longer is available (e.g. a query that is just "Bo").
    if any(len(t) >= 3 for t in like):
        like = [t for t in like if len(t) >= 3 or _CJK_RUN.search(t)]
    return _dedupe(fts)[:MAX_TERMS], _dedupe(like)[:MAX_TERMS]


def _dedupe(items: List[str]) -> List[str]:
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def fts_match_expression(terms: List[str]) -> str:
    # Terms contain only letters/digits (see _WORD), so quoting is sufficient.
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)


def _like_score(texts: List[str], terms: List[str]) -> int:
    haystack = " ".join(t or "" for t in texts).casefold()
    return sum(1 for term in terms if term.casefold() in haystack)


def _like_rank(rows: List[Dict[str, Any]], fields: Callable[[Dict[str, Any]], List[str]],
               terms: List[str], limit: int) -> List[Dict[str, Any]]:
    scored = [(_like_score(fields(r), terms), i, r) for i, r in enumerate(rows)]
    scored = [s for s in scored if s[0] > 0]
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [r for _, _, r in scored[:limit]]


def search_nodes(store: LocalGraphStore, graph_id: str, query: str, limit: int) -> List[Dict[str, Any]]:
    fts_terms, like_terms = tokenize_query(query)
    if fts_terms:
        rows = store.fts_nodes(graph_id, fts_match_expression(fts_terms), limit)
        if rows:
            return rows
    if like_terms:
        return _like_rank(store.all_nodes(graph_id), lambda r: [r["name"], r["summary"]], like_terms, limit)
    return []


def search_edges(store: LocalGraphStore, graph_id: str, query: str, limit: int) -> List[Dict[str, Any]]:
    fts_terms, like_terms = tokenize_query(query)
    if fts_terms:
        rows = store.fts_edges(graph_id, fts_match_expression(fts_terms), limit)
        if rows:
            return rows
    if like_terms:
        return _like_rank(store.all_edges(graph_id), lambda r: [r["fact"], r["name"]], like_terms, limit)
    return []


def search_episodes(store: LocalGraphStore, graph_id: str, query: str, limit: int) -> List[Dict[str, Any]]:
    fts_terms, like_terms = tokenize_query(query)
    if fts_terms:
        rows = store.fts_episodes(graph_id, fts_match_expression(fts_terms), limit)
        if rows:
            return rows
    if like_terms:
        return _like_rank(store.all_episodes(graph_id), lambda r: [r["data"]], like_terms, limit)
    return []
