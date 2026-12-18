"""MongoDB document model for an MMM (Meridian) model."""

from datetime import datetime
from typing import Any, Optional

from pydantic import Field

from app.models.common.base import MongoDocument
from app.models.mmm_model.enums import ModelStatus


MODELS_COLLECTION = "mmm_models"


class MMModel(MongoDocument):
    """An MMM model trained on top of one or more datasets."""

    name: str
    project_id: str
    model_type: str = "meridian"
    parameters: dict[str, Any] = Field(default_factory=dict)
    training_metrics: dict[str, Any] = Field(default_factory=dict)
    status: ModelStatus = ModelStatus.PENDING
    is_active: bool = False
    trained_at: Optional[datetime] = None
