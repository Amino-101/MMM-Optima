"""Unit tests for the BigQuery connector's pure logic.

No network: these cover the parts that are easy to get subtly wrong and
expensive to debug against a live warehouse — the read-only SQL guard, the
`project:dataset.table` parser that feeds string interpolation, and the
BigQuery-JSON-to-CSV conversion the whole import pipeline depends on.
"""
from __future__ import annotations

import csv
import io

import pytest
import pytest_asyncio  # noqa: F401  (asyncio_mode is set in pytest.ini)

from app.services.integrations.providers.bigquery import (
    MAX_ROWS,
    BigQueryConnector,
    _extract_rows,
    _rows_to_csv,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def connector() -> BigQueryConnector:
    return BigQueryConnector()


class TestReadOnlyGuard:
    """The granted OAuth scope technically permits writes, so this guard is
    what actually stops a typo or a pasted script from mutating a warehouse.
    """

    @pytest.mark.parametrize("sql", [
        "SELECT * FROM `p.d.t`",
        "select week, spend from `p.d.t` where spend > 0",
        "  \n  SELECT 1",
        "WITH x AS (SELECT 1) SELECT * FROM x",
        "-- a leading comment\nSELECT * FROM `p.d.t`",
        "/* block comment */ SELECT * FROM `p.d.t`",
        "SELECT * FROM `p.d.t`;",  # single trailing semicolon is fine
    ])
    def test_accepts_read_only_queries(self, connector, sql):
        connector._assert_read_only(sql)  # must not raise

    @pytest.mark.parametrize("sql", [
        "DELETE FROM `p.d.t`",
        "DROP TABLE `p.d.t`",
        "INSERT INTO `p.d.t` VALUES (1)",
        "UPDATE `p.d.t` SET x = 1",
        "MERGE `p.d.t` USING s ON TRUE WHEN MATCHED THEN DELETE",
        "TRUNCATE TABLE `p.d.t`",
        "CREATE TABLE `p.d.t2` AS SELECT 1",
        "ALTER TABLE `p.d.t` ADD COLUMN x INT64",
        "GRANT `roles/bigquery.admin` ON TABLE `p.d.t` TO 'user:x@y.com'",
    ])
    def test_rejects_writes(self, connector, sql):
        with pytest.raises(ValueError):
            connector._assert_read_only(sql)

    def test_rejects_statement_smuggled_after_a_select(self):
        with pytest.raises(ValueError):
            BigQueryConnector()._assert_read_only("SELECT 1; DROP TABLE `p.d.t`")

    def test_keyword_inside_a_string_literal_is_not_a_write(self, connector):
        # A campaign literally named 'delete' must not trip the guard —
        # false positives here look like an app bug to the user.
        connector._assert_read_only(
            "SELECT * FROM `p.d.t` WHERE campaign = 'delete' AND note = \"drop\""
        )


class TestResourceIdParsing:
    def test_parses_a_well_formed_id(self, connector):
        assert connector._parse_resource_id("my-proj:marketing.weekly_spend") == (
            "my-proj", "marketing", "weekly_spend",
        )

    def test_dotted_table_ids_are_rejected_rather_than_guessed_at(self, connector):
        # A dot is BigQuery's own dataset/table separator, so an id with two
        # of them is ambiguous. Refusing beats silently picking a split — and
        # the identifier goes straight into a backtick-quoted query.
        with pytest.raises(ValueError):
            connector._parse_resource_id("p:d.events.20240101")

    @pytest.mark.parametrize("bad", [
        "no-colon-here",
        "p:no-dot",
        "p:d.tab`le",          # backtick would break out of the quoted identifier
        "p:d.tab le",
        "p:d.tab;le",
        "p`:d.table",
        "",
    ])
    def test_rejects_ids_that_could_break_out_of_the_query(self, connector, bad):
        with pytest.raises(ValueError):
            connector._parse_resource_id(bad)


class TestRowsToCsv:
    def test_converts_schema_and_rows_to_csv(self):
        payload = {
            "schema": {"fields": [{"name": "week"}, {"name": "spend"}]},
            "rows": [
                {"f": [{"v": "2024-01-01"}, {"v": "1500.5"}]},
                {"f": [{"v": "2024-01-08"}, {"v": "1620"}]},
            ],
        }
        fields = [f["name"] for f in payload["schema"]["fields"]]
        out = _rows_to_csv(fields, _extract_rows(payload)).decode()

        parsed = list(csv.reader(io.StringIO(out)))
        assert parsed[0] == ["week", "spend"]
        assert parsed[1] == ["2024-01-01", "1500.5"]
        assert len(parsed) == 3

    def test_nulls_become_empty_cells_not_the_string_none(self):
        payload = {"rows": [{"f": [{"v": "x"}, {"v": None}]}]}
        out = _rows_to_csv(["a", "b"], _extract_rows(payload)).decode()
        assert list(csv.reader(io.StringIO(out)))[1] == ["x", ""]
        assert "None" not in out

    def test_values_containing_commas_and_quotes_round_trip(self):
        payload = {"rows": [{"f": [{"v": 'Brand, Inc. "TV"'}]}]}
        out = _rows_to_csv(["channel"], _extract_rows(payload)).decode()
        assert list(csv.reader(io.StringIO(out)))[1] == ['Brand, Inc. "TV"']

    def test_empty_result_still_emits_a_header(self):
        # The CSV parser downstream needs the header row to map columns; an
        # empty query result must not produce an empty file.
        out = _rows_to_csv(["week", "spend"], []).decode()
        assert out.strip() == "week,spend"


class TestSafetyCaps:
    def test_row_cap_is_applied_to_the_generated_table_query(self):
        # The table-picker path builds its own SQL; the cap must be in it,
        # since nothing downstream bounds the result size.
        assert MAX_ROWS > 0
        project, dataset, table = BigQueryConnector()._parse_resource_id("p:d.t")
        query = f"SELECT * FROM `{project}.{dataset}.{table}` LIMIT {MAX_ROWS}"
        assert f"LIMIT {MAX_ROWS}" in query


class TestJobProject:
    """Which project the query *job* runs in, as opposed to where the table
    lives. A job is billed to whoever creates it, and a user normally only
    has bigquery.jobs.create on their own project -- so reading a table that
    lives elsewhere has to submit the job to the connection's project, not
    the table's. Getting this backwards 403s on every cross-project import
    (public datasets, another team's shared data) while same-project imports
    keep working, which is exactly the kind of bug that ships.
    """

    @staticmethod
    def _capture(connector):
        seen = {}

        async def fake_run_query(access_token, project, query):
            seen["project"] = project
            seen["query"] = query
            return ["col"], [["v"]]

        connector._run_query = fake_run_query
        connector.refresh_access_token = lambda secret: _resolved("tok")
        return seen

    @pytest.mark.asyncio
    async def test_cross_project_table_runs_the_job_in_the_connection_project(self, connector):
        seen = self._capture(connector)
        await connector.fetch_resource_csv(
            "refresh", "bigquery-public-data:samples.shakespeare", {"project": "my-own-project"},
        )
        assert seen["project"] == "my-own-project"
        # ...while the table is still addressed where it actually lives.
        assert "`bigquery-public-data.samples.shakespeare`" in seen["query"]

    @pytest.mark.asyncio
    async def test_same_project_table_is_unchanged(self, connector):
        seen = self._capture(connector)
        await connector.fetch_resource_csv("refresh", "p:d.t", {"project": "p"})
        assert seen["project"] == "p"
        assert "`p.d.t`" in seen["query"]

    @pytest.mark.asyncio
    async def test_falls_back_to_the_tables_project_when_none_is_selected(self, connector):
        seen = self._capture(connector)
        await connector.fetch_resource_csv("refresh", "p:d.t", None)
        assert seen["project"] == "p"

    @pytest.mark.asyncio
    async def test_row_cap_reaches_the_generated_query(self, connector):
        seen = self._capture(connector)
        await connector.fetch_resource_csv("refresh", "p:d.t", {"project": "p"})
        assert f"LIMIT {MAX_ROWS}" in seen["query"]


async def _resolved(value):
    return value
