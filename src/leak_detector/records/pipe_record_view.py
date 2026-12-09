from datetime import date

from pydantic import BaseModel, ConfigDict

from leak_detector.records.maintenance_entry import MaintenanceEntry
from leak_detector.records.pipe_asset_details import PipeAssetDetails


class PipeRecordView(BaseModel):
    """Everything the dashboard shows about one pipe's upkeep: its details, key dates and latest history."""

    model_config = ConfigDict(frozen=True)

    pipe_id: str
    details: PipeAssetDetails
    last_inspected: date | None
    last_maintained: date | None
    """The latest hands-on work (repair, replacement, flushing...); inspections don't count."""
    next_inspection_due: date | None
    """The last inspection (or the install date) plus the inspection interval."""
    inspection_overdue: bool
    age_years: float | None
    leak_repairs: int
    demo_details: bool
    """True while the details are still the demo seed's guesses, not edited by anyone."""
    entries: list[MaintenanceEntry]
    """Newest first, at most ``PipeRecordService.SHOWN_ENTRIES`` of them; the dates above count every entry."""
    entry_count: int
    """How many entries the pipe has in all, so the dashboard can say when older ones are not shown."""
