"""The typed column mapping, and the source preview the UI builds it from.

Before this existed the mapping was an untyped ``dict`` hand-written as JSON by
the user. Nothing validated it, so the three ways to get it wrong all failed
silently rather than loudly:

* a typo'd media column produced a **201** with a phantom channel and zero data
  points -- ``parse_combined_wide`` only requires ``date_col`` to exist, and
  skips any column it cannot find;
* a mapping key had to be lowercased by hand to match ``normalize_header``,
  which the route's own documented example got wrong;
* the same column could be mapped as both a channel and a control.

``ColumnMapping`` is the single place those are now caught, and
``validate_against_header`` is what turns "silently imported nothing" into an
error that names the column.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from app.models.data_management.columns import normalize_header
from app.models.data_management.enums import ControlCategory, MetricType


class MediaChannelSpec(BaseModel):
    """One media channel and the source column(s) carrying its metrics.

    ``name`` is not cosmetic: it becomes the key in ``media_cols`` and then the
    stored channel's own name, so it is what every later ROI figure is labelled
    with.

    ``metrics`` is a map rather than a single column because that is what the
    parser has always supported: one channel can carry spend *and* impressions.
    The picker only ever produces one entry (``spend``), but flattening the map
    here would rename a multi-metric channel on the way through and silently
    turn one channel into two.
    """

    name: str = Field(min_length=1, max_length=120)
    metrics: Dict[MetricType, str] = Field(min_length=1)

    @classmethod
    def spend(cls, name: str, column: str) -> "MediaChannelSpec":
        """The one-column-one-channel case the UI builds."""
        return cls(name=name, metrics={MetricType.SPEND: column})

    @property
    def columns(self) -> List[str]:
        return list(self.metrics.values())


class ControlSpec(BaseModel):
    """One control variable (price, holiday, weather ...) and its column."""

    name: str = Field(min_length=1, max_length=120)
    column: str = Field(min_length=1)
    category: ControlCategory = ControlCategory.OTHER


class ColumnMapping(BaseModel):
    """Which source column plays which role in the model.

    Held internally as lists because that is the shape the rules are about --
    "these names must be unique", "no column twice". The wire format and the
    parser both speak the older nested dict; ``from_payload`` and
    ``to_parser_mapping`` are the two edges of that translation.
    """

    date_col: str = Field(min_length=1)
    geo_col: Optional[str] = None
    kpi_col: Optional[str] = None
    media: List[MediaChannelSpec] = Field(default_factory=list)
    controls: List[ControlSpec] = Field(default_factory=list)

    # ------------------------------------------------------------------ #
    # Validation                                                          #
    # ------------------------------------------------------------------ #

    @model_validator(mode="after")
    def _normalise_and_check(self) -> "ColumnMapping":
        # Column names are normalised the same way the CSV reader normalises
        # headers. Channel and control *names* are deliberately left alone --
        # they are labels the user chose, not lookups.
        self.date_col = normalize_header(self.date_col)
        self.geo_col = normalize_header(self.geo_col) or None if self.geo_col else None
        self.kpi_col = normalize_header(self.kpi_col) or None if self.kpi_col else None
        for m in self.media:
            m.metrics = {k: normalize_header(v) for k, v in m.metrics.items()}
            m.name = m.name.strip()
        for c in self.controls:
            c.column = normalize_header(c.column)
            c.name = c.name.strip()

        if not self.date_col:
            raise ValueError("A date column is required.")
        if not self.media:
            raise ValueError("Select at least one media channel column.")

        self._reject_duplicate_names("channel", [m.name for m in self.media])
        self._reject_duplicate_names("control", [c.name for c in self.controls])

        # One column, one job. Mapping a column as both a channel and a control
        # would feed the same series into the model twice.
        roles: Dict[str, str] = {}
        for column, role in self._roles():
            if column in roles:
                raise ValueError(
                    f"Column '{column}' is mapped as both {roles[column]} and "
                    f"{role}. Each column can only play one role."
                )
            roles[column] = role
        return self

    @staticmethod
    def _reject_duplicate_names(kind: str, names: List[str]) -> None:
        # Case-insensitive: "TV" and "tv" would otherwise become two stored
        # channels that read as one in every chart and table.
        seen: Dict[str, str] = {}
        for name in names:
            key = name.casefold()
            if key in seen:
                raise ValueError(
                    f"Duplicate {kind} name: {seen[key]!r} and {name!r} differ "
                    "only by case. Give them distinct names."
                )
            seen[key] = name

    def _roles(self) -> List[tuple]:
        roles: List[tuple] = [(self.date_col, "the date column")]
        if self.geo_col:
            roles.append((self.geo_col, "the geo column"))
        if self.kpi_col:
            roles.append((self.kpi_col, "the KPI column"))
        roles += [
            (column, f"channel '{m.name}'")
            for m in self.media
            for column in m.columns
        ]
        roles += [(c.column, f"control '{c.name}'") for c in self.controls]
        return roles

    # ------------------------------------------------------------------ #
    # Translation                                                         #
    # ------------------------------------------------------------------ #

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "ColumnMapping":
        """Build from the nested wire/legacy shape.

        ``{date_col, geo_col, kpi_col, media_cols: {name: {metric: col}},
        control_cols: {name: {col, category}}}`` -- the shape
        ``parse_combined_wide`` has always consumed, so existing clients and
        stored requests keep working unchanged.
        """
        media: List[MediaChannelSpec] = []
        for name, metrics in (payload.get("media_cols") or {}).items():
            if isinstance(metrics, str):  # {"TV": "tv_spend"} shorthand
                metrics = {MetricType.SPEND.value: metrics}
            resolved = {
                _coerce_enum(MetricType, metric, MetricType.SPEND): column
                for metric, column in (metrics or {}).items()
            }
            if resolved:
                media.append(MediaChannelSpec(name=name, metrics=resolved))

        controls: List[ControlSpec] = []
        for name, spec in (payload.get("control_cols") or {}).items():
            if isinstance(spec, str):  # {"holiday": "is_holiday"} shorthand
                spec = {"col": spec}
            controls.append(
                ControlSpec(
                    name=name,
                    column=(spec or {}).get("col") or name,
                    category=_coerce_enum(
                        ControlCategory, (spec or {}).get("category"), ControlCategory.OTHER
                    ),
                )
            )

        return cls(
            date_col=payload.get("date_col") or "",
            geo_col=payload.get("geo_col") or None,
            kpi_col=payload.get("kpi_col") or None,
            media=media,
            controls=controls,
        )

    def to_parser_mapping(self) -> Dict[str, Any]:
        """The nested dict ``CsvImportService.parse_combined_wide`` consumes."""
        media_cols: Dict[str, Dict[str, str]] = {
            m.name: {metric.value: column for metric, column in m.metrics.items()}
            for m in self.media
        }
        return {
            "date_col": self.date_col,
            "geo_col": self.geo_col,
            "kpi_col": self.kpi_col,
            "media_cols": media_cols,
            "control_cols": {
                c.name: {"col": c.column, "category": c.category.value}
                for c in self.controls
            },
        }

    # ------------------------------------------------------------------ #
    # The check that closes the silent-success hole                       #
    # ------------------------------------------------------------------ #

    def validate_against_header(self, header: List[str]) -> None:
        """Raise unless every mapped column actually exists in the source.

        Without this a typo'd channel column imports nothing at all and still
        returns 201, because the parser skips columns it cannot find.
        """
        present = {normalize_header(h) for h in header}
        for column, role in self._roles():
            if column not in present:
                raise ValueError(
                    f"Column '{column}', mapped as {role}, is not in the source. "
                    f"Available columns: {sorted(present)}"
                )


def _coerce_enum(enum_cls, raw: Any, default):
    try:
        return enum_cls(str(raw).lower())
    except (ValueError, AttributeError):
        return default


# --------------------------------------------------------------------------- #
# The preview the picker is built from                                         #
# --------------------------------------------------------------------------- #


class ColumnProfile(BaseModel):
    """One source column, as the user needs to see it to make a choice."""

    #: Normalised — this is what a mapping addresses the column by.
    name: str
    #: The original header text, which is what the UI shows.
    label: str
    dtype: str = Field(description="date | number | text | empty")
    sample_values: List[str] = Field(default_factory=list)
    null_count: int = 0
    #: Set when the column is *mostly* numeric — a suggestion, never a promise,
    #: because only a sample of rows was typed.
    notes: List[str] = Field(default_factory=list)


class SourcePreview(BaseModel):
    """What a source looks like, before anything is imported from it.

    Deliberately describes the source and nothing more: what the columns are
    called, what each one appears to hold, and a few real values. It proposes
    no mapping. Which column plays which role is the user's decision, made in
    the picker -- a role this endpoint guessed from a column *name* would be a
    silent modelling choice nobody reviewed.
    """

    columns: List[ColumnProfile]
    row_count: int
    sampled_rows: int
    #: Non-fatal things the user should see before importing.
    warnings: List[str] = Field(default_factory=list)
    truncated: bool = False
