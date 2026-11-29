# Added by the mirofish-local fork (2026-11-29, package F4b). AGPL-3.0.
"""One-call helpers: a chat or JSON answer of one stage, counted in a scope folder.

They wrap upstream's ``LLMClient`` (``app.utils.llm_client``), which picks the stage's model
(``world.models.model_for``) and records every call in ``usage.json`` of ``scope_dir`` (a world
folder, a project folder or a simulation folder; ``None`` means the scope of the calling thread, and
no scope means nothing is counted). They live here and not in ``models.py`` because they import the
back end; ``models.py`` stays importable by the simulation scripts without the app's dependencies.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _client(stage: str, scope_dir: Optional[str]) -> Any:
    from ..utils.llm_client import LLMClient

    return LLMClient(stage=stage, scope_dir=scope_dir)


def chat_json_stage(stage: str, messages: List[Dict[str, str]], scope_dir: Optional[str] = None,
                    **kw: Any) -> Dict[str, Any]:
    """``LLMClient(stage=...).chat_json(messages, **kw)``; ``kw`` is passed on (temperature, max_tokens ...)."""
    return _client(stage, scope_dir).chat_json(messages, **kw)


def chat_stage(stage: str, messages: List[Dict[str, str]], scope_dir: Optional[str] = None,
               **kw: Any) -> str:
    """``LLMClient(stage=...).chat(messages, **kw)``."""
    return _client(stage, scope_dir).chat(messages, **kw)
