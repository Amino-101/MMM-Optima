"""Business logic for actually reading from a connected Google Drive —
separate from the generic connect/disconnect plumbing in
integrations_controller.py, since "list files" / "fetch a file" are
Drive-specific capabilities, not generic across every provider.
"""

from __future__ import annotations

import logging
from typing import Awaitable, List, Optional, TypeVar

import httpx
from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.models.integrations import INTEGRATIONS_COLLECTION
from app.schemas.data_management import DatasetResponse
from app.schemas.integrations import DriveFile, DriveImportRequest
from app.services.integrations import get_connector
from app.services.integrations.providers.google_drive import GoogleDriveConnector
from app.services.integrations.token_encryption import decrypt_token

log = logging.getLogger(__name__)

PROVIDER = "google_drive"

_NOT_CONNECTED = "Google Drive is not connected. Connect it in Settings first."
_RECONNECT = (
    "Your Google Drive connection is no longer valid. Reconnect it in Settings."
)
# drive.readonly is a *restricted* scope: Google drops it unless it's
# registered on the OAuth consent screen, and shows it as a checkbox the user
# can decline. Either way consent still succeeds, so the connection looks
# healthy right up until the first Drive call 403s. Say exactly what to do —
# reconnecting without granting the box again just reproduces it.
_MISSING_SCOPE = (
    "Google Drive access wasn't granted for this connection. Disconnect Google "
    "Drive in Settings, connect again, and tick the \"See and download all your "
    "Google Drive files\" permission on Google's consent screen."
)

T = TypeVar("T")


async def _call_drive(awaitable: Awaitable[T]) -> T:
    """Run a Drive API call, turning Google's HTTP errors into actionable 4xx
    responses. Without this the raw httpx error escapes as a bare 500 and the
    UI can't tell "no files" apart from "not allowed to look"."""
    try:
        return await awaitable
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        body = exc.response.text or ""
        if code == 403 and "insufficientPermissions" in body:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_MISSING_SCOPE) from exc
        if code in (400, 401):
            # Revoked/expired grant — the token itself is no longer usable.
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_RECONNECT) from exc
        if code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That file no longer exists in Google Drive, or you no longer have access to it.",
            ) from exc
        log.warning("Google Drive API error %s: %s", code, body[:500])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google Drive returned an unexpected error. Please try again.",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Couldn't reach Google Drive. Check your connection and try again.",
        ) from exc


def _drive() -> GoogleDriveConnector:
    """Resolve the Drive connector from the shared provider registry rather
    than constructing our own — one instance, one place it is configured."""
    return get_connector(PROVIDER)  # type: ignore[return-value]


async def _get_refresh_token(user_id: str, db: AsyncIOMotorDatabase) -> str:
    doc = await db[INTEGRATIONS_COLLECTION].find_one({"user_id": user_id, "provider": PROVIDER})
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_NOT_CONNECTED,
        )
    # The secret is absent when consent completed without returning a refresh
    # token. Treat it as "needs reconnecting" rather than letting a KeyError
    # surface as an opaque 500.
    encrypted = doc.get("encrypted_secret")
    if not encrypted:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_RECONNECT)
    try:
        return decrypt_token(encrypted)
    except Exception as exc:
        # Unreadable secret — most often SECRET_KEY was rotated since it was
        # stored, which no amount of retrying will fix.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_RECONNECT) from exc


async def list_files(user_id: str, db: AsyncIOMotorDatabase, search: Optional[str] = None) -> List[DriveFile]:
    refresh_token = await _get_refresh_token(user_id, db)
    raw_files = await _call_drive(_drive().list_files(refresh_token, search))
    return [DriveFile(**f) for f in raw_files]


async def import_dataset_from_drive(
    project_id: str,
    payload: DriveImportRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    # Imported here (not at module scope) to avoid a circular import --
    # data_management doesn't need to know integrations exist, only the
    # reverse.
    from app.controllers.data_management import import_data

    refresh_token = await _get_refresh_token(user_id, db)
    content, _drive_filename = await _call_drive(
        _drive().fetch_file_bytes(refresh_token, payload.file_id)
    )

    return await import_data(
        project_id=project_id,
        name=payload.name,
        file_type=payload.file_type,
        frequency=payload.frequency,
        kpi_name=payload.kpi_name,
        currency=payload.currency,
        description=payload.description,
        column_mapping=payload.column_mapping,
        file_content=content,
        user_id=user_id,
        db=db,
    )
