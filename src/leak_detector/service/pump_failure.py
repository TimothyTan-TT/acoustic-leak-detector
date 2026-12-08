from pydantic import BaseModel, ConfigDict


class PumpFailure(BaseModel):
    """A pump that broke, and the standby pump that took over (None if no pump was left to run)."""

    model_config = ConfigDict(frozen=True)

    failed_pump_id: str
    takeover_pump_id: str | None
