from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from leak_detector.domain.sensor_kind import SensorKind


class SensorSpec(BaseModel):
    """A sensor as stored in an editable building layout."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sensor_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,24}$")
    label: str = Field(min_length=1, max_length=60)
    x: float = Field(ge=0, le=4000)
    y: float = Field(ge=0, le=4000)
    kind: SensorKind = SensorKind.SENSOR
    standby: bool = False
    """For a pump: kept ready but not running (a duty/standby pair)."""

    @model_validator(mode="after")
    def _standby_only_for_pumps(self) -> Self:
        """Reject standby on anything but a pump."""
        if self.standby and self.kind is not SensorKind.PUMP:
            raise ValueError(f"{self.sensor_id}: only a pump can be on standby")
        return self
