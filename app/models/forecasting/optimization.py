"""MongoDB document model for budget-allocation optimizations."""

from typing import Any

from pydantic import Field

from app.models.common.base import MongoDocument
from app.models.forecasting.enums import OptimizationType


OPTIMIZATIONS_COLLECTION = "optimizations"


class Optimization(MongoDocument):
    """A budget-allocation optimization run for a trained model."""

    model_id: str
    optimization_type: OptimizationType
    constraints: dict[str, Any] = Field(default_factory=dict)
    results: dict[str, Any] = Field(default_factory=dict)
