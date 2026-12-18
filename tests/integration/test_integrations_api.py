"""Integration tests for the third-party data-source connections module.

Generic-over-provider by design (see app/services/integrations/registry.py)
— these tests exercise Google Drive as the one registered provider, but
also assert on the generic dispatch (unknown provider -> 404, catalog
fields present) that any future provider gets for free.

Connect/callback skip the real Google network calls (they don't need a
live round-trip to verify their own logic) the same way the rest of this
suite skips real Meridian HMC — see conftest.py's force_bayesian_backend
for the analogous pattern.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from app.core.config import settings

pytestmark = pytest.mark.integration

GOOGLE_DRIVE = "google_drive"


class TestConnectNotConfigured:
    async def test_connect_returns_501_when_google_not_configured(self, client, auth_headers, monkeypatch):
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "")
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/connect", headers=auth_headers)
        assert resp.status_code == 501

    async def test_connect_requires_authentication(self, client):
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/connect")
        assert resp.status_code in (401, 403)

    async def test_unknown_provider_404s(self, client, auth_headers):
        resp = await client.get("/integrations/not_a_real_provider/connect", headers=auth_headers)
        assert resp.status_code == 404


class TestConnectConfigured:
    async def test_connect_returns_a_well_formed_authorization_url(self, client, auth_headers, monkeypatch):
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-secret")

        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/connect", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        url = resp.json()["authorization_url"]

        assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        assert "client_id=test-client-id" in url
        assert "access_type=offline" in url
        assert "prompt=consent" in url
        assert "state=" in url
        # scope must request Drive read access -- URL-encoded, so check the
        # distinctive suffix rather than the literal scope URL.
        assert "drive.readonly" in url

    async def test_state_param_is_a_decodable_token_for_the_calling_user(self, client, auth_headers, monkeypatch):
        from app.core.security import decode_access_token
        from urllib.parse import urlparse, parse_qs

        monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id")
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-secret")

        me = await client.get("/auth/me", headers=auth_headers)
        user_id = me.json()["id"]

        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/connect", headers=auth_headers)
        url = resp.json()["authorization_url"]
        state = parse_qs(urlparse(url).query)["state"][0]

        payload = decode_access_token(state)
        assert payload["sub"] == user_id

    async def test_state_param_cannot_be_replayed_as_an_api_credential(self, client, auth_headers, monkeypatch):
        """The state value passes through Google, the browser's history and
        both sides' access logs. Anyone who reads it must NOT be able to send
        it back as `Authorization: Bearer <state>` and act as the user."""
        from urllib.parse import urlparse, parse_qs

        monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id")
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-secret")

        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/connect", headers=auth_headers)
        state = parse_qs(urlparse(resp.json()["authorization_url"]).query)["state"][0]

        stolen = await client.get("/auth/me", headers={"Authorization": f"Bearer {state}"})
        assert stolen.status_code == 401


class TestCallback:
    async def test_a_real_access_token_is_rejected_as_oauth_state(self, client, auth_headers):
        """The converse direction: a valid API token must not be usable as
        state to bind a connection onto someone else's account."""
        access_token = auth_headers["Authorization"].split(" ", 1)[1]
        resp = await client.get(
            f"/integrations/{GOOGLE_DRIVE}/callback",
            params={"code": "irrelevant", "state": access_token},
        )
        assert resp.status_code in (302, 307)
        assert f"connections={GOOGLE_DRIVE}_error" in resp.headers["location"]

    async def test_invalid_state_redirects_to_error_without_raising(self, client):
        resp = await client.get(
            f"/integrations/{GOOGLE_DRIVE}/callback",
            params={"code": "irrelevant", "state": "not-a-real-token"},
        )
        assert resp.status_code in (302, 307)
        assert f"connections={GOOGLE_DRIVE}_error" in resp.headers["location"]

    async def test_missing_query_params_is_a_client_error_not_a_crash(self, client):
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/callback")
        assert resp.status_code == 422

    async def test_callback_for_an_unknown_provider_redirects_to_error(self, client):
        resp = await client.get(
            "/integrations/not_a_real_provider/callback",
            params={"code": "irrelevant", "state": "not-a-real-token"},
        )
        assert resp.status_code in (302, 307)
        assert "connections=not_a_real_provider_error" in resp.headers["location"]


