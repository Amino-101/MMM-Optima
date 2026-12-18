"""The inspect endpoints, and the import checks that depend on them.

Two things are being guarded here. First, that inspection reaches the same
bytes the importer would parse — an upload and a provider fetch must describe
the source identically, or the picker shows one thing and the import does
another. Second, that a mapping which does not match the source is now an
error: it used to import nothing and return 201.

This file also carries the suite's first multipart CSV import tests. Until now
every dataset test went through the dummy generator, so the upload path had no
coverage at all.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.services.integrations.providers.bigquery import BigQueryConnector
from app.services.integrations.token_encryption import encrypt_token

pytestmark = pytest.mark.integration

BIGQUERY = "google_bigquery"

SAMPLE_CSV = (
    b"Date,Region,TV_Spend,Meta_Spend,Revenue,PriceIdx\n"
    b"2024-01-01,US-East,52000,40000,1250000,1.02\n"
    b"2024-01-08,US-East,54000,42000,1290000,1.01\n"
    b"2024-01-15,US-East,55000,44000,1310000,1.03\n"
    b"2024-01-22,US-East,51000,39000,1240000,1.00\n"
)

GOOD_MAPPING = {
    "date_col": "date",
    "geo_col": "region",
    "kpi_col": "revenue",
    "media_cols": {"TV": {"spend": "tv_spend"}, "Meta": {"spend": "meta_spend"}},
    "control_cols": {"price_index": {"col": "priceidx", "category": "price"}},
}


def upload(csv: bytes = SAMPLE_CSV, filename: str = "weekly.csv") -> dict:
    return {"file": (filename, csv, "text/csv")}


async def _connect_bigquery(client, auth_headers, db) -> str:
    me = await client.get("/auth/me", headers=auth_headers)
    user_id = me.json()["id"]
    await db["integration_connections"].insert_one({
        "user_id": user_id,
        "provider": BIGQUERY,
        "encrypted_secret": encrypt_token("fake-refresh-token"),
        "display_metadata": {"account_email": "t@example.com", "project_id": "proj-a"},
        "created_at": datetime.now(timezone.utc),
    })
    return user_id


class TestInspectUpload:
    async def test_reports_the_columns_and_proposes_no_mapping(
        self, client, auth_headers,
    ):
        resp = await client.post(
            "/datasets/inspect", files=upload(), headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()

        assert body["row_count"] == 4
        # Describes the source, decides nothing about it.
        assert "suggested_mapping" not in body
        assert "detected_frequency" not in body
        assert all("suggested_role" not in c for c in body["columns"])

        by_name = {c["name"]: c for c in body["columns"]}
        assert by_name["date"]["dtype"] == "date"
        assert by_name["region"]["dtype"] == "text"
        assert by_name["tv_spend"]["dtype"] == "number"
        assert by_name["tv_spend"]["sample_values"][0] == "52000"

        # The original header is preserved for display; the normalised name is
        # what a mapping addresses.
        assert by_name["tv_spend"]["label"] == "TV_Spend"


    async def test_the_columns_it_reports_are_the_ones_import_accepts(
        self, client, auth_headers, project,
    ):
        """The contract between the two endpoints.

        Inspection is only useful if a mapping built from the names it returns
        imports without translation — if the two normalised differently, every
        mapping the picker produced would be rejected.
        """
        resp = await client.post(
            "/datasets/inspect", files=upload(), headers=auth_headers,
        )
        names = [c["name"] for c in resp.json()["columns"]]
        assert names == ["date", "region", "tv_spend", "meta_spend", "revenue", "priceidx"]

        built = {
            "date_col": names[0],
            "geo_col": names[1],
            "kpi_col": names[4],
            "media_cols": {"TV": {"spend": names[2]}, "Meta": {"spend": names[3]}},
            "control_cols": {"price": {"col": names[5], "category": "price"}},
        }
        resp = await client.post(
            f"/projects/{project['id']}/import",
            files=upload(),
            data={
                "name": "Built from inspect", "file_type": "combined",
                "kpi_name": "revenue", "column_mapping": json.dumps(built),
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["n_channels"] == 2


    async def test_a_non_csv_upload_is_refused(self, client, auth_headers):
        resp = await client.post(
            "/datasets/inspect",
            files={"file": ("book.xlsx", b"PK\x03\x04", "application/vnd.ms-excel")},
            headers=auth_headers,
        )
        assert resp.status_code == 415

    async def test_unusable_csv_is_a_422_not_a_500(self, client, auth_headers):
        # A row longer than its header used to raise AttributeError deep in the
        # reader and escape as a 500.
        resp = await client.post(
            "/datasets/inspect",
            files=upload(b"a,b\n1,2\n3,4,5\n"),
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "unquoted comma" in resp.json()["detail"]

    async def test_requires_authentication(self, client):
        # 403 rather than 401: HTTPBearer rejects a missing credential that way,
        # which is what every other endpoint in the app does too.
        resp = await client.post("/datasets/inspect", files=upload())
        assert resp.status_code == 403


class TestInspectProvider:
    async def test_describes_a_bigquery_table_without_importing_it(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        seen: dict = {}

        async def fake_fetch(self, secret, resource_id, options=None):
            seen.update(options or {})
            seen["resource_id"] = resource_id
            return SAMPLE_CSV, "weekly.csv"

        await _connect_bigquery(client, auth_headers, _test_db_connection)
        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/integrations/{BIGQUERY}/inspect",
            json={"resource_id": "proj-a:marketing.weekly"},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert [c["name"] for c in resp.json()["columns"]][0] == "date"

        # The stored default project must reach the connector, and a preview
        # must ask for a bounded number of rows rather than the whole table.
        assert seen["project"] == "proj-a"
        assert seen["preview_rows"] > 0
        assert seen["resource_id"] == "proj-a:marketing.weekly"

    async def test_upload_and_provider_describe_a_source_identically(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        async def fake_fetch(self, secret, resource_id, options=None):
            return SAMPLE_CSV, "weekly.csv"

        await _connect_bigquery(client, auth_headers, _test_db_connection)
        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        via_upload = await client.post(
            "/datasets/inspect", files=upload(), headers=auth_headers,
        )
        via_provider = await client.post(
            f"/integrations/{BIGQUERY}/inspect", json={"resource_id": "x:y.z"},
            headers=auth_headers,
        )
        assert via_upload.json() == via_provider.json()

    async def test_sql_is_passed_through_to_the_connector(
        self, client, auth_headers, _test_db_connection, monkeypatch,
    ):
        seen: dict = {}

        async def fake_fetch(self, secret, resource_id, options=None):
            seen.update(options or {})
            return SAMPLE_CSV, "query.csv"

        await _connect_bigquery(client, auth_headers, _test_db_connection)
        monkeypatch.setattr(BigQueryConnector, "fetch_resource_csv", fake_fetch)

        resp = await client.post(
            f"/integrations/{BIGQUERY}/inspect",
            json={"resource_id": "", "options": {"sql": "SELECT 1"}},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert seen["sql"] == "SELECT 1"

    async def test_an_unconnected_provider_says_so(self, client, auth_headers):
        resp = await client.post(
            f"/integrations/{BIGQUERY}/inspect", json={"resource_id": "x"},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "connect" in resp.json()["detail"].lower()

    async def test_a_provider_that_cannot_browse_is_rejected(self, client, auth_headers):
        resp = await client.post(
            "/integrations/nonexistent/inspect", json={"resource_id": "x"},
            headers=auth_headers,
        )
        assert resp.status_code == 404


class TestImportMappingValidation:
    """A mapping that does not match the source used to import nothing and
    still return 201."""

    async def _import(self, client, auth_headers, project, mapping, csv=SAMPLE_CSV):
        return await client.post(
            f"/projects/{project['id']}/import",
            files=upload(csv),
            data={
                "name": "Mapping test", "file_type": "combined",
                "kpi_name": "revenue", "column_mapping": json.dumps(mapping),
            },
            headers=auth_headers,
        )

    async def test_a_valid_mapping_imports(self, client, auth_headers, project):
        resp = await self._import(client, auth_headers, project, GOOD_MAPPING)
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["n_channels"] == 2
        assert body["geos"] == ["US-East"]

    async def test_a_typod_channel_column_is_refused_and_named(
        self, client, auth_headers, project,
    ):
        broken = {**GOOD_MAPPING, "media_cols": {"TV": {"spend": "tv_spnd"}}}
        resp = await self._import(client, auth_headers, project, broken)
        assert resp.status_code == 422, resp.text
        detail = resp.json()["detail"]
        assert "tv_spnd" in detail and "tv_spend" in detail

    async def test_a_typod_kpi_column_is_refused(self, client, auth_headers, project):
        broken = {**GOOD_MAPPING, "kpi_col": "revenu"}
        resp = await self._import(client, auth_headers, project, broken)
        assert resp.status_code == 422
        assert "revenu" in resp.json()["detail"]

    async def test_a_mapping_with_no_channels_is_refused(
        self, client, auth_headers, project,
    ):
        resp = await self._import(
            client, auth_headers, project, {**GOOD_MAPPING, "media_cols": {}},
        )
        assert resp.status_code == 422
        assert "media channel" in resp.json()["detail"]

    async def test_one_column_cannot_be_a_channel_and_a_control(
        self, client, auth_headers, project,
    ):
        broken = {
            **GOOD_MAPPING,
            "control_cols": {"dup": {"col": "tv_spend", "category": "price"}},
        }
        resp = await self._import(client, auth_headers, project, broken)
        assert resp.status_code == 422
        assert "one role" in resp.json()["detail"]

    async def test_uppercase_mapping_keys_now_work(self, client, auth_headers, project):
        # The route's own documented example used "Date" and silently failed.
        upper = {
            "date_col": "Date", "geo_col": "Region", "kpi_col": "Revenue",
            "media_cols": {"TV": {"spend": "TV_Spend"}},
            "control_cols": {},
        }
        resp = await self._import(client, auth_headers, project, upper)
        assert resp.status_code == 201, resp.text
        assert resp.json()["n_channels"] == 1

    async def test_a_hand_written_multi_metric_mapping_imports_as_one_channel(
        self, client, auth_headers, project,
    ):
        """The case the JSON escape hatch exists for.

        The column pickers are one-column-one-channel by design, so a channel
        carrying both spend and impressions is only reachable by writing the
        mapping out. That has always been supported by the parser; this proves
        the validated path did not quietly drop it.
        """
        csv = (
            b"Date,TV_Spend,TV_Impressions,Revenue\n"
            b"2024-01-01,52000,4333333,1250000\n"
            b"2024-01-08,54000,4500000,1290000\n"
        )
        mapping = {
            "date_col": "date",
            "kpi_col": "revenue",
            "media_cols": {
                "TV": {"spend": "tv_spend", "impressions": "tv_impressions"},
            },
            "control_cols": {},
        }
        resp = await self._import(client, auth_headers, project, mapping, csv)
        assert resp.status_code == 201, resp.text
        assert resp.json()["n_channels"] == 1     # one channel, not two

        channels = await client.get(
            f"/datasets/{resp.json()['id']}/channels", headers=auth_headers,
        )
        tv = channels.json()[0]
        assert tv["name"] == "TV"
        assert sorted(tv["metric_types"]) == ["impressions", "spend"]

    async def test_the_deprecated_query_parameter_still_works(
        self, client, auth_headers, project,
    ):
        # Bruno and any saved client still send the mapping this way.
        resp = await client.post(
            f"/projects/{project['id']}/import",
            files=upload(),
            data={"name": "Legacy", "file_type": "combined", "kpi_name": "revenue"},
            params={"column_mapping": json.dumps(GOOD_MAPPING)},
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["n_channels"] == 2
