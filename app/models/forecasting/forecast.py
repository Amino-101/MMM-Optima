"""MongoDB document model for forecasts."""

from datetime import datetime
from typing import Any, List

from pydantic import Field

from app.models.common.base import MongoDocument


FORECASTS_COLLECTION = "forecasts"


class Forecast(MongoDocument):
    """A forward-looking prediction produced by a trained MMM model."""

    model_id: str
    forecast_start: datetime
    forecast_end: datetime
    forecast_data: List[dict[str, Any]] = Field(default_factory=list)
    prediction_intervals: dict[str, Any] = Field(default_factory=dict)
