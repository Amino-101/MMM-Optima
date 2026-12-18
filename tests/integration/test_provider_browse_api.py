"""Integration tests for the provider-agnostic browse/import endpoints.

These exercise the abstraction itself rather than any one provider: the same
two routes serve Google Drive (files) and BigQuery (tables), and adding a
third provider should need no new route, controller or test scaffolding.

BigQuery's HTTP calls to Google are monkeypatched at the class level — same
"skip the real network" approach the Drive tests use.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from app.services.integrations.base import RemoteResource
from app.services.integrations.providers.bigquery import BigQueryConnector
from app.services.integrations.providers.google_drive import GoogleDriveConnector
from app.services.integrations.token_encryption import encrypt_token

pytestmark = pytest.mark.integration

GOOGLE_DRIVE = "google_drive"
BIGQUERY = "google_bigquery"
S3 = "aws_s3"

SAMPLE_CSV = (
    b"Date,Region,TV_Spend,Meta_Spend,Revenue\n"
    b"2024-01-01,US-East,52000,40000,1250000\n"
    b"2024-01-08,US-East,54000,42000,1290000\n"
    b"2024-01-15,US-East,55000,44000,1310000\n"
)
SAMPLE_MAPPING = {
    "date_col": "date",
    "geo_col": "region",
    "kpi_col": "revenue",
    "media_cols": {"TV": {"spend": "tv_spend"}, "Meta": {"spend": "meta_spend"}},
}


async def _connect(client, auth_headers, db, provider: str, metadata: dict | None = None) -> str:
    me = await client.get("/auth/me", headers=auth_headers)
    user_id = me.json()["id"]
    await db["integration_connections"].insert_one({
        "user_id": user_id,
        "provider": provider,
        "encrypted_secret": encrypt_token("fake-refresh-token"),
        "display_metadata": metadata or {"account_email": "test.user@gmail.com"},
        "created_at": datetime.now(timezone.utc),
    })
    return user_id


BQ_METADATA = {
    "account_email": "test.user@gmail.com",
    "projects": [{"id": "proj-a", "name": "Project A"}],
    "project_id": "proj-a",
}


class TestCatalogAdvertisesCapabilities:
    async def test_both_google_providers_are_registered_and_browsable(self, client, auth_headers):
        resp = await client.get("/integrations", headers=auth_headers)
        assert resp.status_code == 200
        by_provider = {i["provider"]: i for i in resp.json()}

        assert {GOOGLE_DRIVE, BIGQUERY} <= set(by_provider)
        assert by_provider[GOOGLE_DRIVE]["browsable"] is True
        assert by_provider[BIGQUERY]["browsable"] is True

    async def test_resource_noun_distinguishes_files_from_tables(self, client, auth_headers):
        """The import UI renders its copy from this rather than hardcoding
        provider names, so it has to be right per provider."""
        resp = await client.get("/integrations", headers=auth_headers)
        by_provider = {i["provider"]: i for i in resp.json()}
        assert by_provider[GOOGLE_DRIVE]["resource_noun"] == "file"
        assert by_provider[BIGQUERY]["resource_noun"] == "table"

    async def test_sql_support_is_declared_not_inferred(self, client, auth_headers):
        """The UI shows its SQL tab from this flag. It's a real capability —
        a provider could list tables and still not accept a raw query — so it
        must not be guessed at from resource_noun."""
        resp = await client.get("/integrations", headers=auth_headers)
        by_provider = {i["provider"]: i for i in resp.json()}
        assert by_provider[BIGQUERY]["supports_sql"] is True
        assert by_provider[GOOGLE_DRIVE]["supports_sql"] is False


class TestCredentialProviderReachesTheGenericRoutes:
    """Amazon S3 is credential-based, not OAuth. The point of splitting the
    auth shape (OAuth/Credential) from the browse shape (BrowsableConnector)
    is that it still reaches the same listing and import routes -- so these
    assert the generic surface treats it identically, with no S3-specific
    route, controller or frontend code anywhere."""

    async def test_s3_is_browsable_but_not_oauth(self, client, auth_headers):
        resp = await client.get("/integrations", headers=auth_headers)
        s3 = {i["provider"]: i for i in resp.json()}[S3]
        assert s3["auth_type"] == "credentials"
        assert s3["browsable"] is True
        assert s3["supports_sql"] is False
        assert s3["resource_noun"] == "file"

    async def test_catalog_ships_the_form_the_ui_renders(self, client, auth_headers):
        """The Settings modal builds its inputs from these -- the fields are
        data, not frontend code, which is why a new credential provider needs
        no UI change."""
        resp = await client.get("/integrations", headers=auth_headers)
        s3 = {i["provider"]: i for i in resp.json()}[S3]
        fields = {f["name"]: f for f in s3["credential_fields"]}
        assert {"access_key_id", "secret_access_key", "bucket", "region"} <= set(fields)
        assert fields["secret_access_key"]["type"] == "password"
        assert fields["prefix"]["required"] is False

    async def test_every_field_ships_guidance_for_the_form(self, client, auth_headers):
        """A credential form asks for values the user can only get from
        another system's console, and the frontend renders these generically
        -- it cannot know what a valid AWS region looks like. So the guidance
        has to travel with the field definition."""
        resp = await client.get("/integrations", headers=auth_headers)
        s3 = {i["provider"]: i for i in resp.json()}[S3]
        for field in s3["credential_fields"]:
            assert field["placeholder"], f"{field['name']} has no example value"
            assert field["help"], f"{field['name']} has no help text"

    async def test_region_field_shows_a_real_region_as_its_example(self, client, auth_headers):
        # The most typo-prone input in the whole flow: free text, and a wrong
        # value fails at signing time rather than in the form.
        resp = await client.get("/integrations", headers=auth_headers)
        s3 = {i["provider"]: i for i in resp.json()}[S3]
        region = next(f for f in s3["credential_fields"] if f["name"] == "region")
        assert region["placeholder"].count("-") >= 2  # e.g. eu-west-1

    async def test_oauth_providers_ship_no_credential_form(self, client, auth_headers):
        resp = await client.get("/integrations", headers=auth_headers)
        by_provider = {i["provider"]: i for i in resp.json()}
        assert by_provider[BIGQUERY]["credential_fields"] is None

    async def test_starting_an_oauth_flow_on_s3_is_refused_with_directions(
        self, client, auth_headers,
    ):
        resp = await client.get(f"/integrations/{S3}/connect", headers=auth_headers)
        assert resp.status_code == 400
        assert "credentials" in resp.json()["detail"]

    async def test_listing_before_connecting_names_the_provider(self, client, auth_headers):
        resp = await client.get(f"/integrations/{S3}/resources", headers=auth_headers)
        assert resp.status_code == 400
        assert "Amazon S3" in resp.json()["detail"]


class TestGenericListing:
    async def test_requires_authentication(self, client):
        resp = await client.get(f"/integrations/{BIGQUERY}/resources")
        assert resp.status_code in (401, 403)

    async def test_unknown_provider_404s(self, client, auth_headers):
        resp = await client.get("/integrations/not_a_provider/resources", headers=auth_headers)
        assert resp.status_code == 404

    async def test_not_connected_is_a_400_naming_the_provider(self, client, auth_headers):
        resp = await client.get(f"/integrations/{BIGQUERY}/resources", headers=auth_headers)
        assert resp.status_code == 400
        assert "BigQuery" in resp.json()["detail"]

    async def test_lists_drive_files_through_the_generic_route(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect(client, auth_headers, _test_db_connection, GOOGLE_DRIVE)

        async def fake_list_files(self, refresh_token, search=None):
            return [{
                "id": "file-1", "name": "media.csv", "mimeType": "text/csv",
                "modifiedTime": "2024-05-01T00:00:00Z", "size": "2048",
            }]

        monkeypatch.setattr(GoogleDriveConnector, "list_files", fake_list_files)
        resp = await client.get(f"/integrations/{GOOGLE_DRIVE}/resources", headers=auth_headers)

        assert resp.status_code == 200, resp.text
        [item] = resp.json()
        assert item["id"] == "file-1"
        assert item["name"] == "media.csv"
        assert item["kind"] == "file"
        # Drive is flat — a null group tells the UI not to render a header.
        assert item["group"] is None

    async def test_lists_bigquery_tables_grouped_by_dataset(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)

        async def fake_list_resources(self, secret, search=None, options=None):
            # The stored default project must reach the connector without the
            # client having to send it.
            assert (options or {}).get("project") == "proj-a"
            return [
                RemoteResource(id="proj-a:marketing.weekly", name="weekly",
                               kind="table", group="marketing"),
                RemoteResource(id="proj-a:marketing.revenue_v", name="revenue_v",
                               kind="view", group="marketing"),
            ]

        monkeypatch.setattr(BigQueryConnector, "list_resources", fake_list_resources)
        resp = await client.get(f"/integrations/{BIGQUERY}/resources", headers=auth_headers)

        assert resp.status_code == 200, resp.text
        items = resp.json()
        assert [i["name"] for i in items] == ["weekly", "revenue_v"]
        assert {i["group"] for i in items} == {"marketing"}
        assert items[1]["kind"] == "view"

    async def test_explicit_project_overrides_the_stored_default(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)
        seen: dict = {}

        async def fake_list_resources(self, secret, search=None, options=None):
            seen.update(options or {})
            return []

        monkeypatch.setattr(BigQueryConnector, "list_resources", fake_list_resources)
        await client.get(
            f"/integrations/{BIGQUERY}/resources",
            params={"project": "proj-b"}, headers=auth_headers,
        )
        assert seen.get("project") == "proj-b"

    async def test_connections_are_scoped_per_user(
        self, client, auth_headers, other_auth_headers, _test_db_connection, monkeypatch,
    ):
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)

        async def fake_list_resources(self, secret, search=None, options=None):
            return []

        monkeypatch.setattr(BigQueryConnector, "list_resources", fake_list_resources)
        resp = await client.get(f"/integrations/{BIGQUERY}/resources", headers=other_auth_headers)
        assert resp.status_code == 400  # the other user hasn't connected it


class TestGenericImport:
    async def test_imports_a_dataset_from_bigquery(
        self, client, auth_headers, project, _test_db_connection, monkeypatch,
    ):
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)

        async def fake_fetch(self, secret, resource_id, options=None):
            assert resource_id == "proj-a:marketing.weekly"
            assert (options or {}).get("project") == "proj-a"
            return SAMPLE_CSV, "weekly.csv"

        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/projects/{project['id']}/import/provider/{BIGQUERY}",
            json={
                "resource_id": "proj-a:marketing.weekly",
                "name": "BQ Import",
                "file_type": "combined",
                "kpi_name": "revenue",
                "column_mapping": SAMPLE_MAPPING,
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["name"] == "BQ Import"

    async def test_sql_mode_sends_the_query_through_options(
        self, client, auth_headers, project, _test_db_connection, monkeypatch,
    ):
        """SQL mode has no resource to point at — the query in `options` is
        the whole instruction, so an empty resource_id must be accepted."""
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)
        captured: dict = {}

        async def fake_fetch(self, secret, resource_id, options=None):
            captured["resource_id"] = resource_id
            captured["options"] = options or {}
            return SAMPLE_CSV, "query.csv"

        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/projects/{project['id']}/import/provider/{BIGQUERY}",
            json={
                "resource_id": "",
                "name": "SQL Import",
                "kpi_name": "revenue",
                "column_mapping": SAMPLE_MAPPING,
                "options": {"sql": "SELECT * FROM `proj-a.marketing.weekly`"},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        assert captured["resource_id"] == ""
        assert captured["options"]["sql"].startswith("SELECT")
        assert captured["options"]["project"] == "proj-a"

    async def test_rejected_sql_surfaces_as_422_with_the_reason(
        self, client, auth_headers, project, _test_db_connection, monkeypatch,
    ):
        """The connector raises ValueError for a non-SELECT; that must reach
        the user as a 422 explaining why, not a 500."""
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)

        async def fake_fetch(self, secret, resource_id, options=None):
            raise ValueError("Only SELECT (or WITH ... SELECT) queries are allowed.")

        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/projects/{project['id']}/import/provider/{BIGQUERY}",
            json={
                "resource_id": "",
                "name": "Bad SQL",
                "kpi_name": "revenue",
                "options": {"sql": "DROP TABLE `proj-a.marketing.weekly`"},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "SELECT" in resp.json()["detail"]

    async def test_bigquery_bad_sql_400_becomes_422_with_googles_message(
        self, client, auth_headers, project, _test_db_connection, monkeypatch,
    ):
        """BigQuery reports a syntax error as a 400; its message names the
        line and column, which is far more useful than a generic wrapper."""
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)

        async def fake_fetch(self, secret, resource_id, options=None):
            raise httpx.HTTPStatusError(
                "400", request=httpx.Request("POST", "https://bigquery.googleapis.com/x"),
                response=httpx.Response(400, json={
                    "error": {"message": "Syntax error: Unexpected end of script at [1:20]"}
                }),
            )

        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/projects/{project['id']}/import/provider/{BIGQUERY}",
            json={"resource_id": "", "name": "Bad", "kpi_name": "revenue",
                  "options": {"sql": "SELECT * FROM"}},
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "[1:20]" in resp.json()["detail"]

    async def test_import_is_scoped_to_the_project_owner(
        self, client, auth_headers, other_auth_headers, project, _test_db_connection, monkeypatch,
    ):
        await _connect(client, auth_headers, _test_db_connection, BIGQUERY, BQ_METADATA)
        # The *other* user also has BigQuery connected, so this asserts
        # project ownership specifically, not just "has a connection".
        me = await client.get("/auth/me", headers=other_auth_headers)
        await _test_db_connection["integration_connections"].insert_one({
            "user_id": me.json()["id"], "provider": BIGQUERY,
            "encrypted_secret": encrypt_token("other-token"),
            "display_metadata": BQ_METADATA,
            "created_at": datetime.now(timezone.utc),
        })

        async def fake_fetch(self, secret, resource_id, options=None):
            return SAMPLE_CSV, "weekly.csv"

        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/projects/{project['id']}/import/provider/{BIGQUERY}",
            json={"resource_id": "proj-a:marketing.weekly", "name": "Nope",
                  "kpi_name": "revenue", "column_mapping": SAMPLE_MAPPING},
            headers=other_auth_headers,
        )
        assert resp.status_code in (403, 404)

    async def test_non_browsable_provider_is_rejected_clearly(
        self, client, auth_headers, project, monkeypatch,
    ):
        """Guards the abstraction: a provider that only supports connect/
        disconnect must 400 here, not blow up on a missing method."""
        from app.services.integrations import PROVIDERS
        from app.services.integrations.base import ConnectionAuthType, CredentialConnector

        class DummyConnector(CredentialConnector):
            provider = "dummy_provider"
            display_name = "Dummy"
            auth_type = ConnectionAuthType.CREDENTIALS

            @property
            def credential_fields(self):
                return []

            async def validate_and_connect(self, fields):  # pragma: no cover
                raise NotImplementedError

        monkeypatch.setitem(PROVIDERS, "dummy_provider", DummyConnector())
        resp = await client.get("/integrations/dummy_provider/resources", headers=auth_headers)

        assert resp.status_code == 400
        assert "browsing" in resp.json()["detail"].lower()
