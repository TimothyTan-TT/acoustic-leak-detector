from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from leak_detector.records.latest_date import LatestDate
from leak_detector.records.pipe_condition import PipeCondition


class PipeAssetDetails(BaseModel):
    """The facts kept about one pipe that an operator can edit: when it went in, its size and rating, its condition."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    installed_on: date | None = None
    diameter_mm: int | None = Field(default=None, ge=6, le=1000)
    pressure_rating_bar: float | None = Field(default=None, gt=0, le=100)
    condition: PipeCondition = PipeCondition.GOOD
    inspection_interval_months: int = Field(default=12, ge=1, le=120)
    """How often the pipe should be inspected; the next due date counts from the last inspection."""
    notes: str = Field(default="", max_length=2000)

    @field_validator("installed_on")
    @classmethod
    def _not_in_future(cls, value: date | None) -> date | None:
        """A pipe cannot have been installed after today."""
        if value is not None and value > LatestDate.today_anywhere():
            raise ValueError("installed_on cannot be in the future")
        return value
