# Added by the mirofish-local fork (2026-11-29, package F4b). AGPL-3.0.
"""Batched decisions of the crowd: one model call for a batch of personas, one action each.

``decide(batch, action_names) -> (decisions, dropped)``. ``batch`` items are
``{agent_id, persona, note, feed: [{post_id, author, text, likes, comments: [{comment_id, text}]}]}``.
A ``Decision`` is ``{agent_id, action, args}``. The call uses the stage ``actions``. Each persona's
feed is labelled with its own agent id only and is data (capped, between random boundaries).

Validation: the action must be one of ``action_names`` (compared case-insensitively, returned as
spelled there); ids in ``args`` must be ids of that persona's own feed; the arguments an action takes
are fixed in ``ACTION_ARGS`` (anything else is removed); an action name that is allowed but not in
``ACTION_ARGS`` and not argument-free is dropped, since the arguments it needs are unknown here. A
persona without a valid decision (invalid, missing, duplicate answers, the call failed) counts in
``dropped``; the caller records it with ``usage.record_dropped(scope_dir, dropped)``. Ask for at most
~10 personas per call (the setting ``crowd_batch`` is capped at 20).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from . import promptkit
from .llm import chat_json_stage

logger = logging.getLogger("mirofish.crowd")

# action -> (argument names, which of them are ids of the feed)
ACTION_ARGS: Dict[str, Tuple[str, ...]] = {
    "create_post": ("content",),
    "create_comment": ("post_id", "content"),
    "quote_post": ("post_id", "content"),
    "like_post": ("post_id",),
    "dislike_post": ("post_id",),
    "repost": ("post_id",),
    "like_comment": ("comment_id",),
    "dislike_comment": ("comment_id",),
    "do_nothing": (),
    "refresh": (),
    "trend": (),
}
POST_ID_ACTIONS = {"create_comment", "quote_post", "like_post", "dislike_post", "repost"}
COMMENT_ID_ACTIONS = {"like_comment", "dislike_comment"}
TEXT_ACTIONS = {"create_post", "create_comment", "quote_post"}

PERSONA_LIMIT = 800
NOTE_LIMIT = 400
POST_LIMIT = 300
COMMENT_LIMIT = 160
MAX_POSTS = 8
MAX_COMMENTS = 4
CONTENT_LIMIT = 600

SYSTEM = (
    "You play several social media users at once. For each user you get a persona, a memory note and the "
    "feed that user sees. Choose exactly one action per user, as that user would, using only that user's own "
    "feed ids. A user whose feed is empty writes a post about the product or the topic itself and never "
    "mentions the feed or that it is quiet. " + promptkit.DATA_RULE + "Reply with one JSON object only."
)


def _int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number == int(number) else None


def _ids(item: Dict[str, Any]) -> Tuple[List[int], List[int]]:
    posts, comments = [], []
    for post in item.get("feed") or []:
        if not isinstance(post, dict):
            continue
        post_id = _int(post.get("post_id"))
        if post_id is not None:
            posts.append(post_id)
        for comment in post.get("comments") or []:
            comment_id = _int(comment.get("comment_id")) if isinstance(comment, dict) else None
            if comment_id is not None:
                comments.append(comment_id)
    return posts, comments


def _feed_text(item: Dict[str, Any]) -> str:
    lines = []
    for post in [p for p in (item.get("feed") or []) if isinstance(p, dict)][:MAX_POSTS]:
        lines.append(f"post_id={_int(post.get('post_id'))} by {promptkit.clean_text(post.get('author'), 60)} "
                     f"({_int(post.get('likes')) or 0} likes): {promptkit.clean_text(post.get('text'), POST_LIMIT)}")
        for comment in [c for c in (post.get("comments") or []) if isinstance(c, dict)][:MAX_COMMENTS]:
            lines.append(f"  comment_id={_int(comment.get('comment_id'))}: "
                         f"{promptkit.clean_text(comment.get('text'), COMMENT_LIMIT)}")
    return "\n".join(lines) or "(the feed is empty)"


def build_messages(batch: List[Dict[str, Any]], allowed: List[str]) -> List[Dict[str, str]]:
    mark = promptkit.boundary()
    personas = []
    blocks = []
    for item in batch:
        agent_id = _int(item.get("agent_id"))
        posts, comments = _ids(item)
        personas.append({"agent_id": agent_id, "post_ids": posts[:MAX_POSTS],
                         "comment_ids": comments[: MAX_POSTS * MAX_COMMENTS]})
        persona = promptkit.wrap(f"PERSONA of agent {agent_id}", item.get("persona"), PERSONA_LIMIT, mark)
        note = promptkit.wrap(f"MEMORY of agent {agent_id}", item.get("note") or "(nothing yet)", NOTE_LIMIT, mark)
        feed_lines = _feed_text(item)
        feed = f"<<<FEED of agent {agent_id} {mark}>>>\n{feed_lines.replace('<<<', '< < <')}\n<<<END FEED of agent {agent_id} {mark}>>>"
        blocks.append(f"=== agent {agent_id} ===\n{persona}\n{note}\n{feed}")
    user = promptkit.request(
        "decisions", {"allowed_actions": list(allowed), "personas": personas}, blocks,
        'Reply with {"decisions": [{"agent_id": int, "action": one of allowed_actions, "args": {...}}]}, one '
        "entry per agent. args: create_post {content}; create_comment {post_id, content}; quote_post "
        "{post_id, content}; like_post, dislike_post, repost {post_id}; like_comment, dislike_comment "
        "{comment_id}. Use only post_ids and comment_ids listed in that agent's own entry in INPUT_JSON.")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def validate(raw: Any, batch: List[Dict[str, Any]], allowed: List[str]) -> List[Dict[str, Any]]:
    """The valid decisions of ``raw`` in batch order, at most one per persona (the first valid one)."""
    names = {str(a).lower(): str(a) for a in allowed}
    own = {}
    for item in batch:
        agent_id = _int(item.get("agent_id"))
        if agent_id is not None:
            own[agent_id] = _ids(item)
    entries = raw.get("decisions") if isinstance(raw, dict) else None
    chosen: Dict[int, Dict[str, Any]] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        agent_id = _int(entry.get("agent_id"))
        if agent_id not in own or agent_id in chosen:
            continue
        action = names.get(str(entry.get("action") or "").strip().lower())
        key = (action or "").lower()
        if action is None or key not in ACTION_ARGS:
            continue
        given = entry.get("args") if isinstance(entry.get("args"), dict) else {}
        posts, comments = own[agent_id]
        args: Dict[str, Any] = {}
        ok = True
        for arg in ACTION_ARGS[key]:
            if arg == "content":
                text = promptkit.clean_text(given.get("content"), CONTENT_LIMIT)
                if not text:
                    ok = False
                args["content"] = text
            else:
                number = _int(given.get(arg))
                if number is None or number not in (posts if arg == "post_id" else comments):
                    ok = False
                args[arg] = number
        if ok:
            chosen[agent_id] = {"agent_id": agent_id, "action": action, "args": args}
    return [chosen[_int(i.get("agent_id"))] for i in batch if _int(i.get("agent_id")) in chosen]


def decide(batch: List[Dict[str, Any]], action_names: List[str],
           scope_dir: Optional[str] = None) -> Tuple[List[Dict[str, Any]], int]:
    """One ``[task:decisions]`` call for ``batch``; returns (valid decisions, number of personas dropped).

    ``scope_dir`` is where the call's usage is counted (default: the thread's scope, see ``usage.scope``).
    """
    batch = [item for item in batch if isinstance(item, dict)]
    if not batch:
        return [], 0
    try:
        raw = chat_json_stage("actions", build_messages(batch, list(action_names)), scope_dir=scope_dir,
                              temperature=0.7, max_tokens=2000)
    except Exception:  # noqa: BLE001 - the round goes on without this batch
        logger.warning("decision call failed; the whole batch is dropped", exc_info=True)
        return [], len(batch)
    decisions = validate(raw, batch, list(action_names))
    return decisions, len(batch) - len(decisions)
