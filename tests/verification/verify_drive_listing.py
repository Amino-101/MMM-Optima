"""Diagnose why Google Drive file listing comes back empty.

Uses the real stored connection (decrypting the refresh token exactly the way
the app does) and compares three queries against Drive:

  1. the app's actual query (CSV + native Sheets, My Drive only)
  2. the same query, but including shared drives
  3. no MIME filter at all — everything the token can see

Whichever of those returns rows tells you which assumption is wrong.
Read-only: lists files, never downloads, modifies, or deletes anything.

Run from the project root:
    .venv/Scripts/python tests/verification/verify_drive_listing.py
"""
from __future__ import annotations

import asyncio
import sys

import httpx
from motor.motor_asyncio import AsyncIOMotorClient

from app.core.config import settings
from app.models.integrations import INTEGRATIONS_COLLECTION
from app.services.integrations.providers.google_drive import (
    DRIVE_FILES_ENDPOINT,
    _IMPORTABLE_MIME_TYPES,
    GoogleDriveConnector,
)
from app.services.integrations.token_encryption import decrypt_token

FIELDS = "files(id,name,mimeType,modifiedTime,size,owners(emailAddress),parents,driveId)"


async def _query(client: httpx.AsyncClient, token: str, label: str, params: dict) -> list[dict]:
    resp = await client.get(
        DRIVE_FILES_ENDPOINT,
        params={"fields": FIELDS, "pageSize": 50, **params},
        headers={"Authorization": f"Bearer {token}"},
    )
    if resp.status_code != 200:
        print(f"\n--- {label}\n    HTTP {resp.status_code}: {resp.text[:300]}")
        return []
    files = resp.json().get("files", [])
    print(f"\n--- {label}\n    {len(files)} file(s)")
    for f in files[:25]:
        owner = (f.get("owners") or [{}])[0].get("emailAddress", "?")
        where = "shared-drive" if f.get("driveId") else "my-drive"
        print(f"      {f['name'][:44]:<46} {f['mimeType'][:44]:<46} [{where}] {owner}")
    return files


async def main() -> int:
    mongo = AsyncIOMotorClient(settings.MONGODB_URL)
    db = mongo[settings.MONGODB_DB_NAME]

    docs = [d async for d in db[INTEGRATIONS_COLLECTION].find({"provider": "google_drive"})]
    if not docs:
        print("No google_drive connection stored. Connect it in Settings first.")
        return 1

    print(f"{len(docs)} stored Google Drive connection(s).")
    for doc in docs:
        meta = doc.get("display_metadata", {})
        print(f"\n=== connection for user_id={doc['user_id']}  google account={meta.get('email', '?')}")

        if not doc.get("encrypted_secret"):
            print("    No encrypted_secret stored -> needs reconnecting.")
            continue

        try:
            refresh_token = decrypt_token(doc["encrypted_secret"])
        except Exception as exc:
            print(f"    Could not decrypt refresh token ({exc}) -> SECRET_KEY probably rotated.")
            continue

        try:
            access_token = await GoogleDriveConnector().refresh_access_token(refresh_token)
        except Exception as exc:
            print(f"    Could not mint an access token: {exc}")
            continue

        mime_clause = " or ".join(f"mimeType = '{m}'" for m in _IMPORTABLE_MIME_TYPES)
        app_q = f"trashed = false and ({mime_clause})"

        async with httpx.AsyncClient(timeout=30.0) as client:
            await _query(client, access_token, "1. the app's exact query", {"q": app_q})
            await _query(client, access_token, "2. same query + shared drives", {
                "q": app_q, "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            })
            everything = await _query(client, access_token, "3. NO mime filter (everything visible)", {
                "q": "trashed = false",
                "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            })

        # Anything spreadsheet-ish that the app's filter is rejecting?
        missed = [
            f for f in everything
            if f["mimeType"] not in _IMPORTABLE_MIME_TYPES
            and any(k in f["name"].lower() for k in (".csv", ".xls", ".xlsx", ".tsv"))
        ]
        if missed:
            print("\n!!! Data-looking files the app's MIME filter EXCLUDES:")
            for f in missed:
                print(f"      {f['name']}  ->  {f['mimeType']}")

    mongo.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
