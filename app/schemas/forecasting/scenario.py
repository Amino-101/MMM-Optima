"""Schemas for named scenario creation, simulation, and comparison."""

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class ScenarioAssumptions(BaseModel):
    """Every non-spend assumption behind a scenario's simulation, explicit
    and self-contained on the scenario itself rather than sourced from a
    mutable account-level profile — two scenarios should only differ by
    what their spend plans actually test, not by whatever global defaults
    happened to be set on the days they were created. Persisted verbatim on
    the scenario document so a scenario stays fully reproducible.
    """

    baseline_method: Literal["auto", "flat"] = Field(
        default="auto",
        description="'auto' extrapolates trend+seasonality when there's enough history, else falls back to flat.",
    )
    min_seasonal_cycles_required: int = Field(
        default=2, ge=1,
        description="Minimum full seasonal cycles of history required before 'auto' uses trend+seasonal extrapolation.",
    )
    baseline_growth_rate: float = Field(
        default=0.0,
        description=(
            "Annual organic/macro growth (or decline) assumption applied to the "
            "non-media baseline — e.g. 'the category grows 3%/yr regardless of our "
            "media spend'. Distinct from the fitted historical trend: the trend "
            "extrapolation continues what the model already learned, this layers a "
            "forward-looking business assumption on top of it."
        ),
    )
    adstock_carryover_enabled: bool = Field(
        default=True,
        description="Whether simulation models adstock carry-over between periods.",
    )
    default_cost_inflation_rate: float = Field(
        default=0.0, gt=-1.0,
        description="Annual media cost/price drift applied to channels that don't set their own cost_inflation_rate. Must be > -1 (-1 would mean media becoming free).",
    )
    default_channel_weight: float = Field(
        default=1.0, gt=0.0,
        description="Strategic priority weight applied to channels that don't set their own weight (optimize() only).",
    )
    long_horizon_warning_multiplier: float = Field(
        default=2.0, gt=0.0,
        description="Warn when n_periods exceeds this multiple of the model's historical period count.",
    )


class ScenarioSpendEntry(BaseModel):
    """Per-channel spend definition for a scenario."""

    channel_id: str
    spend_per_period: float = Field(
        ge=0.0,
        description="Flat spend per period in model currency. Ignored if spend_schedule is set.",
    )
    spend_schedule: Optional[List[float]] = Field(
        default=None,
        description="Explicit per-period spend (e.g. a ramp). Length must equal the scenario's n_periods.",
    )
    cost_inflation_rate: Optional[float] = Field(
        default=None, gt=-1.0,
        description="Annual media cost/price drift for this channel. Overrides assumptions.default_cost_inflation_rate. Must be > -1.",
    )
    weight: Optional[float] = Field(
        default=None, gt=0.0,
        description="Strategic priority weight for this channel in optimisation. Overrides assumptions.default_channel_weight.",
    )


class ScenarioCreateRequest(BaseModel):
    """Create and immediately simulate a named scenario."""

    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = None
    n_periods: int = Field(default=52, ge=1, le=520, description="Number of periods to simulate.")
    start_date: Optional[date] = Field(
        default=None,
        description="First simulated period's date. Defaults to the period right after the model's historical data.",
    )
    spend_plan: List[ScenarioSpendEntry] = Field(
        min_length=1, description="Per-channel spend per period."
    )
    interval_levels: List[float] = Field(
        default_factory=lambda: [0.8, 0.95],
        description="Credible interval coverage levels to compute (e.g. [0.80, 0.95]).",
    )
    assumptions: ScenarioAssumptions = Field(
        default_factory=ScenarioAssumptions,
        description="Non-spend assumptions for this scenario — see ScenarioAssumptions.",
    )

    @model_validator(mode="after")
    def _validate_spend_schedules(self) -> "ScenarioCreateRequest":
        for entry in self.spend_plan:
            if entry.spend_schedule is not None and len(entry.spend_schedule) != self.n_periods:
                raise ValueError(
                    f"spend_schedule for channel {entry.channel_id} has "
                    f"{len(entry.spend_schedule)} entries but n_periods is {self.n_periods}."
                )
        return self


class ScenarioResponse(BaseModel):
    """Full scenario document with simulation results."""

    id: str
    run_id: str
    name: str
    description: Optional[str] = None
    n_periods: int
    spend_plan: List[ScenarioSpendEntry]
    assumptions: ScenarioAssumptions = Field(default_factory=ScenarioAssumptions)
    result: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    model_config = {"protected_namespaces": ()}


class ScenarioSummary(BaseModel):
    """Lightweight row for list views — excludes bulky by_period data."""

    id: str
    run_id: str
    name: str
    description: Optional[str] = None
    n_periods: int
    total_predicted_kpi: Optional[float] = None
    total_spend: Optional[float] = None
    roi: Optional[float] = None
    created_at: datetime

    model_config = {"protected_namespaces": ()}


class ScenarioCompareRequest(BaseModel):
    """Request to compare a set of scenarios side-by-side."""

    scenario_ids: List[str] = Field(
        min_length=2, max_length=10,
        description="IDs of scenarios to compare. All must belong to the same run.",
    )


class ScenarioCompareResponse(BaseModel):
    """Ranked comparison of N scenarios."""

    ranked_scenarios: List[Dict[str, Any]] = Field(default_factory=list)
    best_kpi_scenario_id: Optional[str] = None
    best_roi_scenario_id: Optional[str] = None
