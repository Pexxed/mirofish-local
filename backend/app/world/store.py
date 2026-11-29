# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""World state on disk (design note 13.1).

A world lives in ``<worlds dir>/<world_id>/`` (``backend/uploads/worlds`` or ``MIROFISH_WORLDS_DIR``):

    world.json        state: stage, round, ids, settings, last pulse, error
    population.json   written by ``world.population``
    notes.json        persona memory notes, written by ``world.memory``
    pulses.jsonl      one pulse per line, oldest first
    usage.json        model calls and tokens per stage (``world.usage``)
    simulation/       the OASIS simulation folder: profiles, configuration, platform database, logs

Stages: ``building`` -> ``ready`` <-> ``advancing`` / ``paused``; ``failed`` when the build failed.
One advance at a time: ``claim_advance`` flips ``ready`` to ``advancing`` under a lock and raises
``Conflict`` in every other stage. A stage that was left as ``building`` or ``advancing`` by a dead
process is repaired by ``recover`` (the stage is a fact about this process, not only about the disk).

This module imports nothing heavy; the API and the runner build on it.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

STAGES = ("building", "ready", "advancing", "paused", "failed")
EVENT_KINDS = ("news", "rival", "price", "crisis", "viral")
MAX_ROUNDS = 5
MAX_EVENTS = 5
EVENT_CHARS = 500
MAX_SEEDS = 2
SEED_CHARS = 6000
SEED_NAME_CHARS = 120
REQUIREMENT_CHARS = 4000

WORLD_FILE = "world.json"
PULSES_FILE = "pulses.jsonl"
SIMULATION_DIR = "simulation"
_ID_RE = re.compile(r"^w_[0-9a-f]{12}$")
_LOCK = threading.RLock()
_ACTIVE: Dict[str, str] = {}  # world_id -> "building" | "advancing": work running in THIS process


class WorldError(Exception):
    """Base of the errors the API turns into answers."""

    status = 400


class NotFound(WorldError):
    status = 404


class Conflict(WorldError):
    status = 409


class Invalid(WorldError):
    status = 400


# ------------------------------------------------------------------ folders and ids
def root() -> str:
    explicit = (os.environ.get("MIROFISH_WORLDS_DIR") or "").strip()
    if explicit:
        return os.path.abspath(explicit)
    from ..config import Config

    return os.path.abspath(os.path.join(Config.UPLOAD_FOLDER, "worlds"))


def new_id() -> str:
    return "w_" + secrets.token_hex(6)


def valid_id(world_id: Any) -> bool:
    return isinstance(world_id, str) and bool(_ID_RE.match(world_id))


def world_dir(world_id: str) -> str:
    if not valid_id(world_id):
        raise NotFound(f"World not found: {str(world_id)[:40]}")
    return os.path.join(root(), world_id)


def simulation_dir(world_id: str) -> str:
    return os.path.join(world_dir(world_id), SIMULATION_DIR)


def now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ------------------------------------------------------------------ reading and writing
def _atomic_write(path: str, text: str) -> None:
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=folder, prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def load(world_id: str) -> Dict[str, Any]:
    """The state of a world; ``NotFound`` when there is none."""
    path = os.path.join(world_dir(world_id), WORLD_FILE)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        raise NotFound(f"World not found: {world_id}") from None
    if not isinstance(data, dict):
        raise NotFound(f"World not found: {world_id}")
    return data


