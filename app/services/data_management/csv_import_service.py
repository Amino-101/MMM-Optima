"""Parse CSV uploads into canonical MMM data structures.

Two supported formats
---------------------
media (long)
    Columns: date, [geo], channel, metric_type, value
    One row per observation. Produces channels + data_points.

combined (wide)
    Columns described by a column_mapping dict.
    One row per (date, geo). Produces channels + data_points + controls + kpi_points.
"""

from __future__ import annotations

import codecs
import csv
import io
import math
from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from app.models.data_management.columns import normalize_header
from app.models.data_management.enums import ControlCategory, MetricType
from app.services.common.base import BaseService


class CsvParseError(ValueError):
    """Raised when the CSV content cannot be understood."""


# --------------------------------------------------------------------------- #
# Header, date and number handling.                                            #
#                                                                              #
# These live at module scope, not on the service, because three callers need    #
# the *same* rules: the parser below, the schema inspector that shows a user    #
# their columns, and the ColumnMapping validator. Three private copies would    #
# drift, and a mapping normalised differently from the header it addresses      #
# silently reads the wrong column.                                              #
# --------------------------------------------------------------------------- #

#: Tried in order. `%m/%d/%Y` precedes `%d/%m/%Y`, so `03/04/2024` is March 4 --
#: `looks_ambiguous()` exists so a caller can warn rather than silently shift
#: eleven months of dates.
DATE_FORMATS: Tuple[str, ...] = (
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y%m%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d.%m.%Y",
)

#: Values that mean "no observation". A literal NA used to abort a whole import.
NULL_TOKENS = frozenset({"", "-", "na", "n/a", "nan", "null", "none", "#n/a"})

_THOUSANDS_THEN_DECIMAL = re.compile(r"^-?\d{1,3}(\.\d{3})+,\d+$")   # 1.234,56
_COMMA_DECIMAL = re.compile(r"^-?\d+,\d{1,2}$")                       # 1234,56
_THOUSANDS_COMMA = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")        # 1,234.56


def is_null_token(raw: Any) -> bool:
    return str(raw).strip().lower() in NULL_TOKENS if raw is not None else True


def read_csv_rows(content: bytes) -> List[Dict[str, str]]:
    """Decode and normalise a CSV into lowercase-keyed row dicts."""
    return read_csv(content)[0]


def read_header(content: bytes) -> List[str]:
    """Just the header row, exactly as written.

    Cheap enough to call before parsing so a mapping can be checked against the
    real columns without reading the whole file twice.
    """
    reader = csv.reader(io.StringIO(decode_csv(content)))
    try:
        fieldnames = next(reader)
    except StopIteration:
        raise CsvParseError("The file is empty.") from None
    duplicates = _duplicate_headers(fieldnames)
    if duplicates:
        raise CsvParseError(
            "These column names collide once normalised, so one would silently "
            f"shadow the other: {duplicates}. Rename them and re-upload."
        )
    return fieldnames


def read_csv(content: bytes) -> Tuple[List[Dict[str, str]], List[str]]:
    """Rows keyed by normalised name, plus the header exactly as written.

    The inspector needs both: a mapping addresses a column by its normalised
    name, but showing the user `media spend (usd)` when their file says
    `Media Spend (USD)` looks like the app mangled their data.
    """
    fieldnames = read_header(content)
    reader = csv.DictReader(io.StringIO(decode_csv(content)))
    rows: List[Dict[str, str]] = []
    for i, row in enumerate(reader, start=2):  # 1 is the header
        # DictReader parks surplus fields under the None key (restkey). Reading
        # them as a column crashes; a row longer than its header is a real
        # error -- almost always an unquoted comma inside a value.
        if None in row:
            raise CsvParseError(
                f"Row {i} has more fields than the header ({len(fieldnames)}). "
                "A value probably contains an unquoted comma."
            )
        rows.append({
            normalize_header(k): (v or "").strip() for k, v in row.items()
        })

    if not rows:
        raise CsvParseError("CSV has no data rows (empty or header-only).")
    return rows, [f for f in fieldnames if f is not None]


