from pydantic import BaseModel, ConfigDict


class FlowSample(BaseModel):
    """One building minute of water flow: what the supply meter saw and what the tap meters billed."""

    model_config = ConfigDict(frozen=True)

    minute: int
    minute_of_day: int
    """Building clock, 0 to 1439 (00:00 to 23:59)."""
    supply_lpm: float
    metered_lpm: float
