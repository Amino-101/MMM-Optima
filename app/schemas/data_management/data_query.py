"""Query parameters and visualization payloads for data exploration."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class DataQueryParams(BaseModel):
    """Filter parameters used when querying data points for visualization."""

    channel_id: Optional[str] = None
    group_id: Optional[str] = None
    geo: Optional[str] = None
    metric_type: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    axes: List[str] = Field(
        default_factory=lambda: ["time"],
        description="Any of: 'time', 'channel', 'group', 'geo'.",
    )


class DataVisualizationResponse(BaseModel):
    """Chart-ready payload returned to the frontend."""

    dataset_id: str
    axes: List[str]
    series: dict[str, Any]
    summary: dict[str, Any] = Field(default_factory=dict)
