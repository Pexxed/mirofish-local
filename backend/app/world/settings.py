# Added by the mirofish-local fork (2026-11-29, package F4b). AGPL-3.0.
"""World settings (13.3): per-world values over environment defaults, clamped.

Keys: population, leaders_max, crowd_batch, act_share, pulse_sample, pulse_batch, platforms, seed.
Anything missing or invalid falls back to the environment (`MIROFISH_POPULATION`, ...) and then to the
default. No dependency on the rest of the back end.
"""

from __future__ import annotations

import os
import zlib
from typing import Any, Dict, Optional

PLATFORMS = ("reddit", "twitter")
DEFAULTS = {"population": 30, "leaders_max": 8, "crowd_batch": 8, "act_share": 0.10,
            "pulse_sample": 12, "pulse_batch": 6}
ENV = {"population": "MIROFISH_POPULATION", "leaders_max": "MIROFISH_LEADERS_MAX",
       "crowd_batch": "MIROFISH_CROWD_BATCH", "act_share": "MIROFISH_ACT_SHARE",
       "pulse_sample": "MIROFISH_PULSE_SAMPLE", "pulse_batch": "MIROFISH_PULSE_BATCH"}
LIMITS = {"population": (1, 1000), "leaders_max": (0, 50), "crowd_batch": (1, 20),
          "act_share": (0.0, 1.0), "pulse_sample": (1, 100), "pulse_batch": (1, 12)}


def _number(value: Any, kind: type) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = kind(float(value)) if kind is int else float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def resolve(settings: Optional[Dict[str, Any]] = None, requirement: str = "") -> Dict[str, Any]:
    """The effective settings of a world (a new dict; extra keys such as `profiles_dir` are kept)."""
    given = dict(settings) if isinstance(settings, dict) else {}
    out: Dict[str, Any] = dict(given)
    for key, default in DEFAULTS.items():
        kind = float if isinstance(default, float) else int
        low, high = LIMITS[key]
        value = _number(given.get(key), kind)
        if value is None:
            value = _number(os.environ.get(ENV[key]), kind)
        if value is None:
            value = default
        out[key] = max(low, min(high, value))
    raw = given.get("platforms")
    if raw is None:
        raw = os.environ.get("MIROFISH_PLATFORMS") or "reddit"
    if isinstance(raw, str):
        raw = raw.split(",")
    platforms = []
    for item in raw if isinstance(raw, (list, tuple)) else []:
        name = str(item).strip().lower()
        if name in PLATFORMS and name not in platforms:
            platforms.append(name)
    out["platforms"] = platforms or ["reddit"]
    seed = _number(given.get("seed"), int)
    out["seed"] = int(seed) if seed is not None else zlib.crc32(str(requirement).encode("utf-8"))
    return out
