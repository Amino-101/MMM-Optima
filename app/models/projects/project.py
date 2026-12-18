"""MongoDB document model for projects."""

from typing import Any, Optional

from pydantic import Field

from app.models.common.base import MongoDocument
from app.models.projects.enums import ProjectStatus


COLLECTION_NAME = "projects"


class ProjectModel(MongoDocument):
    """A workspace owned by a user that groups datasets and MMM models."""

    name: str
    description: Optional[str] = None
    user_id: str
    status: ProjectStatus = ProjectStatus.DRAFT
    config: dict[str, Any] = Field(default_factory=dict)
