# Added by the mirofish-local fork (2026-11-29, package F4b). AGPL-3.0.
"""Per-persona memory notes, by rule (no model).

``notes.json`` in the world folder maps agent id (as a string) to a short text of at most 400
characters, newest entry first, entries separated by `` | ``. ``update_notes(world_dir, round_actions,
feeds)``:

* ``round_actions``: list of ``{agent_id, action, args}`` of the round (``args`` as in a crowd
  ``Decision``; the usual keys ``content``, ``post_id``, ``comment_id``); an item may carry ``round``.
* ``feeds``: ``{agent_id: [feed item as in CrowdInput]}``, what each persona saw.
* ``round_num`` (optional keyword): labels the entry ``R<n>``; default the ``round`` of the items.

One entry per persona and call: what it did (posted, commented, liked ...) with the author of the post
it reacted to (found in its own feed), and the most liked thing it saw. A persona that neither acted
nor saw anything keeps its note. Entries that no longer fit are cut from the oldest end. The result is
deterministic. Returns the notes dict.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict, Iterable, List, Optional

from . import promptkit

NOTES_FILE = "notes.json"
NOTE_LIMIT = 400
SEPARATOR = " | "
TEXT_CHARS = 60
VERBS = {"create_post": "posted", "create_comment": "commented", "quote_post": "quoted",
         "like_post": "liked", "dislike_post": "disliked", "repost": "reposted",
         "like_comment": "liked a comment on", "dislike_comment": "disliked a comment on"}


def load_notes(world_dir: str) -> Dict[str, str]:
    try:
        with open(os.path.join(world_dir, NOTES_FILE), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _int(value: Any) -> Optional[int]:
    try:
        return None if isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None


def _snip(text: Any) -> str:
    text = promptkit.clean_text(text, 500).replace(SEPARATOR.strip(), "/")
    return text if len(text) <= TEXT_CHARS else text[: TEXT_CHARS - 1].rstrip() + "…"


def _post_author(feed: List[Dict[str, Any]], args: Dict[str, Any]) -> str:
    post_id, comment_id = _int(args.get("post_id")), _int(args.get("comment_id"))
    for post in feed:
        if not isinstance(post, dict):
            continue
        if post_id is not None and _int(post.get("post_id")) == post_id:
            return promptkit.clean_text(post.get("author"), 40).replace("|", "/")
        for comment in post.get("comments") or []:
            if comment_id is not None and isinstance(comment, dict) and _int(comment.get("comment_id")) == comment_id:
                return promptkit.clean_text(post.get("author"), 40).replace("|", "/")
    return ""


def _entry(actions: List[Dict[str, Any]], feed: List[Dict[str, Any]], label: str) -> str:
    parts: List[str] = []
    for action in actions:
        kind = str(action.get("action") or "").lower()
        args = action.get("args") if isinstance(action.get("args"), dict) else {}
        verb = VERBS.get(kind)
        if verb is None:
            continue
        author = _post_author(feed, args)
        text = _snip(args.get("content")) if kind in ("create_post", "create_comment", "quote_post") else ""
        if kind == "create_post":
            parts.append(f'posted "{text}"' if text else "posted")
        elif author:
            parts.append(f"{verb} {author}'s post" + (f' "{text}"' if text else ""))
        else:
            parts.append(verb + (f' "{text}"' if text else ""))
    posts = [p for p in feed if isinstance(p, dict)]
    if posts:
        top = sorted(posts, key=lambda p: (-(_int(p.get("likes")) or 0), _int(p.get("post_id")) or 0))[0]
        parts.append(f'saw {len(posts)} posts, top by {promptkit.clean_text(top.get("author"), 40).replace("|", "/")}: "{_snip(top.get("text"))}"')
    if not parts:
        return ""
    return (f"{label}: " if label else "") + "; ".join(parts)


def _fit(entries: List[str]) -> str:
    """Newest first, oldest entries dropped until it fits; a single long entry is cut."""
    kept: List[str] = []
    for entry in entries:
        candidate = SEPARATOR.join(kept + [entry])
        if len(candidate) > NOTE_LIMIT:
            if not kept:
                return entry[: NOTE_LIMIT - 1].rstrip() + "…"
            break
        kept.append(entry)
    return SEPARATOR.join(kept)


def update_notes(world_dir: str, round_actions: Iterable[Dict[str, Any]], feeds: Dict[Any, List[Dict[str, Any]]],
                 round_num: Optional[int] = None) -> Dict[str, str]:
    actions: Dict[int, List[Dict[str, Any]]] = {}
    labels: Dict[int, str] = {}
    for item in round_actions or []:
        agent_id = _int(item.get("agent_id")) if isinstance(item, dict) else None
        if agent_id is None:
            continue
        actions.setdefault(agent_id, []).append(item)
        if _int(item.get("round")) is not None:
            labels[agent_id] = f"R{_int(item.get('round'))}"
    seen = {}
    for key, feed in (feeds or {}).items():
        agent_id = _int(key)
        if agent_id is not None and isinstance(feed, list):
            seen[agent_id] = feed
    notes = load_notes(world_dir)
    for agent_id in sorted(set(actions) | set(seen)):
        label = f"R{round_num}" if round_num is not None else labels.get(agent_id, "")
        entry = _entry(actions.get(agent_id, []), seen.get(agent_id, []), label)
        if not entry:
            continue
        old = [e for e in notes.get(str(agent_id), "").split(SEPARATOR) if e]
        notes[str(agent_id)] = _fit([entry] + old)
    os.makedirs(world_dir, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=world_dir, prefix=".notes-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(dict(sorted(notes.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else -1)), out,
                      ensure_ascii=False, indent=2)
        os.replace(temp, os.path.join(world_dir, NOTES_FILE))
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise
    return notes
