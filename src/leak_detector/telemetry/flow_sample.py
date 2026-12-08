from pydantic import BaseModel, ConfigDict


class FlowSample(BaseModel):
    """One building minute of water flow: what the supply meter saw and what the tap meters billed."""

    model_config = ConfigDict(frozen=True)

    minute: int
    supply_lpm: float
    metered_lpm: float
