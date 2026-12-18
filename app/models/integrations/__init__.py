"""Third-party integration MongoDB document models."""

from app.models.integrations.connection import INTEGRATIONS_COLLECTION, ConnectionModel

__all__ = ["INTEGRATIONS_COLLECTION", "ConnectionModel"]
