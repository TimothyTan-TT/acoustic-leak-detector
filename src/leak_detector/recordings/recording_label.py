from pydantic import BaseModel, ConfigDict, Field

from leak_analysis import LeakKind, NoiseSource


class RecordingLabel(BaseModel):
    """What a person says an uploaded recording contains."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: LeakKind
    intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    noise_source: NoiseSource | None = None
    sensor_id: str | None = Field(default=None, max_length=100)
    pipe_id: str | None = Field(default=None, max_length=100)
    filename: str = Field(default="", max_length=255)
    notes: str = Field(default="", max_length=1000)
