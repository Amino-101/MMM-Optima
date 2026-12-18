"""Validation correctness for the forecasting/scenario request schemas —
these are the guardrails that keep bad scenario data out of the engine."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.forecasting.scenario import (
    ScenarioAssumptions,
    ScenarioCreateRequest,
    ScenarioSpendEntry,
)

pytestmark = pytest.mark.unit


class TestScenarioAssumptions:
    def test_documented_defaults(self):
        a = ScenarioAssumptions()
        assert a.baseline_method == "auto"
        assert a.baseline_growth_rate == 0.0
        assert a.adstock_carryover_enabled is True
        assert a.default_cost_inflation_rate == 0.0
        assert a.default_channel_weight == 1.0
        assert a.min_seasonal_cycles_required == 2

    def test_invalid_baseline_method_rejected(self):
        with pytest.raises(ValidationError):
            ScenarioAssumptions(baseline_method="not-a-real-method")

    def test_non_positive_channel_weight_rejected(self):
        with pytest.raises(ValidationError):
            ScenarioAssumptions(default_channel_weight=0)


class TestScenarioSpendEntry:
    def test_negative_spend_rejected(self):
        with pytest.raises(ValidationError):
            ScenarioSpendEntry(channel_id="ch1", spend_per_period=-100)

    def test_non_positive_weight_override_rejected(self):
        with pytest.raises(ValidationError):
            ScenarioSpendEntry(channel_id="ch1", spend_per_period=100, weight=0)

    def test_optional_fields_default_to_none(self):
        e = ScenarioSpendEntry(channel_id="ch1", spend_per_period=100)
        assert e.spend_schedule is None
        assert e.cost_inflation_rate is None
        assert e.weight is None


class TestScenarioCreateRequest:
    def _base(self, **overrides):
        payload = dict(
            name="Test scenario",
            n_periods=8,
            spend_plan=[ScenarioSpendEntry(channel_id="ch1", spend_per_period=1000)],
        )
        payload.update(overrides)
        return payload

    def test_spend_schedule_length_must_match_n_periods(self):
        entry = ScenarioSpendEntry(channel_id="ch1", spend_per_period=1000, spend_schedule=[1, 2, 3])
        with pytest.raises(ValidationError, match="n_periods is 8"):
            ScenarioCreateRequest(**self._base(n_periods=8, spend_plan=[entry]))

    def test_matching_spend_schedule_length_is_accepted(self):
        entry = ScenarioSpendEntry(channel_id="ch1", spend_per_period=1000, spend_schedule=[1] * 8)
        req = ScenarioCreateRequest(**self._base(n_periods=8, spend_plan=[entry]))
        assert len(req.spend_plan[0].spend_schedule) == 8

    def test_empty_spend_plan_rejected(self):
        with pytest.raises(ValidationError):
            ScenarioCreateRequest(**self._base(spend_plan=[]))

    def test_n_periods_out_of_bounds_rejected(self):
        with pytest.raises(ValidationError):
            ScenarioCreateRequest(**self._base(n_periods=0))
        with pytest.raises(ValidationError):
            ScenarioCreateRequest(**self._base(n_periods=521))

    def test_assumptions_default_when_omitted(self):
        req = ScenarioCreateRequest(**self._base())
        assert isinstance(req.assumptions, ScenarioAssumptions)
        assert req.assumptions.baseline_method == "auto"

    def test_interval_levels_default(self):
        req = ScenarioCreateRequest(**self._base())
        assert req.interval_levels == [0.8, 0.95]
