"""Enumerations used by the forecasting & optimization module."""

from enum import Enum


class OptimizationType(str, Enum):
    """Kind of budget optimization being performed."""

    MAXIMIZE_KPI = "maximize_kpi"
    MINIMIZE_SPEND = "minimize_spend"
    TARGET_KPI = "target_kpi"
