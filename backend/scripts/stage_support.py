# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Model per stage and usage counting for the simulation scripts (stage ``actions``).

This folder is on ``sys.path`` (the scripts run in place), and so is ``backend/``.
"""

import os
from typing import Any, Dict, Optional

from app.world import usage
from app.world.models import model_for


def actions_model_name(config: Dict[str, Any], boost_model: str = "") -> str:
    """The model of the OASIS agents.

    ``LLM_MODEL_ACTIONS`` wins. Without it a boost model (its own provider) is kept, then
    ``LLM_MODEL_NAME``, then the model the configuration generator wrote into the run configuration.
    """
    explicit = (os.environ.get("LLM_MODEL_ACTIONS") or "").strip()
    if explicit:
        return explicit
    if boost_model:
        return boost_model
    if (os.environ.get("LLM_MODEL_NAME") or "").strip():
        return model_for("actions")
    return str(config.get("llm_model") or model_for("actions"))


def count_actions_usage(model: Any, simulation_dir: Optional[str], model_name: str) -> Any:
    """Count every call of the agents' model in ``usage.json`` of the simulation folder."""
    return usage.instrument_model(model, simulation_dir, "actions", model_name)


async def queue_round_digest(config: Dict[str, Any], platform: str, round_num: int, actions: Any) -> None:
    """Queue the digest of one round (see ``app.world.digests``) without blocking the event loop.

    One quick insert into the shared graph file; the graph worker extracts it later. Never raises.
    """
    import asyncio

    from app.world import digests

    if not digests.digests_enabled():
        return
    await asyncio.to_thread(
        digests.enqueue_digest, str(config.get("graph_id") or ""), platform, round_num, actions,
        config.get("simulation_id"),
    )
