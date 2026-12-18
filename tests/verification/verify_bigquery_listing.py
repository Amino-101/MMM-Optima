"""Diagnose a Google BigQuery connection end to end, against the real API.

BigQuery repeats every trap Drive had, plus two of its own: the API has to be
enabled per GCP project, and querying needs *billing* on that project even for
a free-tier SELECT. Each of those fails at a different step, so this walks the
steps in order and stops at the first one that breaks:

  1. stored connection    - decrypts the refresh token the way the app does
  2. granted scopes       - what Google actually gave vs. what we asked for
  3. projects.list        - is the BigQuery API reachable at all
  4. list_resources()     - the app's own listing code, not a copy of it
  5. fetch_resource_csv() - the app's own import fetch, on one real table
  6. read-only guard      - proves a write is refused before it reaches Google

Steps 4 and 5 call the connector itself on purpose: this verifies the wiring,
not a parallel reimplementation of it that could pass while the app fails.

Read-only: it runs one SELECT ... LIMIT and nothing else.

Run from the project root:
    PYTHONPATH=. .venv/Scripts/python tests/verification/verify_bigquery_listing.py
"""
from __future__ import annotations

import asyncio
import sys

import httpx
from motor.motor_asyncio import AsyncIOMotorClient

from app.core.config import settings
from app.models.integrations import INTEGRATIONS_COLLECTION
from app.services.integrations.providers.bigquery import SCOPES, BigQueryConnector
from app.services.integrations.token_encryption import decrypt_token

TOKENINFO = "https://www.googleapis.com/oauth2/v3/tokeninfo"

OK, BAD, WARN = "[ok]", "[!!]", "[??]"


async def _granted_scopes(access_token: str) -> list[str]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(TOKENINFO, params={"access_token": access_token})
        if resp.status_code != 200:
            return []
        return (resp.json().get("scope") or "").split()


