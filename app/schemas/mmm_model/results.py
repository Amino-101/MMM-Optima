"""Response schemas for MMM model results, diagnostics, and decomposition."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ChannelROI(BaseModel):
    """ROI posterior summary for one channel."""

    channel_id: str
    channel_name: str
    roi_mean: float = Field(description="Posterior mean ROI (revenue per $ spent)")
    roi_std: float
    roi_p5: float
    roi_p25: float
    roi_p75: float
    roi_p95: float
    mroi: float = Field(description="Marginal ROI at current mean spend level")
    total_spend: float
    total_contribution: float
    contribution_pct: float = Field(description="Share of total KPI explained by this channel (%)")


class BaselineStats(BaseModel):
    """Non-media (baseline) contribution summary."""

    mean: float
    std: float
    contribution_pct: float = Field(description="Baseline share of total KPI (%)")


class FitMetrics(BaseModel):
    """Model fit quality metrics."""

    r_squared: float
    mape: float = Field(description="Mean absolute percentage error (%)")
    rmse: float
    nrmse: float = Field(description="RMSE normalised by KPI mean")


class McmcDiagnostics(BaseModel):
    """Convergence diagnostics (Rhat, ESS).

    HMC fields (rhat_*, ess_*, n_divergences, n_chains, n_samples, converged)
    are None when inference_method is 'map_laplace' — MAP estimation does not
    produce MCMC chains and reporting fabricated values would be misleading.
    """

    rhat_max: Optional[float] = Field(default=None, description="Max Rhat across all parameters (good: <1.01)")
    rhat_mean: Optional[float] = None
    ess_bulk_min: Optional[float] = Field(default=None, description="Min bulk ESS (good: >400)")
    ess_tail_min: Optional[float] = None
    n_divergences: Optional[int] = Field(default=None, description="Divergent transitions (good: 0)")
    n_chains: Optional[int] = None
    n_samples: Optional[int] = None
    converged: Optional[bool] = Field(default=None, description="rhat_max<1.01 and ess_bulk_min>400 and n_divergences==0")
    inference_method: str = Field(description="'meridian_hmc' or 'map_laplace'")


class ResponseCurvePoint(BaseModel):
    """One point on a channel spend→response curve."""

    spend: float
    response: float
    marginal_response: float


class ChannelResponseCurve(BaseModel):
    """Spend-response (saturation) curve for one channel."""

    channel_id: str
    channel_name: str
    points: List[ResponseCurvePoint]
    current_spend_mean: float
    current_response: float
    saturation_pct: float = Field(description="Channel saturation level 0-100%")


class AdstockParamSummary(BaseModel):
    """Fitted geometric adstock (carry-over) params for one channel."""

    channel_id: str
    channel_name: str
    alpha: float = Field(description="Decay factor per period (0-1)")
    max_lag: int = Field(description="Max carry-over window in periods")


class DecompositionRow(BaseModel):
    """One period's KPI contribution breakdown."""

    date: str
    kpi_actual: float
    kpi_predicted: float
    baseline: float
    trend: float
    channels: Dict[str, float] = Field(description="Per-channel contribution keyed by channel name")
    residual: float


class BudgetAllocation(BaseModel):
    """Recommended channel budget allocation from optimisation."""

    channel_id: str
    channel_name: str
    optimal_spend: float
    current_spend: float
    change_pct: float
    expected_roi: float
    expected_contribution: float


class BudgetOptimizationResponse(BaseModel):
    """Full budget optimisation result."""

    total_budget: float
    expected_total_kpi: float
    current_total_kpi: float
    uplift_pct: float
    allocations: List[BudgetAllocation]


class PredictRequest(BaseModel):
    """Future spend scenario for prediction."""

    periods: int = Field(ge=1, le=104, description="Number of future periods to predict")
    channel_spend: Dict[str, float] = Field(
        default_factory=dict,
        description="Per-channel spend per period. Channels not listed default to their historical mean.",
    )
    control_values: Dict[str, float] = Field(
        default_factory=dict,
        description="Per-control variable values. Defaults to historical mean.",
    )


class PredictResponse(BaseModel):
    """Predicted KPI for a future spend scenario."""

    periods: int
    total_predicted_kpi: float
    predictions: List[Dict[str, Any]] = Field(description="Per-period breakdown with channel contributions")


class ModelRunSummary(BaseModel):
    """Lightweight model run summary (for list endpoints)."""

    id: str
    name: str
    project_id: str
    dataset_id: str
    status: str
    profile: Optional[str] = None
    r_squared: Optional[float] = None
    n_channels: Optional[int] = None
    converged: Optional[bool] = Field(
        default=None, description="MCMC/fit convergence gate result (null until trained)"
    )
    created_at: datetime
    trained_at: Optional[datetime] = None

    model_config = {"protected_namespaces": ()}


class ModelRunResponse(BaseModel):
    """Full model run response including all results."""

    id: str
    name: str
    project_id: str
    dataset_id: str
    status: str
    config: Dict[str, Any] = Field(default_factory=dict)
    fit_metrics: Optional[FitMetrics] = None
    diagnostics: Optional[McmcDiagnostics] = None
    channel_roi: List[ChannelROI] = Field(default_factory=list)
    baseline: Optional[BaselineStats] = None
    response_curves: List[ChannelResponseCurve] = Field(default_factory=list)
    adstock_params: List[AdstockParamSummary] = Field(default_factory=list)
    created_at: datetime
    trained_at: Optional[datetime] = None
    error_message: Optional[str] = None

    model_config = {"protected_namespaces": ()}
