"""Description of the trained model, for display."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ModelInfo(BaseModel):
    """Facts about the classifier currently in use."""

    model_config = ConfigDict(frozen=True)

    model_type: str
    class_names: list[str]
    n_features: int
    n_training_samples: int
    validation_accuracy: float
    intensity_mae: float
    trained_at: datetime
    seed: int
    n_real_recordings: int = 0
    real_validation_accuracy: float | None = None
