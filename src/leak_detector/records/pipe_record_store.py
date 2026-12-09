import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from leak_detector.records.entry_source import EntrySource
from leak_detector.records.maintenance_entry import MaintenanceEntry
from leak_detector.records.new_maintenance_entry import NewMaintenanceEntry
from leak_detector.records.pipe_asset_details import PipeAssetDetails


class PipeRecordStore:
    """Keeps pipe asset details and maintenance history in a SQLite database.

    Two tables: ``pipe_records`` (one row per pipe) and ``maintenance_entries`` (any number per
    pipe). Rows are keyed by pipe id rather than tied to the building layout, so a pipe's history
    survives layout edits that keep its id. Without a path the database lives in memory, for tests.
    One connection is shared behind a lock, because FastAPI runs routes on a thread pool.
    """

    SCHEMA_VERSION = 1
    _MAX_ROW_ID = 2**63 - 1
    _DETAIL_COLUMNS = (
        "installed_on",
        "diameter_mm",
        "pressure_rating_bar",
        "condition",
        "inspection_interval_months",
        "notes",
    )
    _SCHEMA = """
        CREATE TABLE IF NOT EXISTS pipe_records (
            pipe_id TEXT PRIMARY KEY,
            installed_on TEXT,
            diameter_mm INTEGER,
            pressure_rating_bar REAL,
            condition TEXT NOT NULL,
            inspection_interval_months INTEGER NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            demo_details INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS maintenance_entries (
            entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
            pipe_id TEXT NOT NULL REFERENCES pipe_records (pipe_id) ON DELETE CASCADE,
            performed_on TEXT NOT NULL,
            kind TEXT NOT NULL,
            description TEXT NOT NULL,
            technician TEXT NOT NULL DEFAULT '',
            cost_sgd REAL,
            leak_id TEXT,
            source TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS maintenance_by_pipe ON maintenance_entries (pipe_id, performed_on);
    """

    def __init__(self, path: Path | None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(":memory:" if path is None else str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript(self._SCHEMA)
            self._db.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")

    def details(self, pipe_id: str) -> tuple[PipeAssetDetails, bool] | None:
        """The pipe's details and whether they are still demo seed values; None if the pipe has no record."""
        with self._lock:
            row = self._db.execute("SELECT * FROM pipe_records WHERE pipe_id = ?", (pipe_id,)).fetchone()
        if row is None:
            return None
        details = PipeAssetDetails.model_validate({column: row[column] for column in self._DETAIL_COLUMNS})
        return details, bool(row["demo_details"])

    def save_details(self, pipe_id: str, details: PipeAssetDetails, *, demo: bool = False) -> None:
        """Create or replace the pipe's details."""
        values = details.model_dump(mode="json")
        columns = ", ".join(self._DETAIL_COLUMNS)
        placeholders = ", ".join("?" for _ in self._DETAIL_COLUMNS)
        updates = ", ".join(f"{c} = excluded.{c}" for c in (*self._DETAIL_COLUMNS, "demo_details", "updated_at"))
        with self._lock, self._db:
            self._db.execute(
                # Only the fixed column names above are formatted in; every value goes in as a parameter.
                f"INSERT INTO pipe_records (pipe_id, {columns}, demo_details, updated_at) "
                f"VALUES (?, {placeholders}, ?, ?) ON CONFLICT (pipe_id) DO UPDATE SET {updates}",
                (pipe_id, *(values[c] for c in self._DETAIL_COLUMNS), int(demo), self._now()),
            )

    def add_entry(
        self, pipe_id: str, entry: NewMaintenanceEntry, source: EntrySource, leak_id: str | None = None
    ) -> MaintenanceEntry:
        """Log a visit against a pipe that has a record, and return it as stored."""
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO maintenance_entries "
                "(pipe_id, performed_on, kind, description, technician, cost_sgd, leak_id, source, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    pipe_id,
                    entry.performed_on.isoformat(),
                    entry.kind.value,
                    entry.description,
                    entry.technician,
                    entry.cost_sgd,
                    leak_id,
                    source.value,
                    self._now(),
                ),
            )
            entry_id = cursor.lastrowid
        if entry_id is None:  # pragma: no cover - SQLite always gives an INSERT a row id
            raise sqlite3.DatabaseError("the new maintenance entry has no id")
        return MaintenanceEntry(
            entry_id=entry_id,
            pipe_id=pipe_id,
            leak_id=leak_id,
            source=source,
            **entry.model_dump(exclude={"condition_after"}),
        )

    def entries(self, pipe_id: str) -> list[MaintenanceEntry]:
        """The pipe's maintenance history, newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM maintenance_entries WHERE pipe_id = ? ORDER BY performed_on DESC, entry_id DESC",
                (pipe_id,),
            ).fetchall()
        return [MaintenanceEntry.model_validate(dict(row)) for row in rows]  # created_at is ignored

    def delete_entry(self, pipe_id: str, entry_id: int) -> bool:
        """Delete one of the pipe's entries; False if it has no such entry."""
        if not 0 < entry_id <= self._MAX_ROW_ID:
            return False  # SQLite row ids are positive 64-bit integers; a larger number can't even be looked up
        with self._lock, self._db:
            cursor = self._db.execute(
                "DELETE FROM maintenance_entries WHERE pipe_id = ? AND entry_id = ?", (pipe_id, entry_id)
            )
        return cursor.rowcount > 0

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            self._db.close()

    @staticmethod
    def _now() -> str:
        """The current time as an ISO 8601 UTC timestamp."""
        return datetime.now(UTC).isoformat(timespec="seconds")
