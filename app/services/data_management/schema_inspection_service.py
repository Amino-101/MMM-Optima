"""Describe a source's columns so the user can map them by selecting.

This exists so the import UI can offer the real column names instead of asking
someone to hand-write a JSON mapping. It reports **what is there** and stops:
the column names, what each one appears to hold, a few real values, and
anything about the file that would bite at import time.

It deliberately proposes no mapping. Deciding that `tv_spend` is a media
channel and `revenue` is the KPI is a modelling decision, and deriving it from
a column *name* would make that decision silently, on evidence a name cannot
carry: `discount_spend` is a control, `tv` is a channel, and only the person
with the data knows which. So every role is chosen in the picker, and this
module's job ends at giving them the facts to choose from.

What it does infer is measured, not guessed: a dtype comes from parsing the
values, and where a column is only mostly numeric it is reported as a
proportion ("numeric in 198/200 sampled rows") rather than as a fact, because
only a sample is read.
"""

from __future__ import annotations

import re
from typing import Dict, List

from app.models.data_management.columns import normalize_header
from app.schemas.data_management.mapping import ColumnProfile, SourcePreview
from app.services.common.base import BaseService
from app.services.data_management.csv_import_service import (
    CsvParseError,
    is_null_token,
    parse_date,
    parse_float,
    read_csv,
)

#: Rows typed to infer a dtype. The whole file is still counted.
SAMPLE_ROWS = 200
#: Beyond this a picker is unusable anyway, and the response gets large.
MAX_COLUMNS = 300
SAMPLE_VALUES = 3


class SchemaInspectionService(BaseService):
    """Turn raw CSV bytes into a `SourcePreview`."""

    def inspect(self, content: bytes) -> SourcePreview:
        rows, raw_header = read_csv(content)  # raises CsvParseError if unusable
        truncated = len(raw_header) > MAX_COLUMNS
        raw_header = raw_header[:MAX_COLUMNS]

        sample = rows[:SAMPLE_ROWS]
        warnings: List[str] = []
        profiles = [self._profile(label, sample, warnings) for label in raw_header]

        if truncated:
            warnings.append(f"Only the first {MAX_COLUMNS} columns are shown.")

        return SourcePreview(
            columns=profiles,
            row_count=len(rows),
            sampled_rows=len(sample),
            warnings=warnings,
            truncated=truncated,
        )

    # ------------------------------------------------------------------ #
    # Per-column profiling                                                #
    # ------------------------------------------------------------------ #

    def _profile(
        self, label: str, sample: List[Dict[str, str]], warnings: List[str]
    ) -> ColumnProfile:
        name = normalize_header(label)
        values = [row.get(name, "") for row in sample]
        present = [v for v in values if not is_null_token(v)]
        notes: List[str] = []

        if not present:
            return ColumnProfile(
                name=name, label=label, dtype="empty",
                null_count=len(values),
                notes=["Every sampled row is blank."],
            )

        n_date = sum(1 for v in present if _parses_as_date(v))
        n_num = sum(1 for v in present if _parses_as_number(v))

        # Dates first: `20240101` parses as both, and typing it as a number
        # would keep a real date column out of the date picker.
        if n_date == len(present):
            dtype = "date"
            # How far apart the dates actually are. Reported as an observation,
            # not applied: the Frequency field stays a deliberate choice, but
            # you cannot make it well without knowing this.
            spacing = _median_day_gap(present)
            if spacing is not None:
                notes.append(
                    f"Consecutive dates are {spacing} day{'s' if spacing != 1 else ''} apart."
                )
            if _is_ambiguous_day_month(present):
                notes.append(
                    "Day/month order is ambiguous — read as MM/DD/YYYY. "
                    "Check the sample values."
                )
                warnings.append(
                    f"Column '{label}' could be DD/MM or MM/DD; it is being read "
                    "as MM/DD/YYYY."
                )
        elif n_num == len(present):
            dtype = "number"
            if _looks_like_epoch(present):
                notes.append(
                    "Values look like Unix timestamps — this may be a date "
                    "column stored as a number."
                )
        elif n_num >= len(present) * 0.9:
            # Still offered as numeric, but the reader is told what will fail.
            dtype = "number"
            bad = [v for v in present if not _parses_as_number(v)][:SAMPLE_VALUES]
            notes.append(
                f"Numeric in {n_num}/{len(present)} sampled rows. "
                f"These would fail on import: {bad}"
            )
        else:
            dtype = "text"

        return ColumnProfile(
            name=name,
            label=label,
            dtype=dtype,
            sample_values=present[:SAMPLE_VALUES],
            null_count=len(values) - len(present),
            notes=notes,
        )


# --------------------------------------------------------------------------- #
# Value probes                                                                  #
# --------------------------------------------------------------------------- #


def _parses_as_date(value: str) -> bool:
    try:
        parse_date(value)
        return True
    except CsvParseError:
        return False


def _parses_as_number(value: str) -> bool:
    try:
        parse_float(value, "_")
        return True
    except CsvParseError:
        return False


def _median_day_gap(values: List[str]) -> int | None:
    """Median gap between *distinct* dates, or None if there is too little.

    Deduplication is the whole trick: with a geo column, consecutive rows share
    a date, so the raw gap between rows is 0 and a weekly file would read as
    daily.
    """
    dates = sorted({parse_date(v) for v in values if _parses_as_date(v)})
    if len(dates) < 4:
        return None
    gaps = sorted((dates[i + 1] - dates[i]).days for i in range(len(dates) - 1))
    return gaps[len(gaps) // 2]


def _is_ambiguous_day_month(values: List[str]) -> bool:
    """True when slash/dot dates could be read either way round.

    A first component above 12 proves the order, so the risk is exactly the
    case where every sampled value is <= 12.
    """
    parts = [
        m.group(1)
        for v in values
        if (m := re.match(r"^(\d{1,2})[/.](\d{1,2})[/.]\d{4}$", v.strip()))
    ]
    return bool(parts) and all(int(p) <= 12 for p in parts)


def _looks_like_epoch(values: List[str]) -> bool:
    """Unix seconds for 2001-2033 — BigQuery serialises TIMESTAMP this way."""
    try:
        nums = [float(v) for v in values]
    except ValueError:
        return False
    return bool(nums) and all(1e9 <= n <= 2e9 for n in nums)
