# Added by the mirofish-local fork (2026-11-29, package F4b). AGPL-3.0.
"""The pulse: a stratified sample of personas answers the fixed question of the verdict.

``take_pulse(world_dir, round, settings, actions=None, scope_dir=None) -> dict`` has the shape of the
verdict (11.2: ``method`` ``pulse``, ``asked``, ``answered``, ``answers``, ``actions``, ``created_at``)
plus ``round`` and ``sample``. The design's signature has no input for the advance's action counts, so
they come as the optional keyword ``actions`` (a counts dict such as ``consumer_verdict.count_actions``
returns; missing keys count 0, ``total`` is the sum of the parts if absent). ``simulation_id`` is
``settings["simulation_id"]`` when the caller gives it, else ``None``.

Sample: ``pulse_sample`` personas (at most the population). One leader is always in (the leader
rotates with the round), the rest follow the crowd's segments in proportion (largest remainder, the
person inside a segment drawn with a rule seeded by the world's seed and the round, so a pulse can be
repeated); leftover places go to the other leaders. ``pulse_batch`` personas per ``[task:pulse]`` call
(stage ``pulse``), each described by its own profile and memory note (data, capped). Answers are
parsed like the verdict's (intent 0..10 or null, feeling -2..2 or null, reason up to 300 characters,
up to 3 topics of up to 40 characters). An answer with both numbers null does not count in
``answered``; a persona the model did not answer (or a failed call) is in ``answers`` with nulls.
"""

from __future__ import annotations

import logging
import random
import zlib
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import memory, promptkit, settings as world_settings
from .crowd import _int
from .llm import chat_json_stage
from .population import crowd_counts, load_population

logger = logging.getLogger("mirofish.pulse")

PERSONA_LIMIT = 800
NOTE_LIMIT = 400
NAME_LIMIT = 80
ACTION_KEYS = ("posts", "comments", "likes", "dislikes", "reposts")

SYSTEM = (
    "You play several consumers at once. Each one is described by a profile and a memory note of what they "
    "saw and did in the simulated community. Answer the question for each of them, as that person would, "
    "from their own profile and note only. " + promptkit.DATA_RULE + "Reply with one JSON object only."
)


def stratified_sample(pop: Dict[str, Any], size: int, round_num: int, seed: int) -> List[Dict[str, Any]]:
    """The members to ask: at least one leader, crowd segments in proportion; ordered leaders first.

    Only people answer the purchase question: organisation accounts (a rival company, a retailer)
    are left out. A world without any person falls back to every leader (the old behaviour).
    """
    leaders = list(pop.get("leaders") or [])
    crowd = list(pop.get("crowd") or [])
    people = [p for p in leaders if p.get("kind") != "organisation"]
    if people or crowd:
        leaders = people
    size = max(0, min(size, len(leaders) + len(crowd)))
    if size == 0:
        return []
    rng = random.Random(zlib.crc32(f"{seed}:pulse:{round_num}".encode()))
    chosen: List[Dict[str, Any]] = []
    if leaders:
        chosen.append(leaders[round_num % len(leaders)] if round_num >= 0 else leaders[0])
    room = size - len(chosen)
    by_segment: Dict[Any, List[Dict[str, Any]]] = {}
    for person in crowd:
        by_segment.setdefault(person.get("segment_id"), []).append(person)
    keys = sorted(by_segment, key=lambda k: (k is None, k))
    take = min(room, len(crowd))
    counts = crowd_counts([{"share": len(by_segment[k]) / len(crowd)} for k in keys], take) if crowd else []
    for key, count in zip(keys, counts):
        pool = by_segment[key]
        picked = rng.sample(pool, min(count, len(pool)))
        chosen += sorted(picked, key=lambda p: p["agent_id"])
    # places the crowd could not fill (a segment smaller than its quota, or no crowd): more leaders
    for person in leaders:
        if len(chosen) >= size:
            break
        if person not in chosen:
            chosen.append(person)
    return chosen[:size]


def _profile_text(person: Dict[str, Any]) -> str:
    parts = [f"{person.get('name')}, {person.get('age')}, {person.get('gender')}, {person.get('profession')}.",
             str(person.get("bio") or ""), str(person.get("persona") or "")]
    return " ".join(p for p in parts if p)


def build_messages(group: List[Dict[str, Any]], notes: Dict[str, str]) -> List[Dict[str, str]]:
    from ..services.consumer_verdict import QUESTION

    mark = promptkit.boundary()
    blocks = []
    for person in group:
        agent_id = person["agent_id"]
        blocks.append(f"=== agent {agent_id} ===\n"
                      + promptkit.wrap(f"PROFILE of agent {agent_id}", _profile_text(person), PERSONA_LIMIT, mark) + "\n"
                      + promptkit.wrap(f"MEMORY of agent {agent_id}", notes.get(str(agent_id)) or "(nothing yet)",
                                       NOTE_LIMIT, mark))
    user = promptkit.request(
        "pulse", {"agent_ids": [p["agent_id"] for p in group]}, blocks,
        QUESTION + ' Answer for every agent: {"answers": [{"agent_id": int, "intent": int, "feeling": int, '
        '"reason": str, "topics": [str]}]}, one entry per agent_id in INPUT_JSON.')
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def _counts(actions: Optional[Dict[str, Any]]) -> Dict[str, int]:
    actions = actions if isinstance(actions, dict) else {}
    out = {key: max(0, _int(actions.get(key)) or 0) for key in ACTION_KEYS}
    given = _int(actions.get("total"))
    out["total"] = max(0, given) if given is not None else sum(out.values())
    return out


def take_pulse(world_dir: str, round: int, settings: Optional[Dict[str, Any]] = None,  # noqa: A002
               actions: Optional[Dict[str, Any]] = None, scope_dir: Optional[str] = None) -> Dict[str, Any]:
    from ..services.consumer_verdict import build_answer

    cfg = world_settings.resolve(settings)
    pop = load_population(world_dir) or {}
    scope_dir = scope_dir or world_dir
    notes = memory.load_notes(world_dir)
    seed = _int(pop.get("seed")) or 0
    sample = stratified_sample(pop, cfg["pulse_sample"], _int(round) or 0, seed)
    answers: List[Dict[str, Any]] = []
    for start in range(0, len(sample), cfg["pulse_batch"]):
        group = sample[start:start + cfg["pulse_batch"]]
        try:
            raw = chat_json_stage("pulse", build_messages(group, notes), scope_dir=scope_dir,
                                  temperature=0.4, max_tokens=2000)
        except Exception:  # noqa: BLE001 - the pulse reports what it got
            logger.warning("pulse call failed for agents %s", [p["agent_id"] for p in group], exc_info=True)
            raw = None
        given = {}
        for item in (raw.get("answers") if isinstance(raw, dict) else None) or []:
            agent_id = _int(item.get("agent_id")) if isinstance(item, dict) else None
            if agent_id is not None and agent_id not in given:
                given[agent_id] = item
        for person in group:
            answers.append(build_answer(person["agent_id"], person.get("name") or "", given.get(person["agent_id"])))
    answered = sum(1 for a in answers if a["intent"] is not None or a["feeling"] is not None)
    return {
        "simulation_id": cfg.get("simulation_id"),
        "method": "pulse",
        "round": _int(round) or 0,
        "sample": len(sample),
        "asked": len(sample),
        "answered": answered,
        "answers": answers,
        "actions": _counts(actions),
        "created_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
    }
