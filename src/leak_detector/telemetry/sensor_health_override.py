from pydantic import BaseModel, ConfigDict, Field


class SensorHealthOverride(BaseModel):
    """Battery and signal the operator set by hand for one sensor. None leaves that value automatic."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    battery_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    signal_dbm: float | None = Field(default=None, ge=-120.0, le=-30.0)

    @property
    def is_automatic(self) -> bool:
        return self.battery_pct is None and self.signal_dbm is None
