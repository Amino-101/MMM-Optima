"""What the import modal shows the user before they choose a mapping.

Inspection describes the source and proposes nothing — which column is a
channel and which is a control is the user's decision, so the first test here
is that no role is suggested at all. The rest cover the part that *is*
inferred: a dtype, which is measured by parsing values, and the file-level
problems that would otherwise surface as a confusing import failure.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.data_management.csv_import_service import CsvParseError
from app.services.data_management.schema_inspection_service import SchemaInspectionService

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def service() -> SchemaInspectionService:
    return SchemaInspectionService()


class TestProposesNothing:
    """The mapping is selected, never inferred."""

    def test_no_role_is_suggested_for_any_column(self, service):
        preview = service.inspect(
            (REPO / "bruno" / "samples" / "combined_wide.csv").read_bytes()
        )
        body = preview.model_dump()
        assert "suggested_mapping" not in body
        assert "detected_frequency" not in body
        for column in body["columns"]:
            assert "suggested_role" not in column

    def test_it_reports_only_what_is_there(self, service):
        preview = service.inspect(b"date,spend\n2024-01-01,5\n")
        assert set(preview.model_dump()) == {
            "columns", "row_count", "sampled_rows", "warnings", "truncated",
        }

    def test_the_real_sample_file_is_described_not_interpreted(self, service):
        preview = service.inspect(
            (REPO / "sample-data" / "mmm_3years_6channels_weekly_bigquery.csv").read_bytes()
        )
        assert preview.row_count == 157
        assert [c.name for c in preview.columns][:2] == ["week_start_date", "tv_brand_spend"]
        # every numeric column is offered to the picker on equal terms; none is
        # marked as a channel, a control or the KPI
        assert {c.dtype for c in preview.columns} == {"date", "number"}


class TestColumnTyping:
    def test_dates_numbers_and_text_are_told_apart(self, service):
        preview = service.inspect(
            b"date,region,spend,note\n2024-01-01,US-East,100.5,hello\n"
            b"2024-01-08,US-West,120.25,world\n"
        )
        assert {c.name: c.dtype for c in preview.columns} == {
            "date": "date", "region": "text", "spend": "number", "note": "text",
        }

    def test_a_compact_date_is_a_date_not_a_number(self, service):
        # 20240101 parses as a float too; typing it as a number would offer a
        # date column as a spend channel.
        preview = service.inspect(b"d,v\n20240101,5\n20240108,6\n")
        assert {c.name: c.dtype for c in preview.columns}["d"] == "date"

    def test_an_all_blank_column_is_empty_and_unassigned(self, service):
        preview = service.inspect(b"date,spend,ghost\n2024-01-01,5,\n2024-01-08,6,\n")
        ghost = next(c for c in preview.columns if c.name == "ghost")
        assert ghost.dtype == "empty"
        assert ghost.notes == ["Every sampled row is blank."]

    def test_a_mostly_numeric_column_says_so_and_names_the_offenders(self, service):
        rows = b"".join(f"2024-01-{i:02d},{i}\n".encode() for i in range(1, 21))
        preview = service.inspect(b"date,spend\n" + rows + b"2024-02-01,oops\n")
        spend = next(c for c in preview.columns if c.name == "spend")
        assert spend.dtype == "number"
        assert "would fail on import" in " ".join(spend.notes)
        assert "oops" in " ".join(spend.notes)

    def test_the_original_header_is_preserved_for_display(self, service):
        preview = service.inspect(b"Week Start,TV_Spend\n2024-01-01,5\n")
        assert [(c.name, c.label) for c in preview.columns] == [
            ("week start", "Week Start"), ("tv_spend", "TV_Spend"),
        ]

    def test_placeholders_count_as_null_not_as_text(self, service):
        preview = service.inspect(b"date,spend\n2024-01-01,100\n2024-01-08,N/A\n")
        spend = next(c for c in preview.columns if c.name == "spend")
        assert spend.dtype == "number"
        assert spend.null_count == 1


class TestDateSpacing:
    """Reported so Frequency can be chosen well — never applied for the user."""

    def _dates(self, step_days: int, n: int = 8) -> bytes:
        from datetime import date, timedelta
        start = date(2024, 1, 1)
        rows = b"".join(
            f"{start + timedelta(days=i * step_days)},{i}\n".encode() for i in range(n)
        )
        return b"date,spend\n" + rows

    @pytest.mark.parametrize("step", [1, 7, 30])
    def test_the_gap_between_dates_is_reported(self, service, step):
        preview = service.inspect(self._dates(step))
        date_col = next(c for c in preview.columns if c.dtype == "date")
        assert f"{step} day" in " ".join(date_col.notes)

    def test_repeated_dates_from_a_geo_column_do_not_read_as_daily(self, service):
        # Without deduplication the gap between rows is 0 and a weekly file
        # would be described as daily.
        preview = service.inspect(
            b"date,region,spend\n"
            b"2024-01-01,E,1\n2024-01-01,W,1\n"
            b"2024-01-08,E,1\n2024-01-08,W,1\n"
            b"2024-01-15,E,1\n2024-01-15,W,1\n"
            b"2024-01-22,E,1\n2024-01-22,W,1\n"
        )
        date_col = next(c for c in preview.columns if c.dtype == "date")
        assert "7 days apart" in " ".join(date_col.notes)

    def test_too_few_dates_says_nothing_rather_than_guessing(self, service):
        preview = service.inspect(b"date,spend\n2024-01-01,1\n2024-01-08,2\n")
        date_col = next(c for c in preview.columns if c.dtype == "date")
        assert not any("apart" in n for n in date_col.notes)

    def test_it_is_still_only_an_observation(self, service):
        # No frequency is applied anywhere in the response.
        preview = service.inspect(self._dates(7))
        assert "detected_frequency" not in preview.model_dump()


class TestWarnings:
    def test_ambiguous_day_month_dates_are_flagged(self, service):
        # Every first component <= 12, so DD/MM and MM/DD both parse and the
        # reading silently shifts by months.
        preview = service.inspect(b"date,spend\n01/02/2024,1\n03/04/2024,2\n")
        assert any("MM/DD" in w for w in preview.warnings)

    def test_unambiguous_dates_are_not_flagged(self, service):
        preview = service.inspect(b"date,spend\n25/12/2024,1\n26/12/2024,2\n")
        assert not any("MM/DD" in w for w in preview.warnings)

    def test_epoch_seconds_are_called_out(self, service):
        # BigQuery serialises TIMESTAMP columns this way.
        preview = service.inspect(b"ts,spend\n1704067200,1\n1704672000,2\n")
        ts = next(c for c in preview.columns if c.name == "ts")
        assert any("Unix timestamp" in n for n in ts.notes)


class TestUnusableInput:
    @pytest.mark.parametrize(
        "content",
        [b"a,b\n", b"a,b\n1,2\n3,4,5\n", b"TV_Spend,tv_spend\n1,2\n"],
        ids=["header-only", "ragged", "colliding-headers"],
    )
    def test_bad_input_raises_a_parse_error_the_route_can_translate(self, service, content):
        with pytest.raises(CsvParseError):
            service.inspect(content)
