# Added by the mirofish-local fork (2026-11-29, package F4b). AGPL-3.0.
"""Build the population of a world: segments, opinion leaders, crowd, profile files.

``graph_entities`` is a list of ``app.services.zep_entity_reader.EntityNode`` (what
``ZepEntityReader.filter_defined_entities(...).entities`` returns) or of plain dicts with the same
keys (``uuid``, ``name``, ``labels``, ``summary``, ``attributes``; ``entity_type`` may stand in for
``labels``). Individuals come first, then organisations; they are the opinion leaders, capped by
``leaders_max`` (and by the population). Stages: ``segments``, ``leaders`` and ``crowd`` all use the
``personas`` model. One ``[task:segments]`` call, one ``[task:leader]`` call per leader, one
``[task:crowd]`` call per batch of ``crowd_batch`` crowd personas (calls run one after the other).

Agent ids: leaders 0..L-1, crowd L..L+C-1, the "Newswire" news account last (id in ``newswire_id``).
Files in ``<world_dir>/<profiles_dir>`` (``settings["profiles_dir"]``, default ``simulation``): the
OASIS profile files in the upstream format (``reddit_profiles.json`` and/or ``twitter_profiles.csv``
for the platforms of the settings; written with upstream's own writers), and ``population.json`` in
``world_dir`` (personas included, the pulse reads them from there).
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import tempfile
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import promptkit, settings as world_settings
from .llm import chat_json_stage

logger = logging.getLogger("mirofish.population")

POPULATION_FILE = "population.json"
PROFILES_DIR = "simulation"
SEGMENTS_MIN, SEGMENTS_MAX = 5, 9
NEWSWIRE_NAME = "Newswire"
REQUIREMENT_LIMIT = 2000
SUMMARY_LIMIT = 1200
MBTI = ["INTJ", "INTP", "ENTJ", "ENTP", "INFJ", "INFP", "ENFJ", "ENFP",
        "ISTJ", "ISFJ", "ESTJ", "ESFJ", "ISTP", "ISFP", "ESTP", "ESFP"]
FIRST_NAMES = ["Alex", "Maria", "Chen", "Aisha", "Tom", "Sofia", "Kenji", "Lena", "Omar", "Priya", "Jack", "Nora",
               "Diego", "Hana", "Ivan", "Zoe", "Samir", "Ella", "Luca", "Mei", "Noah", "Ines", "Raj", "Tess"]
LAST_NAMES = ["Smith", "Garcia", "Wang", "Khan", "Novak", "Rossi", "Tanaka", "Berg", "Haddad", "Patel", "Brown",
              "Larsen", "Silva", "Kim", "Petrov", "Moore", "Ali", "Fox", "Conti", "Zhou", "Reed", "Costa", "Rao", "Hall"]
AGE_BANDS = [(18, 25), (26, 35), (36, 45), (46, 60), (61, 78)]
GENDER_MIXES = [("female", "male"), ("male", "female"), ("female", "male", "other")]
EMPHASES = ["price", "quality", "convenience", "brand", "ethics", "novelty", "habit", "reviews"]
FALLBACK_SEGMENTS = [
    ("Early adopters", ["curious", "tech-savvy"], 0.3, ["new features", "novelty"]),
    ("Budget conscious", ["frugal", "careful"], 0.9, ["price", "value"]),
    ("Mainstream", ["practical", "busy"], 0.5, ["reliability", "convenience"]),
    ("Skeptics", ["doubtful", "critical"], 0.6, ["claims", "reviews"]),
    ("Loyal fans", ["loyal", "enthusiastic"], 0.3, ["brand", "community"]),
]

SYSTEM = (
    "You design the consumers of a simulated market and write their personas in English. Reply with one "
    "JSON object only, in the shape the request asks for. " + promptkit.DATA_RULE
)


# ------------------------------------------------------------------ result
@dataclass
class Population:
    world_dir: str
    segments: List[Dict[str, Any]] = field(default_factory=list)
    leaders: List[Dict[str, Any]] = field(default_factory=list)
    crowd: List[Dict[str, Any]] = field(default_factory=list)
    newswire_id: int = 0
    seed: int = 0
    platforms: List[str] = field(default_factory=lambda: ["reddit"])
    profiles_dir: str = ""
    files: List[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.leaders) + len(self.crowd)

    def members(self) -> List[Dict[str, Any]]:
        return self.leaders + self.crowd

    def to_dict(self) -> Dict[str, Any]:
        return {"version": 1, "seed": self.seed, "platforms": self.platforms, "total": self.total,
                "newswire_id": self.newswire_id, "profiles_dir": self.profiles_dir, "files": self.files,
                "segments": self.segments, "leaders": self.leaders, "crowd": self.crowd}


def load_population(world_dir: str) -> Optional[Dict[str, Any]]:
    """``population.json`` of a world as a dict (None when absent or unreadable)."""
    try:
        with open(os.path.join(world_dir, POPULATION_FILE), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ helpers
def _field(entity: Any, name: str, default: Any = None) -> Any:
    value = entity.get(name) if isinstance(entity, dict) else getattr(entity, name, None)
    return default if value is None else value


def _entity_type(entity: Any) -> str:
    explicit = _field(entity, "entity_type")
    if isinstance(explicit, str) and explicit:
        return explicit
    for label in _field(entity, "labels", []) or []:
        if label not in ("Entity", "Node"):
            return str(label)
    return "Entity"


def _is_organisation(entity_type: str) -> bool:
    from ..services.simulation_manager import is_organisation_type

    return is_organisation_type(entity_type)


def _int_in(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return default


def _share(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, number)) if number == number else 0.0


def _strings(value: Any, limit: int, count: int) -> List[str]:
    out: List[str] = []
    for item in value if isinstance(value, list) else []:
        text = promptkit.clean_text(item, limit)
        if text and text not in out:
            out.append(text)
        if len(out) == count:
            break
    return out


def _slug(name: str, agent_id: int) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24] or "user"
    return f"{base}_{agent_id}"


def _atomic_write(path: str, text: str) -> None:
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


# ------------------------------------------------------------------ segments
def normalise_segments(raw: Any) -> List[Dict[str, Any]]:
    """5..9 segments with ids 0.., shares summing to 1; gaps are filled from the fallback list."""
    items = raw.get("segments") if isinstance(raw, dict) else None
    segments: List[Dict[str, Any]] = []
    names = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        name = promptkit.clean_text(item.get("name"), 60)
        if not name or name.lower() in names:
            continue
        names.add(name.lower())
        segments.append({"name": name, "share": _share(item.get("share")),
                         "traits": _strings(item.get("traits"), 40, 6),
                         "price_sensitivity": _share(item.get("price_sensitivity")),
                         "cares_about": _strings(item.get("cares_about"), 40, 6)})
        if len(segments) == SEGMENTS_MAX:
            break
    for name, traits, price, cares in FALLBACK_SEGMENTS:
        if len(segments) >= SEGMENTS_MIN:
            break
        if name.lower() not in names:
            names.add(name.lower())
            segments.append({"name": name, "share": 0.0, "traits": traits, "price_sensitivity": price,
                             "cares_about": cares})
    total = sum(s["share"] for s in segments)
    for index, segment in enumerate(segments):
        segment["id"] = index
        segment["share"] = round(segment["share"] / total, 4) if total > 0 else round(1 / len(segments), 4)
    return segments


def _graph_digest(entities: List[Any], mark: str) -> str:
    lines = [f"{_field(e, 'name', '')} ({_entity_type(e)}): {_field(e, 'summary', '')}" for e in entities[:40]]
    return promptkit.wrap("GRAPH", "\n".join(lines).replace("\n", " | "), 3000, mark)


def make_segments(requirement: str, entities: List[Any], world_dir: str) -> List[Dict[str, Any]]:
    mark = promptkit.boundary()
    user = promptkit.request(
        "segments", {"min": SEGMENTS_MIN, "max": SEGMENTS_MAX},
        [promptkit.wrap("REQUIREMENT", requirement, REQUIREMENT_LIMIT, mark), _graph_digest(entities, mark)],
        f"Split the audience of this market into {SEGMENTS_MIN} to {SEGMENTS_MAX} consumer segments. Reply with "
        '{"segments": [{"name": str, "share": number 0..1 (shares sum to 1), "traits": [str], '
        '"price_sensitivity": number 0..1, "cares_about": [str]}]}.')
    try:
        raw = chat_json_stage("personas", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                              scope_dir=world_dir, temperature=0.4, max_tokens=2000)
    except Exception:  # noqa: BLE001 - a world can still be built from the fallback segments
        logger.warning("segments call failed; using the fallback segments", exc_info=True)
        raw = None
    return normalise_segments(raw)


# ------------------------------------------------------------------ leaders
def pick_leaders(entities: List[Any], leaders_max: int, population: int) -> List[Any]:
    """Individuals first, then organisations (graph order inside each), capped."""
    named = [e for e in entities if promptkit.clean_text(_field(e, "name", ""), 80)]
    people = [e for e in named if not _is_organisation(_entity_type(e))]
    orgs = [e for e in named if _is_organisation(_entity_type(e))]
    return (people + orgs)[: max(0, min(leaders_max, population))]


def _profile_fields(raw: Any, name: str, kind: str, rng: random.Random) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    org = kind == "organisation"
    gender = promptkit.clean_text(raw.get("gender"), 12).lower()
    if gender not in ("male", "female", "other"):
        gender = "other" if org else rng.choice(["female", "male"])
    return {
        "bio": promptkit.clean_text(raw.get("bio"), 300) or name,
        "persona": promptkit.clean_text(raw.get("persona"), 2000) or f"{name} takes part in discussions about the product.",
        "age": _int_in(raw.get("age"), 18, 99, 30 if org else rng.randint(25, 60)),
        "gender": gender,
        "mbti": (promptkit.clean_text(raw.get("mbti"), 4).upper() if promptkit.clean_text(raw.get("mbti"), 4).upper() in MBTI
                 else rng.choice(MBTI)),
        "country": promptkit.clean_text(raw.get("country"), 40) or "Unknown",
        "profession": promptkit.clean_text(raw.get("profession"), 80) or ("Organisation" if org else "Consumer"),
        "interested_topics": _strings(raw.get("interested_topics"), 40, 6),
    }


def make_leader(entity: Any, agent_id: int, requirement: str, world_dir: str, seed: int) -> Dict[str, Any]:
    name = promptkit.clean_text(_field(entity, "name", ""), 80)
    etype = _entity_type(entity)
    kind = "organisation" if _is_organisation(etype) else "individual"
    mark = promptkit.boundary()
    attributes = _field(entity, "attributes", {}) or {}
    facts = [str(e.get("fact", "")) for e in (_field(entity, "related_edges", []) or []) if isinstance(e, dict)][:8]
    blocks = [promptkit.wrap("ENTITY", f"{name} ({etype}): {_field(entity, 'summary', '')} "
                             f"{json.dumps(attributes, ensure_ascii=False, default=str)} {' '.join(facts)}", SUMMARY_LIMIT, mark),
              promptkit.wrap("REQUIREMENT", requirement, REQUIREMENT_LIMIT, mark)]
    user = promptkit.request(
        "leader", {"entity_name": name, "entity_type": etype}, blocks,
        "Write the social media persona of this " + ("organisation's account" if kind == "organisation" else "person")
        + ' as {"bio": str (one line), "persona": str (a rich paragraph: background, voice, stance on the '
        'product), "age": int, "gender": "male"|"female"|"other", "mbti": str, "country": str, '
        '"profession": str, "interested_topics": [str]}.')
    try:
        raw = chat_json_stage("personas", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                              scope_dir=world_dir, temperature=0.7, max_tokens=1500)
    except Exception:  # noqa: BLE001
        logger.warning("leader call failed for %s; using the graph summary", name, exc_info=True)
        raw = {"bio": promptkit.clean_text(_field(entity, "summary", ""), 150),
               "persona": promptkit.clean_text(_field(entity, "summary", ""), 1000)}
    rng = random.Random(zlib.crc32(f"{seed}:leader:{agent_id}".encode()))
    out = {"agent_id": agent_id, "name": name, "username": _slug(name, agent_id), "role": "leader", "kind": kind,
           "entity_type": etype, "source_entity_uuid": _field(entity, "uuid"), "segment_id": None, "segment": None}
    out.update(_profile_fields(raw, name, kind, rng))
    return out


# ------------------------------------------------------------------ crowd
def crowd_counts(segments: List[Dict[str, Any]], total: int) -> List[int]:
    """Crowd size per segment, in proportion to the shares (largest remainder, ties to the earlier segment)."""
    if total <= 0 or not segments:
        return [0] * len(segments)
    exact = [s["share"] * total for s in segments]
    counts = [int(x) for x in exact]
    order = sorted(range(len(segments)), key=lambda i: (-(exact[i] - counts[i]), i))
    for i in order[: total - sum(counts)]:
        counts[i] += 1
    return counts


def batch_variation(seed: int, segment_id: int, batch_no: int) -> Dict[str, Any]:
    """The seeded rule that keeps batches apart: age band, gender mix, name pools, what to stress."""
    rng = random.Random(zlib.crc32(f"{seed}:{segment_id}:{batch_no}".encode()))
    low, high = rng.choice(AGE_BANDS)
    return {"age_range": [low, high], "gender_order": list(rng.choice(GENDER_MIXES)),
            "first_names": rng.sample(FIRST_NAMES, 6), "last_names": rng.sample(LAST_NAMES, 6),
            "emphasis": rng.sample(EMPHASES, 2)}


def _crowd_person(raw: Any, fallback_name: str, variation: Dict[str, Any], segment: Dict[str, Any],
                  rng: random.Random) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    name = promptkit.clean_text(raw.get("name"), 80) or fallback_name
    low, high = variation["age_range"]
    gender = promptkit.clean_text(raw.get("gender"), 12).lower()
    if gender not in ("male", "female", "other"):
        gender = rng.choice(variation["gender_order"])
    occupation = promptkit.clean_text(raw.get("occupation"), 80) or "Consumer"
    trait = ", ".join(segment.get("traits") or [])[:80]
    return {"name": name,
            "bio": promptkit.clean_text(raw.get("bio"), 300) or f"{occupation}.",
            "persona": promptkit.clean_text(raw.get("persona"), 600)
            or f"{name} is a {occupation.lower()} in the segment {segment['name']}" + (f", {trait}." if trait else "."),
            "age": _int_in(raw.get("age"), 16, 99, rng.randint(low, high)), "gender": gender,
            "mbti": rng.choice(MBTI), "country": "Unknown", "profession": occupation,
            "interested_topics": list(segment.get("cares_about") or [])[:3]}


def make_crowd_batch(segment: Dict[str, Any], count: int, seed: int, batch_no: int, requirement: str,
                     world_dir: str) -> List[Dict[str, Any]]:
    variation = batch_variation(seed, segment["id"], batch_no)
    batch_seed = zlib.crc32(f"{seed}:{segment['id']}:{batch_no}".encode())
    mark = promptkit.boundary()
    hints = (f"Ages {variation['age_range'][0]} to {variation['age_range'][1]}; genders in this order of "
             f"frequency {', '.join(variation['gender_order'])}; draw first names from {', '.join(variation['first_names'])} "
             f"and last names from {', '.join(variation['last_names'])} (or similar); stress "
             f"{' and '.join(variation['emphasis'])}.")
    blocks = [promptkit.wrap("SEGMENT", f"{segment['name']}. Traits: {', '.join(segment.get('traits') or [])}. "
                             f"Price sensitivity {segment.get('price_sensitivity')}. Cares about: "
                             f"{', '.join(segment.get('cares_about') or [])}.", 800, mark),
              promptkit.wrap("REQUIREMENT", requirement, REQUIREMENT_LIMIT, mark),
              promptkit.wrap("VARIATION", hints, 600, mark)]
    user = promptkit.request(
        "crowd", {"segment": segment["name"], "count": count, "seed": batch_seed}, blocks,
        f"Write exactly {count} different short consumer personas of this segment as "
        '{"crowd": [{"name": str, "age": int, "gender": "male"|"female"|"other", "occupation": str, '
        '"bio": str (one line), "persona": str (two or three sentences)}]}.')
    try:
        raw = chat_json_stage("personas", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                              scope_dir=world_dir, temperature=0.9, max_tokens=3000)
    except Exception:  # noqa: BLE001
        logger.warning("crowd call failed for segment %s batch %s; using rule-based personas", segment["name"], batch_no,
                       exc_info=True)
        raw = None
    items = raw.get("crowd") if isinstance(raw, dict) else None
    items = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    rng = random.Random(batch_seed)
    out = []
    for index in range(count):
        fallback = f"{variation['first_names'][index % 6]} {variation['last_names'][(index + batch_no) % 6]}"
        out.append(_crowd_person(items[index] if index < len(items) else None, fallback, variation, segment, rng))
    return out


def unique_names(people: List[Dict[str, Any]], taken: List[str], seed: int) -> int:
    """Rename crowd members whose name is already used in the world (no model call).

    Replacements come from a seeded walk over the first x last name lists; the agent id is the tie
    breaker of last resort. Changes ``name`` and ``username`` in place; returns how many were renamed.
    """
    used = {str(n).strip().lower() for n in taken if n}
    rng = random.Random(zlib.crc32(f"{seed}:names".encode()))
    pool = [f"{f} {l}" for f in FIRST_NAMES for l in LAST_NAMES]
    rng.shuffle(pool)
    renamed = 0
    for person in people:
        key = str(person.get("name") or "").strip().lower()
        if key and key not in used:
            used.add(key)
            continue
        while pool and pool[-1].lower() in used:
            pool.pop()
        new = pool.pop() if pool else f"{FIRST_NAMES[person['agent_id'] % len(FIRST_NAMES)]} {person['agent_id']}"
        person["name"] = new
        person["username"] = _slug(new, person["agent_id"])
        used.add(new.lower())
        renamed += 1
    return renamed


# ------------------------------------------------------------------ files
def _profile_objects(population: Population) -> list:
    from ..services.oasis_profile_generator import OasisAgentProfile

    members = population.members()
    objects = [OasisAgentProfile(
        user_id=m["agent_id"], user_name=m["username"], name=m["name"], bio=m["bio"], persona=m["persona"],
        age=m.get("age"), gender=m.get("gender"), mbti=m.get("mbti"), country=m.get("country"),
        profession=m.get("profession"), interested_topics=m.get("interested_topics") or [],
        source_entity_uuid=m.get("source_entity_uuid"), source_entity_type=m.get("entity_type"))
        for m in members]
    objects.append(OasisAgentProfile(
        user_id=population.newswire_id, user_name="newswire", name=NEWSWIRE_NAME,
        bio="News account that posts the events of the world.",
        persona="The Newswire reports news, price changes, rival moves and crises as short factual posts. "
                "It has no opinions of its own.",
        age=40, gender="other", mbti="ISTJ", country="Unknown", profession="News account",
        karma=5000, follower_count=5000))
    return objects


def write_profiles(world_dir: str, population: Population) -> List[str]:
    """Write the OASIS profile files with upstream's own writers; returns the paths."""
    from ..services.oasis_profile_generator import OasisProfileGenerator

    folder = os.path.join(world_dir, population.profiles_dir)
    os.makedirs(folder, exist_ok=True)
    writer = object.__new__(OasisProfileGenerator)  # the save methods use no state
    profiles = _profile_objects(population)
    paths = []
    if "reddit" in population.platforms:
        path = os.path.join(folder, "reddit_profiles.json")
        writer._save_reddit_json(profiles, path)
        paths.append(path)
    if "twitter" in population.platforms:
        path = os.path.join(folder, "twitter_profiles.csv")
        writer._save_twitter_csv(profiles, path)
        paths.append(path)
    return paths