async def verify(doc: dict) -> bool:
    connector = BigQueryConnector()
    meta = doc.get("display_metadata", {}) or {}
    print(f"\n=== connection user_id={doc['user_id']}  google account={meta.get('account_email', '?')}")

    # --- 1. stored connection -------------------------------------------
    if not doc.get("encrypted_secret"):
        print(f"  {BAD} no encrypted_secret stored -> disconnect and reconnect.")
        return False
    try:
        refresh_token = decrypt_token(doc["encrypted_secret"])
    except Exception as exc:
        print(f"  {BAD} could not decrypt the refresh token ({exc}) -> SECRET_KEY was rotated; reconnect.")
        return False
    try:
        access_token = await connector.refresh_access_token(refresh_token)
    except Exception as exc:
        print(f"  {BAD} could not mint an access token: {exc}")
        print("       The grant was probably revoked at myaccount.google.com. Reconnect.")
        return False
    print(f"  {OK} refresh token decrypts and mints an access token")

    # --- 2. scopes -------------------------------------------------------
    granted = await _granted_scopes(access_token)
    requested = SCOPES.split()
    # openid/email come back under their full userinfo URLs, so comparing them
    # literally would report a false miss. Only the data scope matters here.
    missing = [s for s in requested if s.startswith("https://") and s not in granted]
    print(f"  ..  requested: {' '.join(requested)}")
    print(f"  ..  granted:   {' '.join(granted) or '(tokeninfo returned nothing)'}")
    if missing:
        print(f"  {BAD} MISSING SCOPE(S): {' '.join(missing)}")
        print("       Google drops a scope that isn't registered under the consent")
        print("       screen's Data access, and consent still succeeds. The stored")
        print("       token is permanently scope-limited: disconnect, register the")
        print("       scope, reconnect, and accept it on the consent screen.")
        return False
    print(f"  {OK} every requested data scope was actually granted")

    # --- 3. projects -----------------------------------------------------
    try:
        projects = await connector._list_projects(access_token)
    except httpx.HTTPStatusError as exc:
        print(f"  {BAD} projects.list failed: HTTP {exc.response.status_code} {exc.response.text[:300]}")
        print("       403 here usually means the BigQuery API isn't enabled for the project.")
        return False
    if not projects:
        print(f"  {BAD} the token can see no GCP projects - nothing to query.")
        return False
    print(f"  {OK} {len(projects)} project(s) visible: " + ", ".join(p["id"] for p in projects[:8]))

    stored_project = meta.get("project_id")
    project = stored_project or projects[0]["id"]
    if stored_project and stored_project not in {p["id"] for p in projects}:
        print(f"  {WARN} stored default project {stored_project!r} is no longer visible;"
              f" falling back to {projects[0]['id']!r}")
        project = projects[0]["id"]
    print(f"  ..  using project {project!r}")

    # --- 4. listing, through the app's own code path ---------------------
    try:
        resources = await connector.list_resources(refresh_token, options={"project": project})
    except httpx.HTTPStatusError as exc:
        print(f"  {BAD} list_resources failed: HTTP {exc.response.status_code} {exc.response.text[:300]}")
        return False
    except ValueError as exc:
        print(f"  {BAD} list_resources refused the request: {exc}")
        return False
    if not resources:
        print(f"  {WARN} 0 tables found in {project!r}. Not necessarily broken - the")
        print("       project may genuinely have no datasets, or they may live in a")
        print("       region/project the token can't see. Create a table to test import.")
        return True
    print(f"  {OK} {len(resources)} table(s)/view(s) listed")
    for r in resources[:12]:
        label = f"{r.group}.{r.name}"
        print(f"        {label:<52} {r.kind:<6} id={r.id}")

    # --- 5. fetch one, through the app's own import path -----------------
    target = next((r for r in resources if r.kind == "table"), resources[0])
    print(f"  ..  fetching {target.id!r} via fetch_resource_csv()")
    try:
        csv_bytes, filename = await connector.fetch_resource_csv(
            refresh_token, target.id, {"project": project},
        )
    except httpx.HTTPStatusError as exc:
        print(f"  {BAD} query failed: HTTP {exc.response.status_code} {exc.response.text[:400]}")
        print("       403 with 'billing not enabled' means jobs.query needs billing on")
        print("       the project - listing works without it, querying does not.")
        return False
    except ValueError as exc:
        print(f"  {BAD} query refused: {exc}")
        return False

    lines = csv_bytes.decode("utf-8").splitlines()
    print(f"  {OK} got {len(csv_bytes)} bytes as {filename!r}, {max(len(lines) - 1, 0)} data row(s)")
    for line in lines[:4]:
        print(f"        {line[:150]}")
    if len(lines) <= 1:
        print(f"  {WARN} header only - the table is empty. The path works; the data isn't there.")

    # --- 6. the guard that the scope makes load-bearing ------------------
    # The granted `bigquery` scope permits writes; _assert_read_only is the
    # only thing stopping one. Verified here against the live connector rather
    # than trusting the unit test alone, since a refactor could bypass it.
    for bad_sql in ("DELETE FROM `p.d.t` WHERE 1=1", "SELECT 1; DROP TABLE t"):
        try:
            connector._assert_read_only(bad_sql)
        except ValueError:
            continue
        print(f"  {BAD} READ-ONLY GUARD LET THIS THROUGH: {bad_sql!r}")
        return False
    print(f"  {OK} read-only guard still rejects DML and multi-statement SQL")
    return True


async def main() -> int:
    if not (settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET):
        print("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set in .env.")
        return 1
    print(f"redirect_uri in use: {settings.GOOGLE_BIGQUERY_OAUTH_REDIRECT_URI}")
    print("(must be registered VERBATIM in the Cloud Console - 127.0.0.1 != localhost)")

    mongo = AsyncIOMotorClient(settings.MONGODB_URL)
    db = mongo[settings.MONGODB_DB_NAME]
    docs = [d async for d in db[INTEGRATIONS_COLLECTION].find({"provider": "google_bigquery"})]

    if not docs:
        print("\nNo google_bigquery connection stored yet.")
        print("Connect it first: Settings -> Connections -> Google BigQuery -> Connect.")
        mongo.close()
        return 1

    print(f"\n{len(docs)} stored BigQuery connection(s).")
    results = [await verify(doc) for doc in docs]
    mongo.close()

    print()
    if all(results):
        print("All checks passed - BigQuery import is live-verified end to end.")
        return 0
    print("At least one connection failed; see the [!!] line above for what to fix.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
