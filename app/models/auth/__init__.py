"""Auth-related MongoDB document models."""

from app.models.auth.user import COLLECTION_NAME, UserModel

__all__ = ["COLLECTION_NAME", "UserModel"]
