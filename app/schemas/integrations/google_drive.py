"""Schemas for the Google Drive file browser and import-from-Drive flow."""

from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class DriveFile(BaseModel):
    """One file returned by GET /integrations/google_drive/files."""

    id: str
    name: str
    mime_type: str = Field(alias="mimeType")
    modified_time: Optional[str] = Field(default=None, alias="modifiedTime")
    size: Optional[str] = None

    model_config = {"populate_by_name": True}


class DriveImportRequest(BaseModel):
    """Payload for POST /projects/{project_id}/import/google-drive — same
    shape as the regular multipart import, minus the file itself (fetched
    server-side from Drive using file_id instead)."""

    # Constrained because it is interpolated into the Drive API URL path.
    # Google's file ids are URL-safe base64-ish tokens; anything outside that
    # alphabet (notably '/' or '.') could redirect the request to a different
    # endpoint than the one intended.
    file_id: str = Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=200)
    file_type: str = "combined"
    frequency: str = "weekly"
    kpi_name: str = Field(min_length=1)
    currency: str = "USD"
    description: Optional[str] = None
    column_mapping: Optional[Dict[str, Any]] = None
