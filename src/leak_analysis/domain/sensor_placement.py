"""Location of a sensor along a pipe run."""

from pydantic import BaseModel, ConfigDict, Field


class SensorPlacement(BaseModel):
    """A sensor and its distance, in metres, from the start of the pipe run."""

    model_config = ConfigDict(frozen=True)

    sensor_id: str = Field(min_length=1)
    position_m: float = Field(ge=0.0)
