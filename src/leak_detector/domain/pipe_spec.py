from pydantic import BaseModel, ConfigDict, Field

from leak_detector.domain.pipe_material import PipeMaterial


class PipeSpec(BaseModel):
    """A pipe segment as stored in an editable building layout."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pipe_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,24}$")
    label: str = Field(min_length=1, max_length=60)
    start_sensor_id: str
    end_sensor_id: str
    length_m: float = Field(ge=0.5, le=500)
    material: PipeMaterial = PipeMaterial.COPPER
