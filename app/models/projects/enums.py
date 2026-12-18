"""Enumerations used by the projects module."""

from enum import Enum


class ProjectStatus(str, Enum):
    """Lifecycle status of a project."""

    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"
