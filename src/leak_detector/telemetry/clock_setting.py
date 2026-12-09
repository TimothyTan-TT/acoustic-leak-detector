from pydantic import BaseModel, ConfigDict, Field

from leak_detector.telemetry.day_type import DayType


class ClockSetting(BaseModel):
    """The building clock: minutes after midnight (0 to 1439) and whether it is a weekday or the weekend."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    minute_of_day: int = Field(ge=0, le=24 * 60 - 1)
    day_type: DayType | None = None
    """Weekday or weekend. Left out when setting the clock, the day stays as it was."""
