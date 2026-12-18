"""Live-verify the provider-agnostic browse/import surface against a running app.

The pytest suite covers this with the connectors mocked out, which proves the
plumbing but not the wiring: a wrong scope, an unregistered redirect URI or a
route that never reaches the connector all pass a mocked test and fail in
production. This hits the real server over HTTP instead.

Two halves, because they need different things:

  A. Provider-agnostic surface (no Google consent needed)
     Catalog capabilities, the generated consent URL, and every refusal path
     for a provider that isn't connected. Runs as a throwaway user.

  B. The refactor regression (needs a real connected provider)
     BigQuery's arrival rewrote Drive's browse path into the generic one.
     This re-lists the *real* connected Drive through
     GET /integrations/{provider}/resources and asserts it still works.
     Skipped automatically when nothing is connected.

Read-only apart from the throwaway user's own project, which it deletes.

Run from the project root, with the backend up:
    PYTHONPATH=. .venv/Scripts/python tests/verification/verify_provider_browse_live.py
"""
from __future__ import annotations

import sys
import uuid
from urllib.parse import parse_qs, urlparse

import requests
from pymongo import MongoClient

from app.core.config import settings
from app.core.security import PURPOSE_OAUTH_STATE, create_access_token
from app.models.integrations import INTEGRATIONS_COLLECTION
from app.services.integrations.providers.bigquery import SCOPES as BQ_SCOPES

BASE = "http://127.0.0.1:8000/api/v1"

passed: list[str] = []
failed: list[str] = []


def check(cond: bool, label: str, detail: str = "") -> bool:
    (passed if cond else failed).append(label)
    print(f"  {'[ok]' if cond else '[!!]'} {label}" + (f"\n       {detail}" if detail and not cond else ""))
    return cond


def register() -> tuple[dict, str]:
    email = f"browse-verify-{uuid.uuid4().hex[:10]}@example.com"
    password = "VerifyPass123!"
    r = requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": email.split("@")[0],
        "password": password, "full_name": "Browse Verify",
    }, timeout=20)
    if r.status_code not in (200, 201):
        print(f"register failed: HTTP {r.status_code} {r.text[:200]}")
        sys.exit(1)
    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=20)
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, email


# ---------------------------------------------------------------------------
# A. Provider-agnostic surface
# ---------------------------------------------------------------------------

def part_a(h: dict) -> None:
    print("\n=== A. provider-agnostic surface (no Google consent needed)")

    r = requests.get(f"{BASE}/integrations", headers=h, timeout=20)
    if not check(r.status_code == 200, "catalog responds", r.text[:200]):
        return
    catalog = {i["provider"]: i for i in r.json()}
    print(f"  ..  providers: {', '.join(catalog)}")

    bq = catalog.get("google_bigquery")
    drive = catalog.get("google_drive")
    if not check(bq is not None, "google_bigquery is registered"):
        return
    check(drive is not None, "google_drive is still registered")

    # The frontend renders entirely from these three fields; if they're wrong
    # the import modal silently offers the wrong UI for the provider.
    check(bq["browsable"] is True, "bigquery advertises browsable=True")
    check(bq["resource_noun"] == "table", f"bigquery resource_noun == 'table' (got {bq['resource_noun']!r})")
    check(bq["supports_sql"] is True, "bigquery advertises supports_sql=True")
    check(drive["resource_noun"] == "file", f"drive resource_noun == 'file' (got {drive['resource_noun']!r})")
    check(drive["supports_sql"] is False, "drive does NOT advertise SQL support")
    check(bq["configured"] is True, "bigquery is configured (client id/secret present)")

    # --- the consent URL, which is where a scope/redirect typo actually bites
    r = requests.get(f"{BASE}/integrations/google_bigquery/connect", headers=h, timeout=20)
    if check(r.status_code == 200, "connect returns an authorization URL", r.text[:200]):
        url = r.json()["authorization_url"]
        q = parse_qs(urlparse(url).query)
        scope = (q.get("scope") or [""])[0]
        redirect = (q.get("redirect_uri") or [""])[0]
        print(f"  ..  redirect_uri: {redirect}")
        print(f"  ..  scope:        {scope}")
        check("https://www.googleapis.com/auth/bigquery" in scope,
              "consent URL requests the bigquery scope")
        check("drive" not in scope, "consent URL does NOT over-request Drive scope")
        check(redirect == settings.GOOGLE_BIGQUERY_OAUTH_REDIRECT_URI,
              "consent URL uses the BigQuery callback, not Drive's",
              f"got {redirect!r}")
        check(redirect.endswith("/google_bigquery/callback"),
              "callback path matches the generic {provider} route")
        check((q.get("access_type") or [""])[0] == "offline",
              "access_type=offline (so a refresh token comes back)")
        check(set(BQ_SCOPES.split()) == set(scope.split()),
              "connector SCOPES and the live URL agree")

    # --- refusal paths: each must be actionable, not a bare 500
    r = requests.get(f"{BASE}/integrations/google_bigquery/resources", headers=h, timeout=30)
    check(r.status_code == 400, f"listing an unconnected provider -> 400 (got {r.status_code})", r.text[:200])
    if r.status_code == 400:
        detail = r.json().get("detail", "")
        check("BigQuery" in detail, f"...and names the provider: {detail!r}")

    r = requests.get(f"{BASE}/integrations/not_a_provider/resources", headers=h, timeout=20)
    check(r.status_code == 404, f"unknown provider -> 404 (got {r.status_code})", r.text[:200])

    r = requests.get(f"{BASE}/integrations/google_bigquery/resources", timeout=20)
    check(r.status_code in (401, 403), f"unauthenticated listing -> 401/403 (got {r.status_code})")

    # An OAuth state token must never authenticate an API call. This is the
    # replay hole that was closed; re-prove it end to end over real HTTP.
    state = create_access_token("000000000000000000000000", purpose=PURPOSE_OAUTH_STATE)
    r = requests.get(f"{BASE}/integrations", headers={"Authorization": f"Bearer {state}"}, timeout=20)
    check(r.status_code in (401, 403),
          f"oauth_state token is rejected as a bearer token (got {r.status_code})")


