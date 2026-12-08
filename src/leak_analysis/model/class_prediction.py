"""Classifier output for one event."""

from pydantic import BaseModel, ConfigDict

from leak_analysis.domain.leak_kind import LeakKind


class ClassPrediction(BaseModel):
    """Predicted class, its probabilities and the predicted leak intensity."""

    model_config = ConfigDict(frozen=True)

    label: LeakKind
    probabilities: dict[LeakKind, float]
    intensity: float

    @property
    def confidence(self) -> float:
        """Probability of the predicted class."""
        return self.probabilities[self.label]
