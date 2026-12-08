from datetime import datetime

from pydantic import BaseModel, ConfigDict

from leak_detector.recordings.retrain_state import RetrainState


class RetrainStatus(BaseModel):
    """Progress and outcome of the latest retraining run."""

    model_config = ConfigDict(frozen=True)

    state: RetrainState
    started_at: datetime | None = None
    finished_at: datetime | None = None
    n_recordings: int = 0
    validation_accuracy: float | None = None
    real_validation_accuracy: float | None = None
    message: str = ""
