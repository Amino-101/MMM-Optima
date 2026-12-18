"""HTTP routes for third-party data-source connections.

Generic over provider: every route takes a ``{provider}`` path segment and
dispatches through the connector registry — adding a provider never means
adding a route.
"""

from typing import Any, Dict, List

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import RedirectResponse
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.integrations import (
    browse_controller,
    google_drive_controller,
    integrations_controller,
)
from app.core.database import get_database
from app.core.security import get_current_user
from app.schemas.data_management import SourcePreview
from app.schemas.integrations import (
    ConnectResponse,
    DriveFile,
    IntegrationStatus,
    RemoteResourceSchema,
    ResourceInspectRequest,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get(
    "",
    response_model=List[IntegrationStatus],
    summary="List every provider's catalog info and this user's connection state",
)
async def list_integrations(
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[IntegrationStatus]:
    return await integrations_controller.list_integrations(current_user["id"], db)


@router.get(
    "/{provider}/connect",
    response_model=ConnectResponse,
    summary="Start a redirect-based provider's OAuth connect flow",
    description="Returns the URL to navigate the browser to (full page nav, not fetchable — it's the provider's own consent screen).",
)
async def connect(
    provider: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ConnectResponse:
    return await integrations_controller.start_connect(provider, current_user["id"], db)


@router.get(
    "/{provider}/callback",
    summary="OAuth redirect target",
    description="The provider redirects the browser here after consent — not an authenticated API call, and not meant to be hit directly.",
    include_in_schema=False,
)
async def callback(
    provider: str,
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> RedirectResponse:
    redirect_url = await integrations_controller.handle_oauth_callback(provider, code, state, db)
    return RedirectResponse(url=redirect_url)


@router.post(
    "/{provider}/credentials",
    response_model=IntegrationStatus,
    summary="Connect a credential-based provider (Snowflake, AWS, ...)",
)
async def connect_with_credentials(
    provider: str,
    fields: Dict[str, Any] = Body(...),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> IntegrationStatus:
    return await integrations_controller.connect_with_credentials(provider, current_user["id"], fields, db)


@router.delete(
    "/{provider}",
    status_code=204,
    summary="Disconnect a provider",
)
async def disconnect(
    provider: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> None:
    await integrations_controller.disconnect(provider, current_user["id"], db)


# ---------------------------------------------------------------------------
# Browsing importable data. Generic over provider — any connector that
# implements BrowsableConnector is served here. The matching import route
# lives under /projects/{project_id}/import/{provider} in data_routes.py,
# since it creates a dataset resource, not an integrations one.
# ---------------------------------------------------------------------------

@router.post(
    "/{provider}/inspect",
    response_model=SourcePreview,
    summary="Describe a provider resource's columns, without importing it",
)
async def inspect_provider_resource(
    provider: str,
    payload: ResourceInspectRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> SourcePreview:
    return await browse_controller.inspect_resource(
        provider, payload, current_user["id"], db,
    )


@router.get(
    "/{provider}/resources",
    response_model=List[RemoteResourceSchema],
    summary="List importable resources (files, tables, ...) from a connected provider",
)
async def list_provider_resources(
    provider: str,
    search: str = Query(default=None, description="Optional name filter"),
    project: str = Query(default=None, description="Provider-specific scope (BigQuery: GCP project id)"),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[RemoteResourceSchema]:
    return await browse_controller.list_resources(
        provider, current_user["id"], db, search=search,
        options={"project": project} if project else None,
    )


@router.get(
    "/google_drive/files",
    response_model=List[DriveFile],
    summary="List CSV / Google Sheets files from the connected Google Drive",
    deprecated=True,
    description="Superseded by GET /integrations/{provider}/resources. Kept so existing clients keep working.",
)
async def list_google_drive_files(
    search: str = Query(default=None, description="Optional filename filter"),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[DriveFile]:
    return await google_drive_controller.list_files(current_user["id"], db, search=search)
