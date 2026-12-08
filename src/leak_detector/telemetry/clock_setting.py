from pydantic import BaseModel, ConfigDict, Field


class ClockSetting(BaseModel):
    """The building clock, as minutes after midnight (0 to 1439)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    minute_of_day: int = Field(ge=0, le=24 * 60 - 1)
