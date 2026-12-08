from pydantic import BaseModel, ConfigDict


class TapReading(BaseModel):
    """Whether a tap is running this building minute, and how fast."""

    model_config = ConfigDict(frozen=True)

    tap_id: str
    open: bool
    flow_lpm: float
