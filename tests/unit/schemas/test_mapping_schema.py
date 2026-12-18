"""ColumnMapping is the gate every dataset import now passes through.

Its job is to catch the three failures that used to be silent: a column that
does not exist (imported nothing, returned 201), a mapping key that was not
lowercased to match the CSV reader, and one column doing two jobs. Each of
those cost a user a wrong model rather than an error message, so each has a
test here.

The round-trip tests matter for a different reason: the nested dict is the
wire format, so `from_payload -> to_parser_mapping` must be lossless or an
existing client's mapping changes meaning on the way through.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models.data_management.enums import ControlCategory, MetricType
from app.schemas.data_management.mapping import (
    ColumnMapping,
    ControlSpec,
    MediaChannelSpec,
)

pytestmark = pytest.mark.unit


LEGACY = {
    "date_col": "date",
    "geo_col": "region",
    "kpi_col": "revenue",
    "media_cols": {
        "TV_Brand": {"spend": "tv_spend", "impressions": "tv_impressions"},
        "Meta": {"spend": "meta_spend"},
    },
    "control_cols": {"price_index": {"col": "priceidx", "category": "price"}},
}


def simple(**overrides) -> ColumnMapping:
    kwargs = {
        "date_col": "date",
        "kpi_col": "revenue",
        "media": [MediaChannelSpec.spend("TV", "tv_spend")],
        "controls": [],
    }
    kwargs.update(overrides)
    return ColumnMapping(**kwargs)


class TestRoundTrip:
    """The nested dict is the wire format; translating it must lose nothing."""

    def test_legacy_payload_round_trips_byte_for_byte(self):
        assert ColumnMapping.from_payload(LEGACY).to_parser_mapping() == LEGACY

    def test_a_multi_metric_channel_stays_one_channel(self):
        # Flattening to one-column-one-channel here would rename TV_Brand and
        # turn a 3-channel dataset into 4.
        mapping = ColumnMapping.from_payload(LEGACY)
        tv = next(m for m in mapping.media if m.name == "TV_Brand")
        assert tv.metrics == {
            MetricType.SPEND: "tv_spend",
            MetricType.IMPRESSIONS: "tv_impressions",
        }
        assert len(mapping.media) == 2

    def test_string_shorthand_is_accepted(self):
        mapping = ColumnMapping.from_payload(
            {"date_col": "date", "media_cols": {"TV": "tv_spend"},
             "control_cols": {"holiday": "is_holiday"}}
        )
        assert mapping.media[0].metrics == {MetricType.SPEND: "tv_spend"}
        assert mapping.controls[0].column == "is_holiday"

    def test_unknown_metric_and_category_fall_back_rather_than_explode(self):
        mapping = ColumnMapping.from_payload(
            {"date_col": "date", "media_cols": {"TV": {"widgets": "tv_spend"}},
             "control_cols": {"x": {"col": "x", "category": "nonsense"}}}
        )
        assert mapping.media[0].metrics == {MetricType.SPEND: "tv_spend"}
        assert mapping.controls[0].category is ControlCategory.OTHER


class TestNormalisation:
    """Column names must end up exactly as `read_csv` keys them, or a mapping
    silently addresses a column that is not there."""

    @pytest.mark.parametrize("raw", ["Date", " date ", "DATE"])
    def test_column_names_are_lowercased_and_stripped(self, raw):
        assert simple(date_col=raw).date_col == "date"

    def test_inner_spaces_survive_because_the_reader_keeps_them(self):
        assert simple(date_col="Week Start").date_col == "week start"

    def test_channel_names_are_not_lowercased(self):
        # The name becomes the stored channel label, not a lookup key.
        mapping = simple(media=[MediaChannelSpec.spend("TV_Brand", "TV_Spend")])
        assert mapping.media[0].name == "TV_Brand"
        assert mapping.media[0].metrics[MetricType.SPEND] == "tv_spend"


class TestRejections:
    def test_a_mapping_with_no_channels_is_refused(self):
        with pytest.raises(ValidationError, match="at least one media channel"):
            simple(media=[])

    def test_a_blank_date_column_is_refused(self):
        with pytest.raises(ValidationError, match="date column is required"):
            simple(date_col="   ")

    def test_one_column_cannot_be_two_things(self):
        with pytest.raises(ValidationError, match="only play one role"):
            simple(
                media=[MediaChannelSpec.spend("TV", "tv_spend")],
                controls=[ControlSpec(name="price", column="tv_spend")],
            )

    def test_the_kpi_column_cannot_also_be_a_channel(self):
        with pytest.raises(ValidationError, match="only play one role"):
            simple(kpi_col="tv_spend")

    def test_channel_names_differing_only_by_case_are_refused(self):
        # Mongo would store two channels that read as one in every chart.
        with pytest.raises(ValidationError, match="differ\nonly by case|only by case"):
            simple(media=[
                MediaChannelSpec.spend("TV", "tv_spend"),
                MediaChannelSpec.spend("tv", "other_spend"),
            ])


class TestHeaderCheck:
    """The check that turns 'imported nothing, returned 201' into an error."""

    def test_a_typod_channel_column_is_named(self):
        mapping = simple(media=[MediaChannelSpec.spend("TV", "tv_spnd")])
        with pytest.raises(ValueError) as exc:
            mapping.validate_against_header(["date", "tv_spend", "revenue"])
        assert "tv_spnd" in str(exc.value)
        assert "channel 'TV'" in str(exc.value)
        assert "tv_spend" in str(exc.value)  # lists what is actually available

    def test_a_typod_kpi_column_is_named(self):
        mapping = simple(kpi_col="revenu")
        with pytest.raises(ValueError, match="the KPI column"):
            mapping.validate_against_header(["date", "tv_spend", "revenue"])

    def test_the_header_is_compared_after_normalisation(self):
        simple().validate_against_header(["Date", "TV_Spend", "Revenue"])

    def test_a_complete_mapping_passes(self):
        ColumnMapping.from_payload(LEGACY).validate_against_header(
            ["date", "region", "revenue", "tv_spend", "tv_impressions",
             "meta_spend", "priceidx"]
        )
