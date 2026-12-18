"""Enumerations used by the MMM model module."""

from enum import Enum


class ModelStatus(str, Enum):
    """Training / lifecycle status of an MMM model."""

    PENDING = "pending"
    TRAINING = "training"
    TRAINED = "trained"
    FAILED = "failed"
    ARCHIVED = "archived"


class DatasetRole(str, Enum):
    """How a dataset is used inside a model."""

    TARGET = "target"          # the KPI to model (e.g. sales)
    MEDIA = "media"            # paid media spend / activity
    CONTROL = "control"        # exogenous controls (weather, price, etc.)
