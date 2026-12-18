"""Reusable Pydantic bases for MongoDB documents.

These bases capture the conventions every document in the database follows:
- a string ``id`` that is aliased to Mongo's ``_id`` field,
- timestamp fields populated automatically,
- a ``model_config`` that plays nicely with Pydantic v2 (populate-by-name,
  enums serialized as values, the ``model_`` namespace unlocked).
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class MongoDocument(BaseModel):
    """Base class for any document persisted in MongoDB."""

    id: Optional[str] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: Optional[datetime] = None

    model_config = {
        "populate_by_name": True,
        "use_enum_values": True,
        "protected_namespaces": (),
        "arbitrary_types_allowed": True,
    }
