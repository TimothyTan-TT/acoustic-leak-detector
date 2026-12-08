from pydantic import BaseModel, ConfigDict


class ModelDescription(BaseModel):
    """Facts about the trained sound classifier, shown on the dashboard."""

    model_config = ConfigDict(frozen=True)

    model_type: str
    validation_accuracy: float | None
    n_training_samples: int | None
    class_names: list[str]
