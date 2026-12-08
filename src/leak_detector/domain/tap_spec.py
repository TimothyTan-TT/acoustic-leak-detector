from pydantic import BaseModel, ConfigDict, Field


class TapSpec(BaseModel):
    """A tap outlet on a pipe, as stored in an editable building layout."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tap_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,24}$")
    label: str = Field(min_length=1, max_length=60)
    pipe_id: str
    position_fraction: float = Field(ge=0.0, le=1.0)
    """Where along the pipe, from its start sensor (0) to its end sensor (1)."""
