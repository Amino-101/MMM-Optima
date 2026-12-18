"""Schemas for the projects module."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.projects.enums import ProjectStatus


class ProjectCreate(BaseModel):
    """Payload for creating a new project."""

    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = None
    config: dict[str, Any] = Field(default_factory=dict)


class ProjectUpdate(BaseModel):
    """Partial-update payload for an existing project."""

    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[ProjectStatus] = None
    config: Optional[dict[str, Any]] = None


class ProjectResponse(BaseModel):
    """Project information returned to API clients."""

    id: str
    name: str
    description: Optional[str] = None
    user_id: str
    status: ProjectStatus
    config: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: Optional[datetime] = None
