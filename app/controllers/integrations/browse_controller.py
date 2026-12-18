"""Provider-agnostic browsing and importing.

Any connector that implements BrowsableConnector gets listing and
import-into-a-dataset for free — no controller, route or frontend change.
This is where the Drive-specific google_drive_controller generalised to once
BigQuery arrived; the Drive-shaped endpoints now delegate here.

Layering note: this module owns the HTTP-facing error translation (Google's
403s, revoked grants, network failures) because that mapping is an API
concern, not something each connector should re-implement.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Dict, List, Optional, Tuple, TypeVar

import httpx
from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.models.integrations import INTEGRATIONS_COLLECTION
from app.schemas.data_management import DatasetResponse
from app.schemas.data_management import SourcePreview
from app.schemas.integrations import (
    RemoteResourceSchema,
    ResourceImportRequest,
    ResourceInspectRequest,
)
from app.services.integrations import UnknownProviderError, get_connector
from app.services.integrations.base import BrowsableConnector
from app.services.integrations.token_encryption import decrypt_token

log = logging.getLogger(__name__)

#: Rows a preview fetch asks for. Enough to type a column and show samples.
INSPECT_ROWS = 500

T = TypeVar("T")


def _browsable(provider: str) -> BrowsableConnector:
    """Resolve a provider that supports browsing, or say precisely why not."""
    try:
        connector = get_connector(provider)
    except UnknownProviderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if not isinstance(connector, BrowsableConnector):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{provider}' doesn't support browsing for importable data.",
        )
    return connector


def _reconnect_message(provider: str) -> str:
    name = getattr(get_connector(provider), "display_name", provider)
    return f"Your {name} connection is no longer valid. Reconnect it in Settings."


async def get_secret(provider: str, user_id: str, db: AsyncIOMotorDatabase) -> str:
    """Decrypted secret for this user's connection to *provider*."""
    doc = await db[INTEGRATIONS_COLLECTION].find_one({"user_id": user_id, "provider": provider})
    name = getattr(get_connector(provider), "display_name", provider)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{name} is not connected. Connect it in Settings first.",
        )
    # Absent when consent completed without returning a refresh token. Treat
    # as "needs reconnecting" rather than letting a KeyError become a 500.
    encrypted = doc.get("encrypted_secret")
    if not encrypted:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_reconnect_message(provider))
    try:
        return decrypt_token(encrypted)
    except Exception as exc:
        # Unreadable secret — most often SECRET_KEY was rotated since it was
        # stored, which no amount of retrying will fix.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_reconnect_message(provider),
        ) from exc


async def connection_metadata(provider: str, user_id: str, db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    doc = await db[INTEGRATIONS_COLLECTION].find_one({"user_id": user_id, "provider": provider})
    return (doc or {}).get("display_metadata", {}) or {}


async def call_provider(awaitable: Awaitable[T], provider: str) -> T:
    """Run a provider API call, turning its HTTP errors into actionable 4xx
    responses. Without this the raw httpx error escapes as a bare 500 and the
    UI can't tell "nothing here" apart from "not allowed to look"."""
    try:
        return await awaitable
    except ValueError as exc:
        # Connector-raised input problems (bad SQL, no project selected, a
        # malformed resource id) — the user's fault, not the server's.
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        body = exc.response.text or ""
        if code == 403 and "insufficientPermissions" in body:
            name = getattr(get_connector(provider), "display_name", provider)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"{name} access wasn't granted for this connection. Disconnect "
                    f"{name} in Settings, connect again, and accept the requested "
                    "permissions on Google's consent screen."
                ),
            ) from exc
        if code == 403:
            # Real authorisation failure at the provider (no access to that
            # project/dataset, API disabled, billing off).
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_provider_message(body, "You don't have access to that resource."),
            ) from exc
        if code in (400, 401):
            if code == 400:
                # BigQuery reports bad SQL as a 400 — surface its own message,
                # which names the line and column.
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=_provider_message(body, "The provider rejected that request."),
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=_reconnect_message(provider),
            ) from exc
        if code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That resource no longer exists, or you no longer have access to it.",
            ) from exc
        log.warning("%s API error %s: %s", provider, code, body[:500])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The provider returned an unexpected error. Please try again.",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Couldn't reach the provider. Check your connection and try again.",
        ) from exc


def _provider_message(body: str, fallback: str) -> str:
    """Pull Google's own human-readable error text out of an error body."""
    try:
        import json
        msg = json.loads(body).get("error", {}).get("message")
        return msg if isinstance(msg, str) and msg else fallback
    except Exception:
        return fallback


# ---------------------------------------------------------------------------
# Public operations
# ---------------------------------------------------------------------------

async def list_resources(
    provider: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    search: Optional[str] = None,
    options: Optional[Dict[str, Any]] = None,
) -> List[RemoteResourceSchema]:
    connector = _browsable(provider)
    secret = await get_secret(provider, user_id, db)
    opts = await _with_stored_defaults(provider, user_id, db, options)
    resources = await call_provider(connector.list_resources(secret, search, opts), provider)
    return [RemoteResourceSchema(**vars(r)) for r in resources]


async def inspect_resource(
    provider: str,
    payload: ResourceInspectRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> SourcePreview:
    """Describe a provider resource's columns without importing it.

    Same fetch the import would do, so what the user is shown is exactly what
    would be parsed. `preview_rows` lets a connector fetch a sample instead of
    the whole table -- for BigQuery that is the difference between a bounded
    query and a second full scan billed for nothing.
    """
    from app.controllers.data_management import inspect_source

    connector = _browsable(provider)
    secret = await get_secret(provider, user_id, db)
    opts = await _with_stored_defaults(provider, user_id, db, payload.options)
    opts.setdefault("preview_rows", INSPECT_ROWS)

    content, _filename = await call_provider(
        connector.fetch_resource_csv(secret, payload.resource_id, opts), provider,
    )
    return inspect_source(content)


async def import_dataset_from_provider(
    provider: str,
    project_id: str,
    payload: ResourceImportRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    # Imported here (not at module scope) to avoid a circular import --
    # data_management doesn't need to know integrations exist, only the reverse.
    from app.controllers.data_management import import_data

    connector = _browsable(provider)
    secret = await get_secret(provider, user_id, db)
    opts = await _with_stored_defaults(provider, user_id, db, payload.options)

    content, _filename = await call_provider(
        connector.fetch_resource_csv(secret, payload.resource_id, opts), provider,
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


async def _with_stored_defaults(
    provider: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    options: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Fill in options the connection already knows about (BigQuery's default
    project) so the client only has to send what it's overriding."""
    opts = dict(options or {})
    meta = await connection_metadata(provider, user_id, db)
    if not opts.get("project") and meta.get("project_id"):
        opts["project"] = meta["project_id"]
    return opts
