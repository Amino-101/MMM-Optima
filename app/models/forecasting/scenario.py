"""MongoDB document model for named MMM scenarios."""

from typing import Any, Dict

from pydantic import Field

from app.models.common.base import MongoDocument

SCENARIOS_COLLECTION = "scenarios"


class Scenario(MongoDocument):
    """A named, persisted simulation scenario for a trained MMM run."""

    run_id: str
    name: str
    description: str | None = None
    n_periods: int
    spend_plan: Dict[str, float] = Field(default_factory=dict)  # channel_id → spend/period
    result: Dict[str, Any] = Field(default_factory=dict)
