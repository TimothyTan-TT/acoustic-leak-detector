"""One sensor's recording for an event."""

import math

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SensorReading(BaseModel):
    """Raw samples from one sensor, normalised to the range -1 to 1."""

    model_config = ConfigDict(frozen=True)

    sensor_id: str = Field(min_length=1)
    position_m: float = Field(ge=0.0)
    sample_rate_hz: int = Field(gt=0)
    samples: list[float] = Field(min_length=1)

    @field_validator("samples")
    @classmethod
    def _finite(cls, value: list[float]) -> list[float]:
        """Reject NaN or infinite samples."""
        if not all(math.isfinite(sample) for sample in value):
            raise ValueError("samples must be finite numbers")
        return value
