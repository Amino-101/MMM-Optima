"""Forecast & optimisation MongoDB document models."""

from app.models.forecasting.enums import OptimizationType
from app.models.forecasting.forecast import FORECASTS_COLLECTION, Forecast
from app.models.forecasting.optimization import OPTIMIZATIONS_COLLECTION, Optimization
from app.models.forecasting.scenario import SCENARIOS_COLLECTION, Scenario

__all__ = [
    "FORECASTS_COLLECTION",
    "Forecast",
    "OPTIMIZATIONS_COLLECTION",
    "Optimization",
    "OptimizationType",
    "SCENARIOS_COLLECTION",
    "Scenario",
]
