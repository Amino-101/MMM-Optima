"""MongoDB document model for third-party data-source connections.

Provider-agnostic by design: ``encrypted_secret`` is opaque (a connector
decides what's inside it — an OAuth refresh token, an API key pair, a
password), and ``display_metadata`` is a free-form dict each connector
populates with whatever's safe to show in the UI (account email, warehouse
name, region, ...). Never store secret material outside encrypted_secret.
"""

from typing import Any, Dict

from pydantic import Field

from app.models.common.base import MongoDocument

INTEGRATIONS_COLLECTION = "integration_connections"


class ConnectionModel(MongoDocument):
    """A user's connection to one third-party provider."""

    user_id: str
    provider: str
    encrypted_secret: str
    display_metadata: Dict[str, Any] = Field(default_factory=dict)
    # created_at (first connected) / updated_at (last re-connected) are
    # inherited from MongoDocument.