# ------------------------------------------------------------------ entry point
def build_population(world_dir: str, graph_entities: List[Any], requirement: str,
                     settings: Optional[Dict[str, Any]] = None) -> Population:
    """Build, write ``population.json`` and the profile files, return the :class:`Population`."""
    cfg = world_settings.resolve(settings, requirement)
    requirement = str(requirement or "")
    entities = list(graph_entities or [])
    os.makedirs(world_dir, exist_ok=True)

    segments = make_segments(requirement, entities, world_dir)
    chosen = pick_leaders(entities, cfg["leaders_max"], cfg["population"])
    leaders = [make_leader(e, index, requirement, world_dir, cfg["seed"]) for index, e in enumerate(chosen)]

    crowd: List[Dict[str, Any]] = []
    next_id = len(leaders)
    per_segment = crowd_counts(segments, cfg["population"] - len(leaders))
    for segment, wanted in zip(segments, per_segment):
        batch_no = 0
        while wanted > 0:
            take = min(cfg["crowd_batch"], wanted)
            for person in make_crowd_batch(segment, take, cfg["seed"], batch_no, requirement, world_dir):
                person.update({"agent_id": next_id, "username": _slug(person["name"], next_id), "role": "crowd",
                               "kind": "individual", "entity_type": None, "source_entity_uuid": None,
                               "segment_id": segment["id"], "segment": segment["name"]})
                crowd.append(person)
                next_id += 1
            wanted -= take
            batch_no += 1
    unique_names(crowd, [p.get("name") for p in leaders], cfg["seed"])

    population = Population(world_dir=world_dir, segments=segments, leaders=leaders, crowd=crowd,
                            newswire_id=next_id, seed=cfg["seed"], platforms=cfg["platforms"],
                            profiles_dir=str(cfg.get("profiles_dir") or PROFILES_DIR))
    population.files = [os.path.relpath(p, world_dir) for p in write_profiles(world_dir, population)]
    _atomic_write(os.path.join(world_dir, POPULATION_FILE),
                  json.dumps(population.to_dict(), ensure_ascii=False, indent=2))
    return population
