"""Schemas for the dataset summary statistics endpoint."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ChannelStats(BaseModel):
    channel_id: str
    channel_name: str
    metric_type: str
    n_observations: int
    n_zeros: int
    zero_pct: float = Field(..., description="% of observations with value = 0.")
    mean: float
    std: float
    cv: float = Field(..., description="Coefficient of variation (std / mean). NaN-safe.")
    min: float
    p25: float
    p75: float
    max: float
    total: float


class KpiStats(BaseModel):
    n_observations: int
    mean: float
    std: float
    min: float
    p25: float
    p75: float
    max: float
    total: float
    trend_pct: float = Field(
        ...,
        description=(
            "Linear trend as % change from first to last fitted value. "
            "Positive = growing KPI over the period."
        ),
    )


class ControlStats(BaseModel):
    name: str
    category: str
    n_observations: int
    mean: float
    std: float
    min: float
    max: float


class DatasetStatsResponse(BaseModel):
    """Comprehensive pre-modelling statistics returned by GET /datasets/{id}/stats."""

    dataset_id: str
    n_periods: int = Field(..., description="Unique time periods in the dataset.")
    n_geos: int
    n_channels: int
    date_start: Optional[datetime] = None
    date_end: Optional[datetime] = None
    channels: List[ChannelStats]
    kpi: Optional[KpiStats] = None
    controls: List[ControlStats]
    spend_correlation: Dict[str, Dict[str, float]] = Field(
        default_factory=dict,
        description=(
            "Pearson correlation of weekly spend between every channel pair. "
            "Values close to ±1 signal potential multicollinearity."
        ),
    )
    computed_at: datetime