class TestListCatalog:
    async def test_list_includes_generic_catalog_fields(self, client, auth_headers):
        """Proves the dispatch is generic, not Google-specific: any future
        provider registered in registry.py gets display_name/auth_type/
        configured for free from this same endpoint."""
        resp = await client.get("/integrations", headers=auth_headers)
        assert resp.status_code == 200
        google = next(s for s in resp.json() if s["provider"] == GOOGLE_DRIVE)
        assert google["display_name"] == "Google Drive"
        assert google["auth_type"] == "oauth"
        assert "configured" in google

    async def test_not_connected_by_default(self, client, auth_headers):
        resp = await client.get("/integrations", headers=auth_headers)
        google = next(s for s in resp.json() if s["provider"] == GOOGLE_DRIVE)
        assert google["connected"] is False
        assert google["display_metadata"] == {}


class TestListAndDisconnect:
    async def test_lists_a_manually_connected_account(self, client, auth_headers, _test_db_connection):
        me = await client.get("/auth/me", headers=auth_headers)
        user_id = me.json()["id"]

        await _test_db_connection["integration_connections"].insert_one({
            "user_id": user_id,
            "provider": GOOGLE_DRIVE,
            "encrypted_secret": "not-a-real-encrypted-token",
            "display_metadata": {
                "account_email": "test.user@gmail.com",
                "scopes": ["openid", "email", "https://www.googleapis.com/auth/drive.readonly"],
            },
            "created_at": datetime.now(timezone.utc),
        })

        resp = await client.get("/integrations", headers=auth_headers)
        google = next(s for s in resp.json() if s["provider"] == GOOGLE_DRIVE)
        assert google["connected"] is True
        assert google["display_metadata"]["account_email"] == "test.user@gmail.com"

    async def test_disconnect_removes_the_connection(self, client, auth_headers, _test_db_connection):
        me = await client.get("/auth/me", headers=auth_headers)
        user_id = me.json()["id"]
        await _test_db_connection["integration_connections"].insert_one({
            "user_id": user_id, "provider": GOOGLE_DRIVE,
            "encrypted_secret": "x", "display_metadata": {"account_email": "a@b.com"},
            "created_at": datetime.now(timezone.utc),
        })

        resp = await client.delete(f"/integrations/{GOOGLE_DRIVE}", headers=auth_headers)
        assert resp.status_code == 204

        resp = await client.get("/integrations", headers=auth_headers)
        google = next(s for s in resp.json() if s["provider"] == GOOGLE_DRIVE)
        assert google["connected"] is False

    async def test_disconnect_unknown_provider_404s(self, client, auth_headers):
        resp = await client.delete("/integrations/not_a_real_provider", headers=auth_headers)
        assert resp.status_code == 404

    async def test_connections_are_isolated_per_user(self, client, auth_headers, other_auth_headers, _test_db_connection):
        me = await client.get("/auth/me", headers=auth_headers)
        user_id = me.json()["id"]
        await _test_db_connection["integration_connections"].insert_one({
            "user_id": user_id, "provider": GOOGLE_DRIVE,
            "encrypted_secret": "x", "display_metadata": {"account_email": "owner@gmail.com"},
            "created_at": datetime.now(timezone.utc),
        })

        resp = await client.get("/integrations", headers=other_auth_headers)
        google = next(s for s in resp.json() if s["provider"] == GOOGLE_DRIVE)
        assert google["connected"] is False


# ---------------------------------------------------------------------------
# Phase 2 — browsing/importing actual Drive files. The connector's HTTP
# calls to Google are monkeypatched at the class level (GoogleDriveConnector
# is instantiated once as a module-level singleton in
# google_drive_controller.py, so patching the class affects that instance
# too) -- same "skip the real network call" spirit as force_bayesian_backend.
# ---------------------------------------------------------------------------

from app.services.integrations.providers.google_drive import GoogleDriveConnector
from app.services.integrations.token_encryption import encrypt_token

