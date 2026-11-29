# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Model calls, tokens and time per stage, kept in ``usage.json`` in a scope folder.

A scope folder is the folder of a project (ontology, graph extraction) or of a simulation
(personas, configuration, actions, verdict, report). ``usage.json`` looks like::

    {"extraction": {"calls": 9, "failed": 1, "input_tokens": 5000, "output_tokens": 800,
                    "ms": 41000, "by_model": {"haiku": 9}}, "report": {...}}

``calls`` counts every request that was sent, failed ones included (``failed`` is the share of them
that raised). Tokens come from the answer's OpenAI-shaped ``usage``; an answer without it counts the
call with 0 tokens. Writers in several threads and in several processes (the Flask process and the
simulation subprocess) are serialised by a lock file next to ``usage.json``.

This module imports nothing from the rest of the back end at load time.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
import time
from typing import Any, Dict, Iterator, Optional

try:  # POSIX; the fork targets macOS and Linux
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

logger = logging.getLogger("mirofish.usage")

USAGE_FILE = "usage.json"
_THREAD_LOCK = threading.Lock()
_local = threading.local()
_GRAPH_SCOPES: Dict[str, str] = {}


# ------------------------------------------------------------------ scope of the current thread
@contextlib.contextmanager
def scope(scope_dir: Optional[str]) -> Iterator[None]:
    """Calls made by this thread (through a client that has no scope of its own) count in ``scope_dir``."""
    previous = getattr(_local, "scope", None)
    _local.scope = scope_dir
    try:
        yield
    finally:
        _local.scope = previous


def current_scope() -> Optional[str]:
    return getattr(_local, "scope", None)


# ------------------------------------------------------------------ folders
def simulation_dir(simulation_id: str) -> Optional[str]:
    if not isinstance(simulation_id, str) or not simulation_id or os.sep in simulation_id or simulation_id.startswith("."):
        return None
    from ..services.simulation_manager import SimulationManager

    return os.path.join(SimulationManager.SIMULATION_DATA_DIR, simulation_id)


def project_dir(project_id: str) -> Optional[str]:
    if not isinstance(project_id, str) or not project_id or os.sep in project_id or project_id.startswith("."):
        return None
    from ..models.project import ProjectManager

    return os.path.join(ProjectManager.PROJECTS_DIR, project_id)


def register_graph_scope(graph_id: str, scope_dir: str) -> None:
    _GRAPH_SCOPES[graph_id] = scope_dir


def graph_scope(graph_id: str) -> Optional[str]:
    """The project folder whose ``project.json`` names ``graph_id`` (None when no project does)."""
    known = _GRAPH_SCOPES.get(graph_id)
    if known and os.path.isdir(known):
        return known
    try:
        from ..models.project import ProjectManager

        root = ProjectManager.PROJECTS_DIR
        for name in os.listdir(root):
            meta = os.path.join(root, name, "project.json")
            try:
                with open(meta, "r", encoding="utf-8") as handle:
                    if json.load(handle).get("graph_id") == graph_id:
                        _GRAPH_SCOPES[graph_id] = os.path.join(root, name)
                        return _GRAPH_SCOPES[graph_id]
            except (OSError, ValueError, AttributeError):
                continue
    except Exception:  # noqa: BLE001 - usage is bookkeeping and never breaks a call
        logger.debug("could not look up the project of graph %s", graph_id, exc_info=True)
    return None


# ------------------------------------------------------------------ counting
def _field(obj: Any, *names: str) -> Any:
    for name in names:
        value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if value is not None:
            return value
    return None


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def tokens_of(response_or_usage: Any) -> tuple:
    """(input, output) tokens of an OpenAI-shaped answer or of its ``usage`` object; (0, 0) if absent."""
    if response_or_usage is None:
        return 0, 0
    usage = _field(response_or_usage, "usage")
    if usage is None:
        usage = response_or_usage
    if usage is None or isinstance(usage, (str, bytes, int, float)):
        return 0, 0
    return (
        _count(_field(usage, "prompt_tokens", "input_tokens")),
        _count(_field(usage, "completion_tokens", "output_tokens")),
    )


def _empty() -> Dict[str, Any]:
    return {"calls": 0, "failed": 0, "input_tokens": 0, "output_tokens": 0, "ms": 0, "by_model": {}}


@contextlib.contextmanager
def _locked(scope_dir: str) -> Iterator[None]:
    os.makedirs(scope_dir, exist_ok=True)
    with _THREAD_LOCK:
        handle = open(os.path.join(scope_dir, USAGE_FILE + ".lock"), "a")
        try:
            if fcntl is not None:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield
        finally:
            try:
                if fcntl is not None:
                    fcntl.flock(handle, fcntl.LOCK_UN)
            finally:
                handle.close()


