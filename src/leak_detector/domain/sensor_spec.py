from pydantic import BaseModel, ConfigDict, Field


class SensorSpec(BaseModel):
    """A sensor as stored in an editable building layout."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sensor_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,24}$")
    label: str = Field(min_length=1, max_length=60)
    x: float = Field(ge=0, le=4000)
    y: float = Field(ge=0, le=4000)
