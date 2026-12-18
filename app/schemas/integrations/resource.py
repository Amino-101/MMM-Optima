"""Provider-agnostic browse/import schemas.

The Drive-specific DriveFile/DriveImportRequest predate these and still back
the original Drive endpoints; anything new should use these instead.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class RemoteResourceSchema(BaseModel):
    """One importable thing in a provider — a Drive file, a BigQuery table."""

    id: str
    name: str
    kind: str = "file"
    group: Optional[str] = None
    modified_at: Optional[str] = None
    size: Optional[str] = None


class ResourceImportRequest(BaseModel):
    """Payload for POST /projects/{project_id}/import/{provider} — the same
    shape as the regular multipart import, minus the file itself (fetched
    server-side from the provider instead)."""

    # Opaque to everything above the connector: a Drive file id, a BigQuery
    # `project:dataset.table`. Empty is valid when `options` fully describes
    # what to fetch (e.g. a BigQuery SQL query).
    resource_id: str = Field(default="", max_length=2048)
    name: str = Field(min_length=1, max_length=200)
    file_type: str = "combined"
    frequency: str = "weekly"
    kpi_name: str = Field(min_length=1)
    currency: str = "USD"
    description: Optional[str] = None
    column_mapping: Optional[Dict[str, Any]] = None
    #: Provider-specific knobs passed through to the connector untouched
    #: (BigQuery: {"project": ..., "sql": ...}). Connectors ignore what they
    #: don't recognise.
    options: Optional[Dict[str, Any]] = None


class ResourceInspectRequest(BaseModel):
    """Payload for POST /integrations/{provider}/inspect.

    The import request minus everything about the dataset being created --
    inspection reads a resource and creates nothing, so it needs no name,
    frequency or KPI.
    """

    resource_id: str = Field(default="", max_length=2048)
    #: Same provider-specific knobs as the import (BigQuery: project / sql).
    #: `preview_rows` asks a connector to fetch only a sample where it can.
    options: Optional[Dict[str, Any]] = None
