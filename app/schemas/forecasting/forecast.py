"""Schemas for the forecasting endpoints."""

from datetime import datetime
from typing import Any, List

from pydantic import BaseModel, Field


class ForecastRequest(BaseModel):
    """Payload for generating a forward-looking forecast."""

    forecast_start: datetime
    forecast_end: datetime
    future_media: dict[str, List[float]] = Field(
        default_factory=dict,
        description="Per-channel future spend / activity over the horizon.",
    )
    interval_levels: List[float] = Field(default_factory=lambda: [0.8, 0.95])


class ForecastResponse(BaseModel):
    """Forecast payload returned to the client."""

    id: str
    model_id: str
    forecast_start: datetime
    forecast_end: datetime
    forecast_data: List[dict[str, Any]] = Field(default_factory=list)
    prediction_intervals: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    model_config = {"protected_namespaces": ()}