SAMPLE_CSV = (
    b"Date,Region,TV_Spend,TV_Impressions,Meta_Spend,Meta_Impressions,Google_Spend,Revenue,PriceIdx,IsHoliday\n"
    b"2024-01-01,US-East,52000,4333333,40000,8000000,35000,1250000,1.02,0\n"
    b"2024-01-08,US-East,54000,4500000,42000,8400000,36000,1290000,1.01,0\n"
    b"2024-01-15,US-East,55000,4583333,44000,8800000,37000,1310000,1.03,0\n"
    b"2024-01-22,US-East,56000,4666667,45000,9000000,38000,1330000,1.00,0\n"
)
SAMPLE_MAPPING = {
    "date_col": "date",
    "geo_col": "region",
    "kpi_col": "revenue",
    "media_cols": {
        "TV": {"spend": "tv_spend", "impressions": "tv_impressions"},
        "Meta": {"spend": "meta_spend", "impressions": "meta_impressions"},
        "Google": {"spend": "google_spend"},
    },
}


async def _connect_drive(client, auth_headers, _test_db_connection) -> str:
    me = await client.get("/auth/me", headers=auth_headers)
    user_id = me.json()["id"]
    await _test_db_connection["integration_connections"].insert_one({
        "user_id": user_id, "provider": GOOGLE_DRIVE,
        "encrypted_secret": encrypt_token("fake-refresh-token"),
        "display_metadata": {"account_email": "test.user@gmail.com"},
        "created_at": datetime.now(timezone.utc),
    })
    return user_id


