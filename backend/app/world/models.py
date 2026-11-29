# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Which model answers which stage.

Stages: ``extraction`` (ontology, graph extraction, round digests), ``personas`` (personas and
simulation configuration), ``actions`` (the simulation's agents), ``pulse`` (verdict and pulse) and
``report`` (report agent, report chat and its tools). ``LLM_MODEL_<STAGE>`` sets the model of one
stage; each falls back to ``LLM_MODEL_NAME``. The environment is read at every call, so a value set
after start-up is honoured and the simulation subprocess (which inherits the environment) agrees.

This module has no dependency on the rest of the back end, so the simulation scripts can import it.
"""

from __future__ import annotations

import os
from typing import Dict

STAGES = ("extraction", "personas", "actions", "pulse", "report")
DEFAULT_MODEL = "gpt-4o-mini"  # the default of Config.LLM_MODEL_NAME


def env_name(stage: str) -> str:
    return f"LLM_MODEL_{stage.upper()}"


def model_for(stage: str) -> str:
    """The model of ``stage``; ValueError for an unknown stage."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage!r}")
    return (
        (os.environ.get(env_name(stage)) or "").strip()
        or (os.environ.get("LLM_MODEL_NAME") or "").strip()
        or DEFAULT_MODEL
    )


def stage_env() -> Dict[str, str]:
    """The stage variables that are set (for a child process's environment)."""
    out = {}
    for name in [env_name(s) for s in STAGES] + ["LLM_MODEL_NAME"]:
        value = (os.environ.get(name) or "").strip()
        if value:
            out[name] = value
    return out
