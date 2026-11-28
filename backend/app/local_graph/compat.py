# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""Local stand-ins for the names the back end used to import from ``zep_cloud``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from pydantic import BaseModel

# Ontology base classes. ``graph_builder.set_ontology`` creates subclasses
# dynamically with pydantic ``Field(description=..., default=None)`` attributes,
# so these are plain pydantic models; only names/descriptions are used.
EntityText = str


class EntityModel(BaseModel):
    """Base class for custom entity types."""


class EdgeModel(BaseModel):
    """Base class for custom edge types."""


class ApiError(Exception):
    """Error shaped like ``zep_cloud.core.api_error.ApiError``."""

    def __init__(self, *, status_code: Optional[int] = None,
                 headers: Optional[Dict[str, str]] = None, body: Any = None):
        self.status_code = status_code
        self.headers = headers
        self.body = body
        super().__init__(f"status_code: {status_code}, body: {body}")


class NotFoundError(ApiError):
    """Raised when a graph, node, episode or batch does not exist."""

    def __init__(self, body: Any = None, headers: Optional[Dict[str, str]] = None):
        super().__init__(status_code=404, headers=headers, body=body)


@dataclass
class BatchAddItem:
    type: str = "graph_episode"
    graph_id: str = ""
    data: str = ""
    data_type: str = "text"
    source_description: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    created_at: Optional[str] = None


@dataclass
class EntityEdgeSourceTarget:
    source: Optional[str] = None
    target: Optional[str] = None