def _load(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def record(scope_dir: Optional[str], stage: str, model: str, response_or_usage: Any, ms: float,
           failed: bool = False) -> None:
    """Count one call of ``stage`` in ``scope_dir`` (no scope: nothing is written)."""
    if not scope_dir:
        return
    tokens_in, tokens_out = tokens_of(response_or_usage)
    def apply(data: Dict[str, Any]) -> None:
        entry = data.get(stage)
        if not isinstance(entry, dict):
            entry = _empty()
        entry = {**_empty(), **entry}
        entry["calls"] = _count(entry["calls"]) + 1
        entry["failed"] = _count(entry["failed"]) + (1 if failed else 0)
        entry["input_tokens"] = _count(entry["input_tokens"]) + tokens_in
        entry["output_tokens"] = _count(entry["output_tokens"]) + tokens_out
        entry["ms"] = _count(entry["ms"]) + int(max(0.0, ms))
        by_model = entry["by_model"] if isinstance(entry["by_model"], dict) else {}
        by_model[str(model)] = _count(by_model.get(str(model))) + 1
        entry["by_model"] = by_model
        data[stage] = entry

    _update(scope_dir, apply)


def _update(scope_dir: str, change: Any) -> None:
    """Read ``usage.json`` under the lock, apply ``change(data)``, write it back atomically."""
    path = os.path.join(scope_dir, USAGE_FILE)
    with _locked(scope_dir):
        data = _load(path)
        change(data)
        handle, temp = tempfile.mkstemp(dir=scope_dir, prefix=".usage-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(data, out, ensure_ascii=False, indent=2)
            os.replace(temp, path)
        except BaseException:
            if os.path.exists(temp):
                os.unlink(temp)
            raise


def record_dropped(scope_dir: Optional[str], n: int) -> None:
    """Add ``n`` invalid or missing batched decisions to ``usage.actions.dropped``."""
    n = _count(n)
    if not scope_dir or n == 0:
        return

    def apply(data: Dict[str, Any]) -> None:
        entry = data.get("actions")
        entry = {**_empty(), **entry} if isinstance(entry, dict) else _empty()
        entry["dropped"] = _count(entry.get("dropped")) + n
        data["actions"] = entry

    _update(scope_dir, apply)


def safe_record(*args: Any, **kwargs: Any) -> None:
    """``record`` that only logs: bookkeeping must never fail a model call."""
    try:
        record(*args, **kwargs)
    except Exception:  # noqa: BLE001
        logger.warning("could not record usage", exc_info=True)


def read(scope_dir: str) -> Dict[str, Any]:
    """The usage of a scope folder; ``actions`` is always there and carries ``dropped`` (0 if absent)."""
    data = _load(os.path.join(scope_dir, USAGE_FILE))
    entry = data.get("actions")
    entry = {**_empty(), **entry} if isinstance(entry, dict) else _empty()
    entry["dropped"] = _count(entry.get("dropped"))
    data["actions"] = entry
    return data


# ------------------------------------------------------------------ the simulation's agents (camel)
def instrument_model(model: Any, scope_dir: Optional[str], stage: str, model_name: str) -> Any:
    """Count the calls of a camel model backend (``_run`` and ``_arun``) in ``scope_dir``.

    The OASIS agents call the model through camel, not through ``create_chat_completion``.
    """
    if not scope_dir:
        return model

    def wrap(original: Any, is_async: bool) -> Any:
        if is_async:
            async def call(*args: Any, **kwargs: Any) -> Any:
                started = time.monotonic()
                try:
                    result = await original(*args, **kwargs)
                except BaseException:
                    safe_record(scope_dir, stage, model_name, None, (time.monotonic() - started) * 1000, True)
                    raise
                safe_record(scope_dir, stage, model_name, result, (time.monotonic() - started) * 1000)
                return result
        else:
            def call(*args: Any, **kwargs: Any) -> Any:
                started = time.monotonic()
                try:
                    result = original(*args, **kwargs)
                except BaseException:
                    safe_record(scope_dir, stage, model_name, None, (time.monotonic() - started) * 1000, True)
                    raise
                safe_record(scope_dir, stage, model_name, result, (time.monotonic() - started) * 1000)
                return result
        return call

    if hasattr(model, "_arun"):
        model._arun = wrap(model._arun, True)
    if hasattr(model, "_run"):
        model._run = wrap(model._run, False)
    return model
