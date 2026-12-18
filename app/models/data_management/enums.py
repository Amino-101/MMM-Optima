"""Enumerations used by the data management module."""

from enum import Enum


class Frequency(str, Enum):
    """Time granularity of a dataset."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class MetricType(str, Enum):
    """The kind of value a data point carries.

    These are the standard MMM observation types. Spend / impressions
    feed Meridian's `media` tensor; revenue feeds the `kpi` tensor.
    """

    SPEND = "spend"
    IMPRESSIONS = "impressions"
    CLICKS = "clicks"
    CONVERSIONS = "conversions"
    REACH = "reach"
    FREQUENCY = "frequency"
    GRP = "grp"               # Gross Rating Points — TV currency
    OTHER = "other"


class KpiType(str, Enum):
    """KPI type, mirroring Meridian's `kpi_type` argument."""

    REVENUE = "revenue"
    NON_REVENUE = "non_revenue"


class ControlCategory(str, Enum):
    """Category of a control variable (non-media, exogenous)."""

    PRICE = "price"
    PROMO = "promo"
    DISTRIBUTION = "distribution"
    WEATHER = "weather"
    HOLIDAY = "holiday"
    COMPETITION = "competition"
    SEASONALITY = "seasonality"
    OTHER = "other"
