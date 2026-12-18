"""Join document binding a dataset to a model with a specific role."""

from app.models.common.base import MongoDocument
from app.models.mmm_model.enums import DatasetRole


MODEL_DATASETS_COLLECTION = "model_datasets"


class ModelDataset(MongoDocument):
    """Binding of a dataset to a model with a specific role."""

    model_id: str
    dataset_id: str
    role: DatasetRole
