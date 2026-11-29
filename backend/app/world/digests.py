# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Round digests: what the simulated agents wrote in a round goes back into the graph.

After every round of a platform the simulation subprocess builds one plain-text digest of the
round's posts and comments and queues it as one episode of the simulation's graph. The graph's
worker extracts it later (one extraction call per digest, so at most one per round and platform);
queueing is one quick insert, the round loop does not wait for the extraction. A round without a
post or comment makes no digest. ``MIROFISH_ROUND_DIGESTS=0`` switches the feature off.

The episode is marked as simulation material in its source description and metadata, so that the
agents' own words are never mistaken for a source document.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger("mirofish.digests")

MAX_DIGEST_CHARS = 3000
MAX_LINE_CHARS = 400
SOURCE_MARKER = "simulation material"


def digests_enabled() -> bool:
    raw = (os.environ.get("MIROFISH_ROUND_DIGESTS") or "").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _clean(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _line(action: Dict[str, Any]) -> Optional[str]:
    kind = str(action.get("action_type") or "").upper()
    args = action.get("action_args") or {}
    who = _clean(action.get("agent_name") or f"Agent {action.get('agent_id', '?')}", 80)
    if kind == "CREATE_POST":
        text = _clean(args.get("content"), MAX_LINE_CHARS)
        return f"{who} posted: {text}" if text else None
    if kind == "CREATE_COMMENT":
        text = _clean(args.get("content"), MAX_LINE_CHARS)
        if not text:
            return None
        author = _clean(args.get("post_author_name"), 80)
        return f"{who} commented on {author}'s post: {text}" if author else f"{who} commented: {text}"
    if kind == "QUOTE_POST":
        text = _clean(args.get("quote_content") or args.get("content"), MAX_LINE_CHARS)
        return f"{who} quoted a post: {text}" if text else None
    return None


def build_digest(platform: str, round_num: int, actions: Iterable[Dict[str, Any]]) -> Optional[str]:
    """``"Round N on <platform>: ..."`` from the round's posts and comments, at most 3,000 characters.

    ``actions`` are the round's new rows as the simulation script reads them (agent name, action
    type, arguments). None when the round has no post or comment.
    """
    lines: List[str] = [line for line in (_line(a) for a in actions) if line]
    if not lines:
        return None
    head = f"Round {int(round_num)} on {platform}: "
    text = head + " | ".join(lines)
    if len(text) > MAX_DIGEST_CHARS:
        text = text[: MAX_DIGEST_CHARS - 1].rstrip() + "…"
    return text


def source_description(platform: str, round_num: int) -> str:
    return f"{SOURCE_MARKER}: round {int(round_num)} on {platform}, written by simulated agents"


def enqueue_digest(graph_id: str, platform: str, round_num: int, actions: Iterable[Dict[str, Any]],
                   simulation_id: Optional[str] = None, client: Any = None) -> Optional[str]:
    """Queue the digest of one round as an episode of ``graph_id``; returns the episode uuid or None.

    Never raises: a digest that cannot be queued is logged and the simulation goes on.
    """
    if not graph_id or not digests_enabled():
        return None
    try:
        text = build_digest(platform, round_num, actions)
        if text is None:
            return None
        if client is None:
            from ..local_graph.client import get_local_zep

            client = get_local_zep()
        episode = client.graph.add(
            graph_id=graph_id, data=text, type="text",
            source_description=source_description(platform, round_num),
            metadata={"origin": "simulation", "kind": "round_digest", "platform": platform,
                      "round": int(round_num), "simulation_id": simulation_id},
        )
        return getattr(episode, "uuid", None)
    except Exception:  # noqa: BLE001
        logger.warning("could not queue the digest of round %s on %s", round_num, platform, exc_info=True)
        return None