class TestDriveApiErrorTranslation:
    """Google's HTTP errors must arrive as actionable 4xx responses.

    Regression guard: these used to escape as bare 500s, and the import modal
    rendered a failed request as an empty file list — so "Drive access was
    never granted" was indistinguishable from "you have no CSVs".
    """

    async def test_missing_drive_scope_explains_how_to_fix_it(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect_drive(client, auth_headers, _test_db_connection)

        async def fake_list_files(self, refresh_token, search=None):
            raise httpx.HTTPStatusError(
                "403 Forbidden",
                request=httpx.Request("GET", "https://www.googleapis.com/drive/v3/files"),
                response=httpx.Response(
                    403,
                    json={"error": {"code": 403, "errors": [{"reason": "insufficientPermissions"}]}},
                ),
            )

        monkeypatch.setattr(GoogleDriveConnector, "list_files", fake_list_files)
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files", headers=auth_headers)

        assert resp.status_code == 403
        detail = resp.json()["detail"].lower()
        assert "disconnect" in detail and "consent" in detail

    async def test_revoked_token_asks_the_user_to_reconnect(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect_drive(client, auth_headers, _test_db_connection)

        async def fake_list_files(self, refresh_token, search=None):
            raise httpx.HTTPStatusError(
                "401 Unauthorized",
                request=httpx.Request("GET", "https://www.googleapis.com/drive/v3/files"),
                response=httpx.Response(401, json={"error": "invalid_grant"}),
            )

        monkeypatch.setattr(GoogleDriveConnector, "list_files", fake_list_files)
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files", headers=auth_headers)

        assert resp.status_code == 400
        assert "reconnect" in resp.json()["detail"].lower()

    async def test_network_failure_is_a_502_not_a_500(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect_drive(client, auth_headers, _test_db_connection)

        async def fake_list_files(self, refresh_token, search=None):
            raise httpx.ConnectError("name resolution failed")

        monkeypatch.setattr(GoogleDriveConnector, "list_files", fake_list_files)
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files", headers=auth_headers)

        assert resp.status_code == 502


class TestListDriveFiles:
    async def test_requires_connection(self, client, auth_headers):
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files", headers=auth_headers)
        assert resp.status_code == 400

    async def test_requires_authentication(self, client):
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files")
        assert resp.status_code in (401, 403)

    async def test_lists_files_from_the_connected_account(self, client, auth_headers, _test_db_connection, monkeypatch):
        await _connect_drive(client, auth_headers, _test_db_connection)

        async def fake_list_files(self, refresh_token, search=None):
            assert refresh_token == "fake-refresh-token"
            return [
                {"id": "file-1", "name": "media_plan.csv", "mimeType": "text/csv", "modifiedTime": "2026-01-01T00:00:00Z"},
                {"id": "file-2", "name": "Q1 Budget", "mimeType": "application/vnd.google-apps.spreadsheet"},
            ]

        monkeypatch.setattr(GoogleDriveConnector, "list_files", fake_list_files)

        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        files = resp.json()
        assert len(files) == 2
        assert files[0]["id"] == "file-1"
        assert files[0]["name"] == "media_plan.csv"
        assert files[1]["mimeType"] == "application/vnd.google-apps.spreadsheet"

    async def test_search_param_is_forwarded_to_the_connector(self, client, auth_headers, _test_db_connection, monkeypatch):
        await _connect_drive(client, auth_headers, _test_db_connection)
        seen = {}

        async def fake_list_files(self, refresh_token, search=None):
            seen["search"] = search
            return []

        monkeypatch.setattr(GoogleDriveConnector, "list_files", fake_list_files)

        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/files", params={"search": "media"}, headers=auth_headers)
        assert resp.status_code == 200
        assert seen["search"] == "media"


class TestImportFromDrive:
    async def test_requires_connection(self, client, auth_headers, project):
        resp = await client.post(
            f"/projects/{project['id']}/import/google-drive",
            json={"file_id": "abc", "name": "Drive Import", "kpi_name": "revenue"},
            headers=auth_headers,
        )
        assert resp.status_code == 400

    async def test_imports_a_dataset_from_a_drive_file(self, client, auth_headers, project, _test_db_connection, monkeypatch):
        await _connect_drive(client, auth_headers, _test_db_connection)

        async def fake_fetch_file_bytes(self, refresh_token, file_id):
            assert refresh_token == "fake-refresh-token"
            assert file_id == "file-1"
            return SAMPLE_CSV, "media_plan.csv"

        monkeypatch.setattr(GoogleDriveConnector, "fetch_file_bytes", fake_fetch_file_bytes)

        resp = await client.post(
            f"/projects/{project['id']}/import/google-drive",
            json={
                "file_id": "file-1",
                "name": "Drive Import Test",
                "file_type": "combined",
                "frequency": "weekly",
                "kpi_name": "revenue",
                "currency": "USD",
                "column_mapping": SAMPLE_MAPPING,
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["n_channels"] == 3
        assert body["raw_source"]["kind"] == "csv_upload"

    async def test_missing_column_mapping_for_combined_type_is_a_422_not_a_500(
        self, client, auth_headers, project, _test_db_connection, monkeypatch
    ):
        await _connect_drive(client, auth_headers, _test_db_connection)

        async def fake_fetch_file_bytes(self, refresh_token, file_id):
            return SAMPLE_CSV, "media_plan.csv"

        monkeypatch.setattr(GoogleDriveConnector, "fetch_file_bytes", fake_fetch_file_bytes)

        resp = await client.post(
            f"/projects/{project['id']}/import/google-drive",
            json={"file_id": "file-1", "name": "Drive Import Test", "kpi_name": "revenue"},
            headers=auth_headers,
        )
        assert resp.status_code == 422

    async def test_import_from_drive_is_scoped_to_project_owner(
        self, client, auth_headers, other_auth_headers, project, _test_db_connection, monkeypatch
    ):
        await _connect_drive(client, other_auth_headers, _test_db_connection)

        async def fake_fetch_file_bytes(self, refresh_token, file_id):
            return SAMPLE_CSV, "media_plan.csv"

        monkeypatch.setattr(GoogleDriveConnector, "fetch_file_bytes", fake_fetch_file_bytes)

        resp = await client.post(
            f"/projects/{project['id']}/import/google-drive",
            json={
                "file_id": "file-1", "name": "Drive Import Test", "file_type": "combined",
                "kpi_name": "revenue", "column_mapping": SAMPLE_MAPPING,
            },
            headers=other_auth_headers,
        )
        assert resp.status_code in (403, 404)
