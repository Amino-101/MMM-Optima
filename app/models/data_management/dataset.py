"""MongoDB document model for the top-level Dataset metadata."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import Field

from app.models.common.base import MongoDocument
from app.models.data_management.enums import Frequency, KpiType


DATASETS_COLLECTION = "datasets"


class DatasetModel(MongoDocument):
    """Top-level metadata for one dataset attached to a project.

    The actual time-series values live in three sibling collections:
    `data_points` (media), `controls` (non-media drivers) and
    `kpi_points` (the target). This document only describes them.
    """

    name: str
    project_id: str
    description: Optional[str] = None

    frequency: Frequency = Frequency.WEEKLY
    time_start: Optional[datetime] = None
    time_end: Optional[datetime] = None

    geos: List[str] = Field(default_factory=list)
    populations: dict[str, float] = Field(default_factory=dict)

    kpi_name: str = "revenue"
    kpi_type: KpiType = KpiType.REVENUE
    currency: Optional[str] = "USD"

    n_channels: int = 0
    n_data_points: int = 0

    raw_source: Optional[dict[str, Any]] = None
    schema_version: int = 1