def part_a_import(h: dict) -> None:
    """The import route's refusals, which need a real project to hit."""
    r = requests.post(f"{BASE}/projects", json={"name": "Provider Browse Verify"}, headers=h, timeout=20)
    if r.status_code not in (200, 201):
        print(f"  [??] could not create a project ({r.status_code}); skipping import checks")
        return None
    pid = r.json()["id"]

    payload = {
        "resource_id": "proj:ds.tbl", "name": "bq import",
        "kpi_name": "revenue", "frequency": "weekly", "currency": "USD",
        "options": {"project": "some-project"},
    }
    r = requests.post(f"{BASE}/projects/{pid}/import/provider/google_bigquery",
                      json=payload, headers=h, timeout=60)
    check(r.status_code == 400,
          f"import from an unconnected provider -> 400 (got {r.status_code})", r.text[:200])

    r = requests.post(f"{BASE}/projects/{pid}/import/provider/nope",
                      json=payload, headers=h, timeout=30)
    check(r.status_code == 404, f"import from an unknown provider -> 404 (got {r.status_code})", r.text[:200])
    return pid


# ---------------------------------------------------------------------------
# B. Regression: the real Drive connection through the generic route
# ---------------------------------------------------------------------------

def part_b() -> None:
    print("\n=== B. refactor regression: real connected provider via the generic route")
    mongo = MongoClient(settings.MONGODB_URL)
    db = mongo[settings.MONGODB_DB_NAME]
    docs = list(db[INTEGRATIONS_COLLECTION].find({}))
    mongo.close()

    if not docs:
        print("  [??] no provider connected on this machine - skipping.")
        print("       (Connect BigQuery, then re-run verify_bigquery_listing.py.)")
        return

    for doc in docs:
        provider = doc["provider"]
        meta = doc.get("display_metadata", {}) or {}
        print(f"\n  -- {provider} (account {meta.get('account_email') or meta.get('email', '?')})")
        # Impersonate the owner: this is the only way to exercise the real
        # stored token over HTTP without doing the consent dance again.
        h = {"Authorization": f"Bearer {create_access_token(doc['user_id'])}"}

        r = requests.get(f"{BASE}/integrations/{provider}/resources", headers=h, timeout=90)
        if r.status_code == 200:
            items = r.json()
            check(True, f"generic route lists {len(items)} resource(s) from the real {provider}")
            for it in items[:5]:
                group = f"{it['group']}." if it.get("group") else ""
                print(f"        {group}{it['name'][:60]}  [{it['kind']}]")
            if items:
                keys = set(items[0])
                check({"id", "name", "kind"} <= keys,
                      f"resources match the RemoteResource contract (got {sorted(keys)})")
        elif r.status_code == 403:
            check(False, f"{provider} listing 403'd - scope was never granted",
                  r.json().get("detail", r.text[:200]))
        else:
            check(False, f"{provider} listing returned HTTP {r.status_code}", r.text[:300])

        # The deprecated Drive-specific route must still answer identically,
        # since it's kept only so existing clients don't break.
        if provider == "google_drive":
            r2 = requests.get(f"{BASE}/integrations/google_drive/files", headers=h, timeout=90)
            check(r2.status_code == r.status_code,
                  f"deprecated /google_drive/files agrees with the generic route "
                  f"({r2.status_code} vs {r.status_code})")
            if r.status_code == 200 and r2.status_code == 200:
                check(len(r2.json()) == len(r.json()),
                      f"...and returns the same count ({len(r2.json())} vs {len(r.json())})")


def main() -> int:
    print(f"backend: {BASE}")
    h, email = register()
    print(f"throwaway user: {email}")

    part_a(h)
    pid = part_a_import(h)
    part_b()

    if pid:
        requests.delete(f"{BASE}/projects/{pid}", headers=h, timeout=20)

    print(f"\n{'=' * 60}\n{len(passed)} passed, {len(failed)} failed")
    for f in failed:
        print(f"  FAILED: {f}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
