"""Create / iterate / result schemas for the MMM model module."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from app.models.mmm_model.enums import DatasetRole, ModelStatus
from app.schemas.mmm_model.parameters import ModelConfig, ModelParameters


class ModelDatasetBinding(BaseModel):
    """Binding of a dataset to a role inside a model."""

    dataset_id: str
    role: DatasetRole


class ModelRunCreate(BaseModel):
    """Payload for creating and (optionally) immediately fitting a new MMM run."""

    name: str = Field(min_length=1, max_length=128)
    project_id: str = Field(default="", description="Set automatically from the URL path parameter.")
    dataset_id: str = Field(description="Primary dataset to fit the model on")
    config: ModelConfig = Field(default_factory=ModelConfig)
    auto_fit: bool = Field(default=True, description="Start fitting immediately after creation")


class ModelRunIterateRequest(BaseModel):
    """Re-train an existing run with updated config or a new dataset."""

    config: Optional[ModelConfig] = None
    dataset_id: Optional[str] = Field(default=None, description="Switch to a different dataset")


# ---------------------------------------------------------------------------
# Legacy schemas (kept for backward-compatibility with old /models/train route)
# ---------------------------------------------------------------------------

class ModelCreate(BaseModel):
    """Legacy payload for creating and training a new MMM model."""

    name: str = Field(min_length=1, max_length=128)
    project_id: str
    datasets: List[ModelDatasetBinding]
    parameters: ModelParameters = Field(default_factory=ModelParameters)


class ModelIterateRequest(BaseModel):
    """Legacy payload for iterating an existing model."""

    parameters: Optional[ModelParameters] = None
    add_datasets: List[ModelDatasetBinding] = Field(default_factory=list)
    remove_dataset_ids: List[str] = Field(default_factory=list)


class ModelResultResponse(BaseModel):
    """Legacy trained model summary."""

    id: str
    name: str
    project_id: str
    status: ModelStatus
    is_active: bool
    parameters: dict[str, Any] = Field(default_factory=dict)
    training_metrics: dict[str, Any] = Field(default_factory=dict)
    coefficients: dict[str, Any] = Field(default_factory=dict)
    contributions: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    trained_at: Optional[datetime] = None

    model_config = {"protected_namespaces": ()}
