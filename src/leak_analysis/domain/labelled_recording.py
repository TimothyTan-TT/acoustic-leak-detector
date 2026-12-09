"""A real recording that a person has labelled for training."""

from datetime import UTC, datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec


class LabelledRecording(BaseModel):
    """Metadata for one stored recording and the label a person gave it.

    ``intensity`` is the person's estimate of leak strength (0..1, small leaks
    up to 0.5). If left out for a leak, the middle of its range is used.
    """

    model_config = ConfigDict(frozen=True)

    recording_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    label: LeakKind
    intensity: float = Field(default=0.0, ge=0.0, le=1.0)
    noise_source: NoiseSource | None = None
    sensor_id: str | None = Field(default=None, max_length=100)
    pipe_id: str | None = Field(default=None, max_length=100)
    original_filename: str = Field(default="", max_length=255)
    notes: str = Field(default="", max_length=1000)
    sample_rate_hz: int = Field(gt=0)
    duration_s: float = Field(gt=0.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def default_intensity(cls, label: LeakKind) -> float:
        """Intensity to assume when a leak is labelled without one."""
        if label is LeakKind.SMALL_LEAK:
            return 0.25
        if label is LeakKind.LARGE_LEAK:
            return 0.75
        return 0.0

    @model_validator(mode="after")
    def _check(self) -> Self:
        """Reject labels that contradict their intensity or noise source (e.g. a small leak above 0.5)."""
        limit = ScenarioSpec.SMALL_LEAK_MAX_INTENSITY
        if self.label is LeakKind.SMALL_LEAK and not 0.0 < self.intensity <= limit:
            raise ValueError("a small leak needs 0 < intensity <= 0.5")
        if self.label is LeakKind.LARGE_LEAK and self.intensity <= limit:
            raise ValueError("a large leak needs intensity > 0.5")
        if not self.label.is_leak and self.intensity != 0.0:
            raise ValueError("only leaks have an intensity")
        if self.noise_source is not None and self.label is not LeakKind.BACKGROUND_NOISE:
            raise ValueError("noise_source is only valid for background_noise")
        return self