def save(state: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        state["updated_at"] = now()
        _atomic_write(os.path.join(world_dir(state["world_id"]), WORLD_FILE),
                      json.dumps(state, ensure_ascii=False, indent=2))
    return state


def update(world_id: str, **fields: Any) -> Dict[str, Any]:
    """Read, change the given top-level fields, write."""
    with _LOCK:
        state = load(world_id)
        state.update(fields)
        return save(state)


def create(name: str, requirement: str, settings: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        world_id = new_id()
        while os.path.exists(os.path.join(root(), world_id)):
            world_id = new_id()
        os.makedirs(os.path.join(root(), world_id))
        state = {"world_id": world_id, "name": str(name or "World")[:120], "requirement": requirement,
                 "stage": "building", "round": 0, "settings": settings,
                 "ids": {"project_id": None, "graph_id": None, "simulation_id": None},
                 "last_pulse": None, "error": None, "build_task_id": None, "report_id": None,
                 "pause_pending": False, "created_at": now()}
        _ACTIVE[world_id] = "building"
        return save(state)


def exists(world_id: str) -> bool:
    return valid_id(world_id) and os.path.isfile(os.path.join(world_dir(world_id), WORLD_FILE))


def recover(world_id: str) -> Dict[str, Any]:
    """``load``, repairing a stage left over by a dead process (a restart of the service)."""
    with _LOCK:
        state = load(world_id)
        running = _ACTIVE.get(world_id)
        if state.get("stage") == "building" and running != "building":
            state.update(stage="failed", error="the build was interrupted by a restart of the service")
            save(state)
        elif state.get("stage") == "advancing" and running != "advancing":
            state.update(stage="paused" if state.get("pause_pending") else "ready", pause_pending=False,
                         error="the advance was interrupted by a restart of the service")
            save(state)
        return state


def set_active(world_id: str, what: Optional[str]) -> None:
    with _LOCK:
        if what is None:
            _ACTIVE.pop(world_id, None)
        else:
            _ACTIVE[world_id] = what


def is_active(world_id: str) -> bool:
    return world_id in _ACTIVE


# ------------------------------------------------------------------ stage machine
def finish_build(world_id: str, ok: bool, error: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        _ACTIVE.pop(world_id, None)
        return update(world_id, stage="ready" if ok else "failed", error=None if ok else (error or "build failed"))


def claim_advance(world_id: str) -> Dict[str, Any]:
    """``ready`` -> ``advancing`` (atomic). 409 when an advance runs, the world is paused or not ready."""
    with _LOCK:
        state = recover(world_id)
        stage = state.get("stage")
        if stage != "ready":
            reason = {"advancing": "an advance is already running", "paused": "the world is paused",
                      "building": "the world is still being built", "failed": "the world failed to build"}
            raise Conflict(f"Cannot advance: {reason.get(stage, 'the world is not ready')}")
        state.update(stage="advancing", error=None)
        _ACTIVE[world_id] = "advancing"
        return save(state)


def finish_advance(world_id: str, round_now: Optional[int] = None, pulse: Optional[Dict[str, Any]] = None,
                   error: Optional[str] = None) -> Dict[str, Any]:
    """``advancing`` -> ``ready`` (or ``paused`` when a pause was asked meanwhile). An error keeps the world usable."""
    with _LOCK:
        _ACTIVE.pop(world_id, None)
        state = load(world_id)
        if round_now is not None:
            state["round"] = int(round_now)
        if pulse is not None:
            state["last_pulse"] = pulse
        state["error"] = error
        state["stage"] = "paused" if state.get("pause_pending") else "ready"
        state["pause_pending"] = False
        return save(state)


def pause(world_id: str) -> Dict[str, Any]:
    with _LOCK:
        state = recover(world_id)
        stage = state.get("stage")
        if stage == "ready":
            state["stage"] = "paused"
        elif stage == "advancing":
            state["pause_pending"] = True  # a running advance finishes; the world rests after it
        elif stage != "paused":
            raise Conflict(f"Cannot pause: the world is {stage}")
        return save(state)


def resume(world_id: str) -> Dict[str, Any]:
    with _LOCK:
        state = recover(world_id)
        stage = state.get("stage")
        if stage == "paused":
            state["stage"] = "ready"
        elif stage == "advancing" and state.get("pause_pending"):
            state["pause_pending"] = False
        elif stage not in ("ready",):
            raise Conflict(f"Cannot resume: the world is {stage}")
        return save(state)


def delete(world_id: str) -> None:
    """Remove the folder (the caller stops the process and removes the graph first)."""
    with _LOCK:
        folder = world_dir(world_id)
        if not os.path.isdir(folder):
            raise NotFound(f"World not found: {world_id}")
        _ACTIVE.pop(world_id, None)
        shutil.rmtree(folder)


# ------------------------------------------------------------------ pulses
def append_pulse(world_id: str, pulse: Dict[str, Any]) -> None:
    with _LOCK:
        path = os.path.join(world_dir(world_id), PULSES_FILE)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(pulse, ensure_ascii=False) + "\n")


def read_pulses(world_id: str) -> List[Dict[str, Any]]:
    path = os.path.join(world_dir(world_id), PULSES_FILE)
    out: List[Dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    out.append(item)
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ validation
def _text(value: Any, limit: int, what: str, strip_control: bool = True) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{what} must be a string")
    text = value.strip()
    if strip_control:
        text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    if not text:
        raise Invalid(f"{what} must not be empty")
    if len(text) > limit:
        raise Invalid(f"{what} is longer than {limit} characters")
    return text


def validate_advance(body: Any) -> Dict[str, Any]:
    """``{rounds: 1..5, seeds: [{name, text}], events: [{kind, text}]}`` -> the cleaned body, or ``Invalid``."""
    if not isinstance(body, dict):
        raise Invalid("The body must be a JSON object")
    rounds = body.get("rounds", 1)
    if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= MAX_ROUNDS:
        raise Invalid(f"rounds must be an integer from 1 to {MAX_ROUNDS}")
    events_raw = body.get("events", [])
    if events_raw is None:
        events_raw = []
    if not isinstance(events_raw, list) or len(events_raw) > MAX_EVENTS:
        raise Invalid(f"events must be a list of at most {MAX_EVENTS}")
    events = []
    for item in events_raw:
        if not isinstance(item, dict):
            raise Invalid("every event must be an object {kind, text}")
        kind = item.get("kind")
        if kind not in EVENT_KINDS:
            raise Invalid("event kind must be one of " + ", ".join(EVENT_KINDS))
        events.append({"kind": kind, "text": _text(item.get("text"), EVENT_CHARS, "event text")})
    seeds_raw = body.get("seeds", [])
    if seeds_raw is None:
        seeds_raw = []
    if not isinstance(seeds_raw, list) or len(seeds_raw) > MAX_SEEDS:
        raise Invalid(f"seeds must be a list of at most {MAX_SEEDS}")
    seeds = []
    for item in seeds_raw:
        if isinstance(item, str):
            item = {"name": "seed", "text": item}
        if not isinstance(item, dict):
            raise Invalid("every seed must be an object {name, text}")
        name = item.get("name", "seed")
        name = _text(name, SEED_NAME_CHARS, "seed name") if isinstance(name, str) and name.strip() else "seed"
        seeds.append({"name": name, "text": _text(item.get("text"), SEED_CHARS, "seed text")})
    return {"rounds": rounds, "events": events, "seeds": seeds}
