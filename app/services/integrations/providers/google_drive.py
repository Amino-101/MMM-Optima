"""Google Drive connector — the first implementation of OAuthConnector.

Phase 1 was connect/disconnect only. Phase 2 adds the actual Drive API
calls: listing CSV/Sheets files and fetching one's content, both minting a
fresh access token from the stored refresh token first (access tokens
expire hourly; only the refresh token is persisted).

Browsing is exposed through the generic BrowsableConnector interface
(list_resources / fetch_resource_csv) so the same routes, controller and
import modal serve Drive, BigQuery and anything added later. The Drive-shaped
list_files() / fetch_file_bytes() remain as the provider's own natural API —
the generic methods are thin adapters over them.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.services.integrations.base import (
    BrowsableConnector,
    ConnectorResult,
    RemoteResource,
)
from app.services.integrations.providers._google_oauth import GoogleOAuthConnector

DRIVE_FILES_ENDPOINT = "https://www.googleapis.com/drive/v3/files"

# CSVs uploaded as-is, plus native Google Sheets (which aren't a downloadable
# binary — they need the export endpoint instead of a plain media download).
_IMPORTABLE_MIME_TYPES = ["text/csv", "application/vnd.google-apps.spreadsheet"]
_SHEET_MIME_TYPE = "application/vnd.google-apps.spreadsheet"

# drive.readonly (not the narrower drive.file) because Phase 2 is a
# self-built file browser, not Google's Picker widget — the backend needs
# to list/read arbitrary files the user owns, not just ones explicitly
# opened through a picker consent.
SCOPES = "openid email https://www.googleapis.com/auth/drive.readonly"


class GoogleDriveConnector(GoogleOAuthConnector, BrowsableConnector):
    provider = "google_drive"
    display_name = "Google Drive"
    resource_noun = "file"
    scopes = SCOPES

    @property
    def redirect_uri(self) -> str:
        return settings.GOOGLE_OAUTH_REDIRECT_URI

    async def handle_callback(self, code: str) -> ConnectorResult:
        tokens = await self._exchange_code_for_tokens(code)
        userinfo = await self._fetch_userinfo(tokens["access_token"])
        return ConnectorResult(
            secret=tokens.get("refresh_token"),  # None on re-consent -- handled generically by the controller
            display_metadata={
                "account_email": userinfo.get("email"),
                "scopes": (tokens.get("scope") or "").split(),
            },
        )

    # ------------------------------------------------------------------
    # BrowsableConnector — generic adapters over the Drive-shaped methods
    # below, so the shared browse/import routes work unchanged.
    # ------------------------------------------------------------------

    async def list_resources(
        self,
        secret: str,
        search: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> List[RemoteResource]:
        raw = await self.list_files(secret, search)
        return [
            RemoteResource(
                id=f["id"],
                name=f["name"],
                kind="file",
                modified_at=f.get("modifiedTime"),
                size=f.get("size"),
            )
            for f in raw
        ]

    async def fetch_resource_csv(
        self,
        secret: str,
        resource_id: str,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bytes, str]:
        return await self.fetch_file_bytes(secret, resource_id)

    # ------------------------------------------------------------------
    # Phase 2 — actual Drive data access, using the stored refresh token
    # ------------------------------------------------------------------

    async def list_files(self, refresh_token: str, search: Optional[str] = None) -> List[Dict[str, Any]]:
        """CSV + native Google Sheets the user owns or can access, newest
        first, optionally name-filtered."""
        access_token = await self.refresh_access_token(refresh_token)
        mime_clause = " or ".join(f"mimeType = '{m}'" for m in _IMPORTABLE_MIME_TYPES)
        query = f"trashed = false and ({mime_clause})"
        if search:
            # Drive's query language escapes literals with a backslash --
            # only ' and \ need it inside a single-quoted string.
            escaped = search.replace("\\", "\\\\").replace("'", "\\'")
            query += f" and name contains '{escaped}'"

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(DRIVE_FILES_ENDPOINT, params={
                "q": query,
                "fields": "files(id,name,mimeType,modifiedTime,size)",
                "orderBy": "modifiedTime desc",
                "pageSize": 50,
            }, headers={"Authorization": f"Bearer {access_token}"})
            resp.raise_for_status()
            return resp.json().get("files", [])

    async def fetch_file_bytes(self, refresh_token: str, file_id: str) -> Tuple[bytes, str]:
        """Download a CSV as-is, or export a native Sheet to CSV — Sheets
        aren't a binary file, so the plain media download doesn't work for
        them. Returns (content, filename)."""
        access_token = await self.refresh_access_token(refresh_token)
        headers = {"Authorization": f"Bearer {access_token}"}
        # Percent-encode with an empty safe set so no id can escape its path
        # segment. The request schema constrains this too; belt and braces,
        # since this method is reachable from any future caller.
        safe_id = quote(file_id, safe="")

        async with httpx.AsyncClient(timeout=30.0) as client:
            meta_resp = await client.get(
                f"{DRIVE_FILES_ENDPOINT}/{safe_id}", params={"fields": "name,mimeType"}, headers=headers,
            )
            meta_resp.raise_for_status()
            meta = meta_resp.json()

            if meta.get("mimeType") == _SHEET_MIME_TYPE:
                content_resp = await client.get(
                    f"{DRIVE_FILES_ENDPOINT}/{safe_id}/export", params={"mimeType": "text/csv"}, headers=headers,
                )
            else:
                content_resp = await client.get(
                    f"{DRIVE_FILES_ENDPOINT}/{safe_id}", params={"alt": "media"}, headers=headers,
                )
            content_resp.raise_for_status()
            return content_resp.content, meta.get("name", "google-drive-import.csv")
