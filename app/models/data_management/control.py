"""MongoDB document model for a control variable observation.

Controls are the **non-media** drivers Meridian uses to explain KPI
variation: price, promotions, distribution, weather, holidays,
competitor activity, seasonality flags, etc.
"""

from datetime import datetime

from app.models.common.base import MongoDocument


CONTROLS_COLLECTION = "controls"


class ControlModel(MongoDocument):
    """One control observation: a (control_name, geo, date) → value tuple."""

    dataset_id: str
    name: str
    category: str
    geo: str
    date: datetime
    value: float
