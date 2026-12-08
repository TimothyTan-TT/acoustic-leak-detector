from pydantic import BaseModel, ConfigDict, Field


class PipeLocation(BaseModel):
    """A point on a pipe segment, ``offset_m`` metres from the segment's start sensor."""

    model_config = ConfigDict(frozen=True)

    pipe_id: str
    offset_m: float = Field(ge=0)
