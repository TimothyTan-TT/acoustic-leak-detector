from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from leak_detector.records.latest_date import LatestDate
from leak_detector.records.maintenance_kind import MaintenanceKind
from leak_detector.records.pipe_condition import PipeCondition


class NewMaintenanceEntry(BaseModel):
    """A maintenance or inspection visit to log against a pipe."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    performed_on: date
    kind: MaintenanceKind
    description: str = Field(min_length=1, max_length=1000)
    technician: str = Field(default="", max_length=120)
    cost_sgd: float | None = Field(default=None, ge=0, le=1_000_000)
    condition_after: PipeCondition | None = None
    """The pipe's condition after the visit; given, it becomes the pipe's recorded condition."""

    @field_validator("performed_on")
    @classmethod
    def _not_in_future(cls, value: date) -> date:
        """Work can only be logged once it has been done."""
        if value > LatestDate.today_anywhere():
            raise ValueError("performed_on cannot be in the future")
        return value

    @field_validator("description", "technician", mode="before")
    @classmethod
    def _trimmed(cls, value: object) -> object:
        """Drop surrounding spaces first, so a description of only spaces fails its minimum length."""
        return value.strip() if isinstance(value, str) else value
