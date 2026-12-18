"""Schemas for the third-party integrations module."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class ConnectResponse(BaseModel):
    """Returned by GET /integrations/{provider}/connect — where to send the browser."""

    authorization_url: str


class CredentialFieldSchema(BaseModel):
    """One field a credential-style provider's connect form should render."""

    name: str
    label: str
    type: str = "text"
    required: bool = True
    #: Example value shown in the empty input.
    placeholder: str = ""
    #: One line under the input explaining where to find the value.
    help: str = ""


class IntegrationStatus(BaseModel):
    """One provider's catalog info + the current user's connection state —
    everything the Settings -> Connections UI needs to render one card,
    for any provider, without provider-specific frontend code."""

    provider: str
    display_name: str
    auth_type: str  # "oauth" | "credentials"
    configured: bool  # whether this server has this provider set up at all
    connected: bool
    display_metadata: Dict[str, Any] = {}
    connected_at: Optional[datetime] = None
    credential_fields: Optional[List[CredentialFieldSchema]] = None
    #: Whether this provider can be listed/imported from. Lets the import UI
    #: offer every browsable connected provider as a source without knowing
    #: any of their names.
    browsable: bool = False
    #: What one resource is called here ("file", "table") — UI copy only.
    resource_noun: str = "file"
    #: Whether the import UI should offer a raw-query mode for this provider.
    supports_sql: bool = False
