"""Third-party integration schemas."""

from app.schemas.integrations.connection import (
    ConnectResponse,
    CredentialFieldSchema,
    IntegrationStatus,
)
from app.schemas.integrations.google_drive import DriveFile, DriveImportRequest
from app.schemas.integrations.resource import (
    RemoteResourceSchema,
    ResourceImportRequest,
    ResourceInspectRequest,
)

__all__ = [
    "ConnectResponse",
    "CredentialFieldSchema",
    "DriveFile",
    "DriveImportRequest",
    "IntegrationStatus",
    "RemoteResourceSchema",
    "ResourceImportRequest",
    "ResourceInspectRequest",
]
