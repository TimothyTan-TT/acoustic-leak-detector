"""A set of simultaneous recordings from sensors on one pipe run."""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from leak_analysis.domain.sensor_reading import SensorReading


class SensorEvent(BaseModel):
    """Recordings captured together when a sensor reports unusual sound."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(min_length=1)
    pipe_id: str = Field(min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    readings: list[SensorReading] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_sensors(self) -> "SensorEvent":
        """Reject an event that lists the same sensor twice."""
        ids = [reading.sensor_id for reading in self.readings]
        if len(ids) != len(set(ids)):
            raise ValueError("each sensor may appear only once per event")
        return self
