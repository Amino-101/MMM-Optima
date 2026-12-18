"""The CSV primitives every import path runs through.

Each case here is a defect that was live in production code and was found by
running the real parser, not by reading it. Two of them corrupted data without
raising anything at all, which is why they get tests rather than a comment.
"""

from __future__ import annotations

import pytest

from app.services.data_management.csv_import_service import (
    CsvImportService,
    CsvParseError,
    is_null_token,
    normalize_header,
    parse_date,
    parse_float,
    read_csv,
    read_csv_rows,
)

pytestmark = pytest.mark.unit


class TestReadCsv:
    def test_a_row_longer_than_the_header_is_an_error_not_a_crash(self):
        # DictReader parks surplus fields under the None key; reading them used
        # to raise AttributeError and escape as a 500.
        with pytest.raises(CsvParseError, match="Row 3 has more fields"):
            read_csv_rows(b"a,b\n1,2\n3,4,5\n")

    def test_headers_colliding_after_normalisation_are_refused(self):
        # The row dict is keyed by the lowercased name, so one of these would
        # silently shadow the other and a mapping could address the wrong data.
        with pytest.raises(CsvParseError, match="collide"):
            read_csv_rows(b"TV_Spend,tv_spend\n1,2\n")

    def test_utf16_is_refused_rather_than_decoded_to_mojibake(self):
        # latin-1 never raises, so without this guard Excel's "Unicode text"
        # export silently becomes one garbage column.
        with pytest.raises(CsvParseError, match="UTF-16"):
            read_csv_rows("a,b\n1,2\n".encode("utf-16"))

    def test_a_bom_is_stripped(self):
        rows = read_csv_rows(b"\xef\xbb\xbfDate,Rev\n2024-01-01,5\n")
        assert list(rows[0]) == ["date", "rev"]

    def test_latin1_still_decodes(self):
        rows = read_csv_rows("Dépense,Rev\n1,2\n".encode("latin-1"))
        assert "dépense" in rows[0]

    def test_header_only_files_are_refused(self):
        with pytest.raises(CsvParseError, match="no data rows"):
            read_csv_rows(b"a,b\n")

    def test_read_csv_returns_the_original_header_text(self):
        rows, header = read_csv(b"Week Start,TV_Spend\n2024-01-01,5\n")
        assert header == ["Week Start", "TV_Spend"]
        assert list(rows[0]) == ["week start", "tv_spend"]


class TestNormalizeHeader:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Date", "date"),
            ("  Date  ", "date"),
            ("Media Spend (USD)", "media spend (usd)"),  # inner spaces survive
            ("", ""),
        ],
    )
    def test_normalisation(self, raw, expected):
        assert normalize_header(raw) == expected


class TestParseFloat:
    """`float(x.replace(",", ""))` silently mangled European numbers."""

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("1234.56", 1234.56),
            ("1,234.56", 1234.56),      # US thousands
            ("1.234,56", 1234.56),      # was 1.23456 — silent corruption
            ("1234,56", 1234.56),       # was 123456.0 — silent corruption
            ("-1.234,56", -1234.56),
            ("0", 0.0),
        ],
    )
    def test_separators_are_resolved_not_stripped(self, raw, expected):
        assert parse_float(raw, "c") == pytest.approx(expected)

    def test_a_comma_that_means_nothing_recognisable_is_refused(self):
        # Refusing beats guessing: the alternative is a wrong number.
        with pytest.raises(CsvParseError, match="Ambiguous"):
            parse_float("1,23,4", "c")

    @pytest.mark.parametrize("raw", ["$1200", "12%", "oops", ""])
    def test_unparseable_values_name_the_column(self, raw):
        with pytest.raises(CsvParseError, match="tv_spend"):
            parse_float(raw, "tv_spend")

    def test_the_row_number_is_reported(self):
        with pytest.raises(CsvParseError, match=r"row 7"):
            parse_float("oops", "tv_spend", row=7)


class TestParseDate:
    @pytest.mark.parametrize(
        "raw,iso",
        [
            ("2024-01-02", "2024-01-02"),
            ("20240102", "2024-01-02"),            # was read as the number 20240102
            ("2024-01-02T00:00:00", "2024-01-02"),
            ("2024-01-02 00:00:00", "2024-01-02"),
            ("02.01.2024", "2024-01-02"),
            ("01/02/2024", "2024-01-02"),          # MM/DD is tried first
            ("2024/01/02", "2024-01-02"),
        ],
    )
    def test_supported_formats(self, raw, iso):
        assert parse_date(raw).date().isoformat() == iso

    def test_an_unparseable_date_lists_the_accepted_formats(self):
        with pytest.raises(CsvParseError, match="YYYY-MM-DD"):
            parse_date("not a date")


class TestNullTokens:
    @pytest.mark.parametrize("raw", ["", " ", "NA", "n/a", "NULL", "-", "None"])
    def test_placeholders_count_as_missing(self, raw):
        assert is_null_token(raw)

    @pytest.mark.parametrize("raw", ["0", "0.0", "x"])
    def test_real_values_do_not(self, raw):
        assert not is_null_token(raw)

    def test_a_placeholder_no_longer_aborts_a_whole_import(self):
        # A single literal "N/A" used to raise and kill the entire upload.
        service = CsvImportService()
        _, points, _, kpi = service.parse_combined_wide(
            b"date,tv_spend,revenue\n2024-01-01,100,1000\n2024-01-08,N/A,1100\n",
            {"date_col": "date", "kpi_col": "revenue",
             "media_cols": {"TV": {"spend": "tv_spend"}}},
        )
        assert len(points) == 1      # the N/A row is skipped, not fatal
        assert len(kpi) == 2         # ...and its KPI still counts


class TestParseErrorsCarryRowNumbers:
    def test_a_bad_value_reports_where_it_is(self):
        service = CsvImportService()
        with pytest.raises(CsvParseError, match=r"row 3"):
            service.parse_combined_wide(
                b"date,tv_spend\n2024-01-01,100\n2024-01-08,oops\n",
                {"date_col": "date", "media_cols": {"TV": {"spend": "tv_spend"}}},
            )
