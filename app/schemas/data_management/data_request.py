"""Request schemas for ingesting or generating datasets."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.models.data_management.enums import Frequency, KpiType



class DummyDataRequest(BaseModel):
    """Payload for generating a realistic synthetic MMM dataset.

    All fields are optional — sending an empty body produces a default
    104-week, 2-geo, 6-channel dataset with known ground truth.
    """

    name: str = "Dummy MMM Dataset"
    description: Optional[str] = "Synthetic dataset with known ground truth."
    frequency: Frequency = Frequency.WEEKLY
    n_periods: int = Field(default=104, ge=4, le=520)
    start_date: Optional[datetime] = None
    geos: Optional[List[str]] = Field(
        default=None,
        description="Geo codes. If omitted, uses two default US regions.",
    )
    kpi_name: str = "revenue"
    currency: str = "USD"
    noise: float = Field(default=0.05, ge=0.0, le=1.0)
    seed: Optional[int] = None
