"""MongoDB document model for a KPI (target) observation.

Kept in its own collection so the KPI tensor Meridian needs is
trivially extracted with a single filter on ``dataset_id``.
"""

from datetime import datetime

from app.models.common.base import MongoDocument


KPI_POINTS_COLLECTION = "kpi_points"


class KpiPointModel(MongoDocument):
    """One KPI observation: a (geo, date) → value tuple."""

    dataset_id: str
    geo: str
    date: datetime
    value: float