def decode_csv(content: bytes) -> str:
    """Bytes to text, refusing encodings that would decode to mojibake.

    `latin-1` never raises, so without the UTF-16 guard an Excel "Unicode text"
    export decodes to NUL-riddled nonsense and surfaces as one garbage column.
    """
    if content[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        raise CsvParseError(
            "This looks like a UTF-16 file (Excel's 'Unicode text' export). "
            "Re-save it as CSV UTF-8 and try again."
        )
    try:
        return content.decode("utf-8-sig")  # strips BOM if present
    except UnicodeDecodeError:
        return content.decode("latin-1")


def _duplicate_headers(fieldnames: List[str]) -> List[str]:
    seen: Dict[str, str] = {}
    clashes: List[str] = []
    for raw in fieldnames:
        if raw is None:
            continue
        key = normalize_header(raw)
        if key in seen:
            clashes.append(f"{seen[key]!r} / {raw!r}")
        else:
            seen[key] = raw
    return clashes


def parse_date(raw: str, row: Optional[int] = None) -> datetime:
    text = (raw or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise CsvParseError(
        f"Cannot parse date {raw!r}{_at(row)}. "
        "Accepted formats: YYYY-MM-DD, YYYYMMDD, MM/DD/YYYY, DD/MM/YYYY, DD.MM.YYYY."
    )


def looks_like_date(raw: str) -> bool:
    try:
        parse_date(raw)
        return True
    except CsvParseError:
        return False


def parse_float(raw: Any, col: str, row: Optional[int] = None) -> float:
    """Parse a number without guessing which convention a separator follows.

    `float(x.replace(",", ""))` -- the previous implementation -- turned the
    European `1.234,56` into `1.23456` and `1234,56` into `123456.0` with no
    error at all. Silent corruption is worse than a refusal, so an ambiguous
    value is now rejected and named.
    """
    text = str(raw).strip()
    if _THOUSANDS_THEN_DECIMAL.match(text):        # 1.234,56 -> 1234.56
        text = text.replace(".", "").replace(",", ".")
    elif _COMMA_DECIMAL.match(text):               # 1234,56  -> 1234.56
        text = text.replace(",", ".")
    elif _THOUSANDS_COMMA.match(text):             # 1,234.56 -> 1234.56
        text = text.replace(",", "")
    elif "," in text:
        raise CsvParseError(
            f"Ambiguous number {raw!r} in column '{col}'{_at(row)} -- a comma "
            "that is neither a thousands separator nor a decimal point. "
            "Use a plain number like 1234.56."
        )
    try:
        return float(text)
    except (ValueError, TypeError):
        raise CsvParseError(
            f"Cannot parse numeric value in column '{col}'{_at(row)}: {raw!r}"
        ) from None


def _at(row: Optional[int]) -> str:
    return f" (row {row})" if row else ""


class CsvImportService(BaseService):
    """Turn raw CSV bytes into the five canonical MMM collections."""

    # ------------------------------------------------------------------ #
    # Long-format parsers                                                  #
    # ------------------------------------------------------------------ #

    def parse_media_long(
        self, content: bytes
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Parse a long-format media CSV.

        Required columns: date, channel, metric_type, value
        Optional column : geo  (defaults to "national" when absent)

        Returns (channels, data_points).  data_points carry a channel_name
        key instead of channel_id — the controller remaps to ObjectIds.
        """
        rows = self._read_csv(content)
        self._require_cols(rows, {"date", "channel", "metric_type", "value"})

        channels_seen: Dict[str, Dict[str, Any]] = {}
        data_points: List[Dict[str, Any]] = []

        for row in rows:
            ch_name = row["channel"].strip()
            metric = self._coerce_metric(row["metric_type"].strip())
            value = self._parse_float(row["value"], "value")
            geo = row.get("geo", "national").strip() or "national"
            date = self._parse_date(row["date"])

            if ch_name not in channels_seen:
                channels_seen[ch_name] = {
                    "name": ch_name,
                    "tags": {},
                    "metric_types": [],
                    "is_derived": False,
                    "transformations": [],
                }
            if metric not in channels_seen[ch_name]["metric_types"]:
                channels_seen[ch_name]["metric_types"].append(metric)

            data_points.append(
                {
                    "channel_name": ch_name,
                    "geo": geo,
                    "date": date,
                    "metric_type": metric,
                    "value": value,
                }
            )

        return list(channels_seen.values()), data_points

    def parse_kpi_long(self, content: bytes) -> List[Dict[str, Any]]:
        """Parse a long-format KPI CSV.

        Required columns: date, value
        Optional column : geo  (defaults to "national")
        """
        rows = self._read_csv(content)
        self._require_cols(rows, {"date", "value"})
        return [
            {
                "geo": row.get("geo", "national").strip() or "national",
                "date": self._parse_date(row["date"]),
                "value": self._parse_float(row["value"], "value"),
            }
            for row in rows
        ]

    def parse_controls_long(self, content: bytes) -> List[Dict[str, Any]]:
        """Parse a long-format controls CSV.

        Required columns: date, name, value
        Optional columns: geo, category
        """
        rows = self._read_csv(content)
        self._require_cols(rows, {"date", "name", "value"})
        controls = []
        for row in rows:
            raw_cat = row.get("category", "other").strip()
            try:
                category = ControlCategory(raw_cat.lower()).value
            except ValueError:
                category = ControlCategory.OTHER.value
            controls.append(
                {
                    "name": row["name"].strip(),
                    "category": category,
                    "geo": row.get("geo", "national").strip() or "national",
                    "date": self._parse_date(row["date"]),
                    "value": self._parse_float(row["value"], "value"),
                }
            )
        return controls

    # ------------------------------------------------------------------ #
    # Wide / combined format                                               #
    # ------------------------------------------------------------------ #

    def parse_combined_wide(
        self,
        content: bytes,
        column_mapping: Dict[str, Any],
    ) -> Tuple[
        List[Dict[str, Any]],
        List[Dict[str, Any]],
        List[Dict[str, Any]],
        List[Dict[str, Any]],
    ]:
        """Parse a combined wide-format CSV into all four data structures.

        column_mapping schema
        ---------------------
        date_col     : str  (default "date")
        geo_col      : str | null  (default "geo", missing → "national")
        kpi_col      : str | null  — column holding the KPI value
        media_cols   : {channel_name: {metric_type: col_name}}
        control_cols : {var_name: {col: col_name, category: str}}

        Returns (channels, data_points, controls, kpi_points).
        """
        rows = self._read_csv(content)
        if not rows:
            raise CsvParseError("CSV file is empty or has no data rows.")

        date_col: str = column_mapping.get("date_col", "date")
        geo_col: Optional[str] = column_mapping.get("geo_col", "geo")
        kpi_col: Optional[str] = column_mapping.get("kpi_col")
        media_cols: Dict[str, Dict[str, str]] = column_mapping.get("media_cols", {})
        control_cols: Dict[str, Dict[str, str]] = column_mapping.get("control_cols", {})

        self._require_cols(rows, {date_col})

        channels_seen: Dict[str, Dict[str, Any]] = {}
        data_points: List[Dict[str, Any]] = []
        kpi_points: List[Dict[str, Any]] = []
        controls: List[Dict[str, Any]] = []

        for i, row in enumerate(rows, start=2):  # row 1 is the header
            date = self._parse_date(row[date_col], row=i)
            geo = (
                row[geo_col].strip()
                if geo_col and geo_col in row and row[geo_col].strip()
                else "national"
            )

            # media columns
            for ch_name, metrics in media_cols.items():
                if ch_name not in channels_seen:
                    channels_seen[ch_name] = {
                        "name": ch_name,
                        "tags": {},
                        "metric_types": [],
                        "is_derived": False,
                        "transformations": [],
                    }
                for metric_type_str, col_name in metrics.items():
                    raw = row.get(col_name, "")
                    if is_null_token(raw):
                        continue
                    metric = self._coerce_metric(metric_type_str)
                    if metric not in channels_seen[ch_name]["metric_types"]:
                        channels_seen[ch_name]["metric_types"].append(metric)
                    data_points.append(
                        {
                            "channel_name": ch_name,
                            "geo": geo,
                            "date": date,
                            "metric_type": metric,
                            "value": self._parse_float(raw, col_name, row=i),
                        }
                    )

            # KPI column
            if kpi_col and kpi_col in row:
                raw = row[kpi_col]
                if not is_null_token(raw):
                    kpi_points.append(
                        {
                            "geo": geo,
                            "date": date,
                            "value": self._parse_float(raw, kpi_col, row=i),
                        }
                    )

            # control columns
            for var_name, spec in control_cols.items():
                col_name = spec.get("col", var_name)
                raw = row.get(col_name, "")
                if is_null_token(raw):
                    continue
                raw_cat = spec.get("category", "other")
                try:
                    category = ControlCategory(raw_cat.lower()).value
                except ValueError:
                    category = ControlCategory.OTHER.value
                controls.append(
                    {
                        "name": var_name,
                        "category": category,
                        "geo": geo,
                        "date": date,
                        "value": self._parse_float(raw, col_name, row=i),
                    }
                )

        return list(channels_seen.values()), data_points, controls, kpi_points

    # ------------------------------------------------------------------ #
    # Internal helpers                                                     #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _read_csv(content: bytes) -> List[Dict[str, str]]:
        return read_csv_rows(content)

    @staticmethod
    def _require_cols(rows: List[Dict[str, str]], required: set) -> None:
        present = set(rows[0].keys())
        missing = required - present
        if missing:
            raise CsvParseError(
                f"Missing required columns: {sorted(missing)}. "
                f"Found: {sorted(present)}"
            )

    @staticmethod
    def _parse_date(raw: str, row: Optional[int] = None) -> datetime:
        return parse_date(raw, row=row)

    @staticmethod
    def _parse_float(raw: Any, col: str, row: Optional[int] = None) -> float:
        return parse_float(raw, col, row=row)

    @staticmethod
    def _coerce_metric(raw: str) -> str:
        try:
            return MetricType(raw.lower()).value
        except ValueError:
            return MetricType.OTHER.value
