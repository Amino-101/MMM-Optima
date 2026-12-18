"""Dataset response schemas."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from app.models.data_management.enums import Frequency, KpiType


class DatasetResponse(BaseModel):
    """Public dataset metadata returned by the API."""

    id: str
    name: str
    project_id: str
    description: Optional[str] = None

    frequency: Frequency
    time_start: Optional[datetime] = None
    time_end: Optional[datetime] = None

    geos: List[str] = Field(default_factory=list)
    populations: dict[str, float] = Field(default_factory=dict)

    kpi_name: str
    kpi_type: KpiType
    currency: Optional[str] = None

    n_channels: int = 0
    #: Derived channels are counted separately and deliberately: one is an
    #: analytical artefact, not another media channel, so folding it into
    #: `n_channels` made an enriched dataset report more channels than it has.
    n_derived_channels: int = 0
    n_data_points: int = 0

    raw_source: Optional[dict[str, Any]] = None
    schema_version: int = 1

    created_at: datetime
    updated_at: Optional[datetime] = None


class DatasetSummary(BaseModel):
    """Compact dataset row used in list endpoints."""

    id: str
    name: str
    project_id: str
    frequency: Frequency
    time_start: Optional[datetime] = None
    time_end: Optional[datetime] = None
    n_channels: int = 0
    n_derived_channels: int = 0
    n_data_points: int = 0
    created_at: datetime
