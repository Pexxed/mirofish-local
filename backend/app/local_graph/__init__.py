# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""Local graph store replacing Zep Cloud (SQLite + FTS5, LLM-based extraction)."""

from .client import LocalZep, get_local_zep, reset_local_zep, resume_pending

__all__ = ["LocalZep", "get_local_zep", "reset_local_zep", "resume_pending"]
