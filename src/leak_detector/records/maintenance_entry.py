from datetime import date

from pydantic import BaseModel, ConfigDict

from leak_detector.records.entry_source import EntrySource
from leak_detector.records.maintenance_kind import MaintenanceKind


class MaintenanceEntry(BaseModel):
    """One logged visit to a pipe, as stored."""

    model_config = ConfigDict(frozen=True)

    entry_id: int
    pipe_id: str
    performed_on: date
    kind: MaintenanceKind
    description: str
    technician: str
    cost_sgd: float | None
    leak_id: str | None
    """The repaired leak, for an entry logged when a leak was repaired."""
    source: EntrySource
