# Added by the mirofish-local fork (2026-11-28, package F2). AGPL-3.0.
"""Which agents act in a simulated hour (shared by the three run_*_simulation.py scripts).

Same selection as upstream, plus ``time_config["min_active_agents"]``: when it is set, at least that many
agents (never more than there are) act every round. Candidates are the agents that are active in the hour
and pass their activity roll; if there are fewer than needed, the others of the hour are added, then the rest.
"""

import random
from typing import Any, Dict, List


def select_active_agent_ids(
    time_config: Dict[str, Any],
    agent_configs: List[Dict[str, Any]],
    current_hour: int,
    rng=random,
) -> List[int]:
    base_min = time_config.get("agents_per_hour_min", 5)
    base_max = time_config.get("agents_per_hour_max", 20)
    peak_hours = time_config.get("peak_hours", [9, 10, 11, 14, 15, 20, 21, 22])
    off_peak_hours = time_config.get("off_peak_hours", [0, 1, 2, 3, 4, 5])

    if current_hour in peak_hours:
        multiplier = time_config.get("peak_activity_multiplier", 1.5)
    elif current_hour in off_peak_hours:
        multiplier = time_config.get("off_peak_activity_multiplier", 0.3)
    else:
        multiplier = 1.0

    target_count = int(rng.uniform(base_min, base_max) * multiplier)
    minimum = int(time_config.get("min_active_agents", 0) or 0)
    if minimum > 0:
        target_count = max(target_count, min(minimum, len(agent_configs)))

    candidates: List[int] = []
    in_hour_rest: List[int] = []
    others: List[int] = []
    for cfg in agent_configs:
        agent_id = cfg.get("agent_id", 0)
        active_hours = cfg.get("active_hours", list(range(8, 23)))
        activity_level = cfg.get("activity_level", 0.5)
        if current_hour not in active_hours:
            others.append(agent_id)
        elif rng.random() < activity_level:
            candidates.append(agent_id)
        else:
            in_hour_rest.append(agent_id)

    selected = rng.sample(candidates, min(target_count, len(candidates))) if candidates else []
    if minimum > 0 and len(selected) < target_count:
        for pool in (in_hour_rest, others):
            missing = target_count - len(selected)
            if missing <= 0:
                break
            selected += rng.sample(pool, min(missing, len(pool)))
    return selected
