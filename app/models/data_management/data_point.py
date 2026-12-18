"""MongoDB document model for a single media observation."""

from datetime import datetime

from app.models.common.base import MongoDocument


DATA_POINTS_COLLECTION = "data_points"


class DataPointModel(MongoDocument):
    """One media observation: a (channel, geo, date, metric) → value tuple."""

    dataset_id: str
    channel_id: str
    geo: str
    date: datetime
    metric_type: str
    value: float
