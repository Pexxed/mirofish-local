# Added by the mirofish-local fork (2026-11-28, package F2). AGPL-3.0.
"""A token counter for camel that needs no download.

camel falls back to tiktoken when a model is created without a token counter, and tiktoken fetches its
encoding file from the internet the first time it is used. The simulation processes must not reach the
internet, so they pass this counter instead: it estimates tokens as characters / 4.

camel only uses the count to trim the conversation memory to the model's context window, so an estimate is
enough. Set MIROFISH_TIKTOKEN=1 to get upstream's behaviour (tiktoken) back.
"""

import os
from typing import Any, Dict, List

from camel.utils import BaseTokenCounter

CHARS_PER_TOKEN = 4


def _text_of(message: Dict[str, Any]) -> str:
    """All text of one OpenAI-format message (string content or a list of content parts)."""
    content = message.get("content")
    parts: List[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
            elif isinstance(part, str):
                parts.append(part)
    for key in ("name", "role"):
        value = message.get(key)
        if isinstance(value, str):
            parts.append(value)
    calls = message.get("tool_calls")
    if calls:
        parts.append(str(calls))
    return "".join(parts)


class OfflineTokenCounter(BaseTokenCounter):
    """Estimates tokens as characters / 4 (rounded up). Never touches the network."""

    def count_tokens_from_messages(self, messages: List[Any]) -> int:
        total = 0
        for message in messages:
            total += 3 + -(-len(_text_of(message)) // CHARS_PER_TOKEN)  # 3 tokens of framing per message
        return total + 3

    def encode(self, text: str) -> List[int]:
        # One id per estimated token; the ids carry no meaning (camel only uses the length).
        return list(range(-(-len(text) // CHARS_PER_TOKEN)))

    def decode(self, token_ids: List[int]) -> str:
        raise NotImplementedError("OfflineTokenCounter cannot decode: it only estimates counts")


def token_counter_kwargs() -> Dict[str, Any]:
    """Keyword arguments for ModelFactory.create(): the offline counter, unless MIROFISH_TIKTOKEN=1."""
    if os.environ.get("MIROFISH_TIKTOKEN") == "1":
        return {}
    return {"token_counter": OfflineTokenCounter()}
