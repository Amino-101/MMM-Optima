"""Schemas for the optimization endpoints."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.forecasting.enums import OptimizationType
from app.schemas.forecasting.scenario import ScenarioAssumptions


class OptimizationConstraints(BaseModel):
    """Per-channel and global constraints on a budget-allocation run."""

    total_budget: Optional[float] = None
    min_spend: dict[str, float] = Field(default_factory=dict)
    max_spend: dict[str, float] = Field(default_factory=dict)
    target_kpi: Optional[float] = None
    channel_weights: dict[str, float] = Field(
        default_factory=dict,
        description="Strategic priority weight per channel_id/name — overrides assumptions.default_channel_weight.",
    )
    assumptions: ScenarioAssumptions = Field(
        default_factory=ScenarioAssumptions,
        description="Non-spend assumptions for this optimisation run — see ScenarioAssumptions.",
    )


class OptimizationRequest(BaseModel):
    """Payload for running a budget optimization on a trained model."""

    optimization_type: OptimizationType = OptimizationType.MAXIMIZE_KPI
    horizon_start: datetime
    horizon_end: datetime
    constraints: OptimizationConstraints = Field(
        default_factory=OptimizationConstraints
    )


class RunOptimizeRequest(BaseModel):
    """Simplified payload for POST /runs/{run_id}/optimize."""

    objective: OptimizationType = OptimizationType.MAXIMIZE_KPI
    n_periods: int = Field(default=12, ge=1, le=520)
    total_budget: Optional[float] = Field(default=None, ge=0)
    target_kpi: Optional[float] = Field(default=None, ge=0)
    min_spend: Dict[str, float] = Field(default_factory=dict)
    max_spend: Dict[str, float] = Field(default_factory=dict)
    channel_weights: Dict[str, float] = Field(
        default_factory=dict,
        description="Strategic priority weight per channel_id/name — overrides assumptions.default_channel_weight.",
    )
    assumptions: ScenarioAssumptions = Field(
        default_factory=ScenarioAssumptions,
        description="Non-spend assumptions for this optimisation run — see ScenarioAssumptions.",
    )


class OptimizationResponse(BaseModel):
    """Result payload returned after a budget optimization."""

    id: str
    model_id: str
    optimization_type: OptimizationType
    constraints: dict[str, Any] = Field(default_factory=dict)
    allocation: dict[str, float] = Field(default_factory=dict)
    expected_kpi: Optional[float] = None
    scenarios: List[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime

    model_config = {"protected_namespaces": ()}
