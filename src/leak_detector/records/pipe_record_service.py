import calendar
import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import date

from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.records.demo_record_seeder import DemoRecordSeeder
from leak_detector.records.entry_source import EntrySource
from leak_detector.records.maintenance_kind import MaintenanceKind
from leak_detector.records.new_maintenance_entry import NewMaintenanceEntry
from leak_detector.records.pipe_asset_details import PipeAssetDetails
from leak_detector.records.pipe_record_store import PipeRecordStore
from leak_detector.records.pipe_record_view import PipeRecordView
from leak_detector.service.active_leak import ActiveLeak

logger = logging.getLogger(__name__)


class PipeRecordService:
    """Pipe asset records and maintenance history, for the pipe details panel.

    Checks pipe ids against the live building (``KeyError`` for one that isn't in it), gives a
    pipe its starting record the first time it is asked for (demo data from the seeder, or blank
    details without one), works out the key dates, and logs every leak repair as maintenance.
    """

    SHOWN_ENTRIES = 100
    """Newest entries sent with a record. Every repair is logged, so a busy pipe's history keeps growing."""

    def __init__(
        self,
        store: PipeRecordStore,
        network: Callable[[], PipeNetwork],
        *,
        seeder: DemoRecordSeeder | None = None,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._store = store
        self._network = network
        self._seeder = seeder
        self._today = today
        self._lock = threading.Lock()  # so two first visits to a pipe don't both seed it

    def record(self, pipe_id: str) -> PipeRecordView:
        """The pipe's details, key dates and maintenance history."""
        network = self._network()
        pipe = network.pipe(pipe_id)
        with self._lock:
            self._ensure(network, pipe)
            return self._view(pipe_id)

    def update_details(self, pipe_id: str, details: PipeAssetDetails) -> PipeRecordView:
        """Replace the pipe's details; they stop counting as demo data."""
        network = self._network()
        pipe = network.pipe(pipe_id)
        with self._lock:
            self._ensure(network, pipe)
            self._store.save_details(pipe_id, details)
            return self._view(pipe_id)

    def add_entry(self, pipe_id: str, entry: NewMaintenanceEntry) -> PipeRecordView:
        """Log an operator's visit, and take its condition_after (if any) as the pipe's condition."""
        network = self._network()
        pipe = network.pipe(pipe_id)
        with self._lock:
            self._ensure(network, pipe)
            self._store.add_entry(pipe_id, entry, EntrySource.OPERATOR)
            if entry.condition_after is not None:
                details, _ = self._details(pipe_id)
                self._store.save_details(pipe_id, details.model_copy(update={"condition": entry.condition_after}))
            return self._view(pipe_id)

    def delete_entry(self, pipe_id: str, entry_id: int) -> PipeRecordView | None:
        """Delete one of the pipe's entries; None if the pipe has no such entry."""
        self._network().pipe(pipe_id)
        with self._lock:
            if not self._store.delete_entry(pipe_id, entry_id):
                return None
            return self._view(pipe_id)

    def log_leak_repair(self, leak: ActiveLeak) -> None:
        """Record a repaired leak as maintenance on its pipe. Never raises: a repair must not fail over its log."""
        network = self._network()
        try:
            pipe = network.pipe(leak.location.pipe_id)
            where = f"at {network.tap(leak.tap_id).label}" if leak.tap_id else None
        except KeyError:
            return  # the pipe or tap left the building in an edit
        where = where or f"{leak.location.offset_m:.1f} m from {pipe.start_sensor_id}"
        reported = f"work order {leak.work_order}" if leak.work_order else "not reported by the AI"
        cause = f", caused by an {leak.cause}" if leak.cause else ""
        entry = NewMaintenanceEntry(
            performed_on=self._today(),
            kind=MaintenanceKind.LEAK_REPAIR,
            description=(
                f"Leak repaired {where} ({reported}{cause}): "
                f"{leak.flow_lpm:g} L/min, {round(leak.water_lost_l):,} L lost"
            ),
        )
        try:
            with self._lock:
                self._ensure(network, pipe)
                self._store.add_entry(pipe.pipe_id, entry, EntrySource.SYSTEM, leak_id=leak.leak_id)
        except sqlite3.Error:
            logger.exception("Could not log the repair of leak %s", leak.leak_id)

    def _ensure(self, network: PipeNetwork, pipe: Pipe) -> None:
        """Give a pipe without a record its starting one."""
        if self._store.details(pipe.pipe_id) is not None:
            return
        if self._seeder is None:
            self._store.save_details(pipe.pipe_id, PipeAssetDetails())
            return
        today = self._today()
        start, end = network.sensor(pipe.start_sensor_id), network.sensor(pipe.end_sensor_id)
        riser = abs(start.x - end.x) < abs(start.y - end.y)  # drawn upright: it climbs between floors
        details = self._seeder.details(pipe, riser=riser, today=today)
        self._store.save_details(pipe.pipe_id, details, demo=True)
        for entry in self._seeder.history(pipe, details, today=today):
            self._store.add_entry(pipe.pipe_id, entry, EntrySource.DEMO)

    def _details(self, pipe_id: str) -> tuple[PipeAssetDetails, bool]:
        """The stored details of a pipe that has a record."""
        stored = self._store.details(pipe_id)
        if stored is None:  # pragma: no cover - callers ensure the record first
            raise KeyError(pipe_id)
        return stored

    def _view(self, pipe_id: str) -> PipeRecordView:
        """Assemble the pipe's record with its derived dates."""
        details, demo = self._details(pipe_id)
        entries = self._store.entries(pipe_id)
        today = self._today()
        last_inspected = max((e.performed_on for e in entries if e.kind is MaintenanceKind.INSPECTION), default=None)
        last_maintained = max((e.performed_on for e in entries if e.kind.is_work), default=None)
        counted_from = last_inspected or details.installed_on
        due = None if counted_from is None else self._add_months(counted_from, details.inspection_interval_months)
        return PipeRecordView(
            pipe_id=pipe_id,
            details=details,
            last_inspected=last_inspected,
            last_maintained=last_maintained,
            next_inspection_due=due,
            inspection_overdue=due is not None and due < today,
            age_years=None if details.installed_on is None else round((today - details.installed_on).days / 365.25, 1),
            leak_repairs=sum(e.kind is MaintenanceKind.LEAK_REPAIR for e in entries),
            demo_details=demo,
            entries=entries[: self.SHOWN_ENTRIES],
            entry_count=len(entries),
        )

    @staticmethod
    def _add_months(start: date, months: int) -> date:
        """The same day ``months`` later, or the month's last day when it is shorter (31 Jan + 1 = 28/29 Feb)."""
        index = start.month - 1 + months
        year, month = start.year + index // 12, index % 12 + 1
        return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))
