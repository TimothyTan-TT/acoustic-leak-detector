from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.records.demo_record_seeder import DemoRecordSeeder
from leak_detector.records.entry_source import EntrySource
from leak_detector.records.latest_date import LatestDate
from leak_detector.records.maintenance_kind import MaintenanceKind
from leak_detector.records.new_maintenance_entry import NewMaintenanceEntry
from leak_detector.records.pipe_asset_details import PipeAssetDetails
from leak_detector.records.pipe_condition import PipeCondition
from leak_detector.records.pipe_record_service import PipeRecordService
from leak_detector.records.pipe_record_store import PipeRecordStore
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.simulation_request import SimulationRequest

TODAY = date(2026, 6, 15)


def visit(kind: MaintenanceKind, performed_on: date, **extra: object) -> NewMaintenanceEntry:
    return NewMaintenanceEntry.model_validate(
        {"performed_on": performed_on, "kind": kind, "description": f"{kind} visit", **extra}
    )


@pytest.fixture
def records(service: MonitoringService) -> PipeRecordService:
    """Blank records (no demo seed) on an in-memory database, with a fixed 'today'."""
    return PipeRecordService(PipeRecordStore(None), lambda: service.network, today=lambda: TODAY)


def test_store_keeps_records_in_a_file_across_restarts(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "records.sqlite3"
    store = PipeRecordStore(path)
    details = PipeAssetDetails(installed_on=date(2015, 3, 1), diameter_mm=54, condition=PipeCondition.FAIR)
    store.save_details("P-1", details)
    store.add_entry("P-1", visit(MaintenanceKind.REPAIR, date(2024, 1, 2), cost_sgd=120), EntrySource.OPERATOR)
    store.close()

    reopened = PipeRecordStore(path)
    assert reopened.details("P-1") == (details, False)
    [entry] = reopened.entries("P-1")
    assert (entry.kind, entry.cost_sgd, entry.source) == (MaintenanceKind.REPAIR, 120, EntrySource.OPERATOR)
    assert reopened.details("P-2") is None


def test_entries_are_newest_first_and_can_be_deleted() -> None:
    store = PipeRecordStore(None)
    store.save_details("P-1", PipeAssetDetails())
    old = store.add_entry("P-1", visit(MaintenanceKind.FLUSHING, date(2020, 1, 1)), EntrySource.OPERATOR)
    new = store.add_entry("P-1", visit(MaintenanceKind.INSPECTION, date(2025, 1, 1)), EntrySource.OPERATOR)
    assert [e.entry_id for e in store.entries("P-1")] == [new.entry_id, old.entry_id]
    assert store.delete_entry("P-1", old.entry_id)
    assert not store.delete_entry("P-1", old.entry_id)
    assert not store.delete_entry("P-2", new.entry_id)  # an entry only belongs to its own pipe
    assert [e.entry_id for e in store.entries("P-1")] == [new.entry_id]


def test_a_new_pipe_starts_blank_without_a_seeder(records: PipeRecordService) -> None:
    view = records.record("P-RISER-1")
    assert view.details == PipeAssetDetails()
    assert view.entries == []
    assert (view.last_inspected, view.last_maintained, view.next_inspection_due) == (None, None, None)
    assert not view.inspection_overdue
    assert not view.demo_details


def test_unknown_pipe_is_a_key_error(records: PipeRecordService) -> None:
    with pytest.raises(KeyError):
        records.record("nope")


def test_key_dates(records: PipeRecordService) -> None:
    records.update_details("P-L1-W", PipeAssetDetails(installed_on=date(2016, 6, 15), inspection_interval_months=12))
    view = records.record("P-L1-W")
    assert view.age_years == 10.0
    assert view.next_inspection_due == date(2017, 6, 15)  # never inspected: counted from the install date
    assert view.inspection_overdue

    records.add_entry("P-L1-W", visit(MaintenanceKind.REPAIR, date(2025, 9, 1)))
    view = records.add_entry("P-L1-W", visit(MaintenanceKind.INSPECTION, date(2026, 1, 31)))
    assert view.last_inspected == date(2026, 1, 31)
    assert view.last_maintained == date(2025, 9, 1)  # an inspection is not maintenance work
    assert view.next_inspection_due == date(2027, 1, 31)
    assert not view.inspection_overdue


def test_due_date_keeps_to_the_end_of_a_short_month(records: PipeRecordService) -> None:
    records.update_details("P-L1-W", PipeAssetDetails(inspection_interval_months=1))
    view = records.add_entry("P-L1-W", visit(MaintenanceKind.INSPECTION, date(2024, 1, 31)))
    assert view.next_inspection_due == date(2024, 2, 29)


def test_condition_after_a_visit_becomes_the_pipes_condition(records: PipeRecordService) -> None:
    view = records.add_entry(
        "P-L1-W", visit(MaintenanceKind.INSPECTION, TODAY, condition_after=PipeCondition.POOR, technician="  Ana ")
    )
    assert view.details.condition is PipeCondition.POOR
    assert view.entries[0].technician == "Ana"


def test_delete_entry(records: PipeRecordService) -> None:
    view = records.add_entry("P-L1-W", visit(MaintenanceKind.FLUSHING, TODAY))
    entry_id = view.entries[0].entry_id
    assert records.delete_entry("P-L1-W", entry_id) is not None
    assert records.delete_entry("P-L1-W", entry_id) is None


def test_demo_seed_is_stable_labelled_and_sized_by_pipe(service: MonitoringService) -> None:
    def seeded() -> PipeRecordService:
        return PipeRecordService(
            PipeRecordStore(None), lambda: service.network, seeder=DemoRecordSeeder(), today=lambda: TODAY
        )

    riser, branch = seeded().record("P-RISER-1"), seeded().record("P-L1-W")
    assert riser == seeded().record("P-RISER-1")  # the same pipe always gets the same demo record
    assert riser.demo_details
    assert riser.details.diameter_mm is not None
    assert branch.details.diameter_mm is not None
    assert riser.details.diameter_mm > branch.details.diameter_mm  # risers feed the branches
    assert riser.last_inspected is not None
    assert all(e.source is EntrySource.DEMO and e.performed_on <= TODAY for e in riser.entries)

    records = seeded()
    records.record("P-L1-W")
    edited = records.update_details("P-L1-W", PipeAssetDetails(diameter_mm=32))
    assert not edited.demo_details
    assert edited.entries  # editing the details keeps the history


def test_repairing_a_leak_logs_it_on_its_pipe(service: MonitoringService, records: PipeRecordService) -> None:
    service.add_repair_listener(records.log_leak_repair)
    first = service.simulate(SimulationRequest(event_type="leak", pipe_id="P-L1-W", position_fraction=0.5))
    assert service.repair_leak(first.event_id)
    assert not service.repair_leak(first.event_id)  # a second repair of the same leak logs nothing

    [entry] = records.record("P-L1-W").entries
    assert (entry.kind, entry.source, entry.leak_id) == (
        MaintenanceKind.LEAK_REPAIR,
        EntrySource.SYSTEM,
        first.event_id,
    )
    assert entry.performed_on == TODAY
    assert "L/min" in entry.description

    service.simulate(SimulationRequest(event_type="leak", pipe_id="P-L1-W", position_fraction=0.2))
    service.simulate(SimulationRequest(event_type="leak", pipe_id="P-RISER-1", position_fraction=0.5))
    assert service.repair_all_leaks() == 2
    assert records.record("P-L1-W").leak_repairs == 2
    assert records.record("P-L1-W").last_maintained == TODAY
    assert records.record("P-RISER-1").leak_repairs == 1


def test_a_failing_log_never_blocks_a_repair(service: MonitoringService, network: PipeNetwork) -> None:
    store = PipeRecordStore(None)
    records = PipeRecordService(store, lambda: network, today=lambda: TODAY)
    service.add_repair_listener(records.log_leak_repair)
    store.close()  # every database call now fails
    leak = service.simulate(SimulationRequest(event_type="leak", pipe_id="P-L1-W"))
    assert service.repair_leak(leak.event_id)


@pytest.fixture
def client(service: MonitoringService, records: PipeRecordService) -> TestClient:
    return TestClient(AppFactory(service, records=records).create())


def test_record_routes(client: TestClient) -> None:
    body = client.get("/api/pipes/P-L1-W/record").json()
    assert body["pipe_id"] == "P-L1-W"
    assert body["entries"] == []

    details = {"installed_on": "2012-04-01", "diameter_mm": 25, "pressure_rating_bar": 15, "condition": "fair"}
    body = client.put("/api/pipes/P-L1-W/record", json=details).json()
    assert body["details"]["condition"] == "fair"
    assert body["details"]["inspection_interval_months"] == 12

    response = client.post(
        "/api/pipes/P-L1-W/maintenance",
        json={"performed_on": "2026-05-01", "kind": "inspection", "description": "All fine", "technician": "Ana"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["last_inspected"] == "2026-05-01"
    assert body["next_inspection_due"] == "2027-05-01"
    entry_id = body["entries"][0]["entry_id"]

    assert client.delete(f"/api/pipes/P-L1-W/maintenance/{entry_id}").json()["entries"] == []
    missing = client.delete(f"/api/pipes/P-L1-W/maintenance/{entry_id}")
    assert missing.status_code == 404
    assert "No maintenance entry" in missing.json()["detail"]


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/api/pipes/nope/record", None),
        ("PUT", "/api/pipes/nope/record", {}),
        ("POST", "/api/pipes/nope/maintenance", {"performed_on": "2026-01-01", "kind": "repair", "description": "x"}),
        ("DELETE", "/api/pipes/nope/maintenance/1", None),
    ],
)
def test_unknown_pipe_is_404(client: TestClient, method: str, path: str, payload: object) -> None:
    response = client.request(method, path, json=payload)
    assert response.status_code == 404
    assert response.json()["detail"] == "Unknown pipe nope"


@pytest.mark.parametrize(
    "payload",
    [
        {"performed_on": (date.today() + timedelta(days=2)).isoformat(), "kind": "repair", "description": "x"},
        {"performed_on": "2026-01-01", "kind": "repair", "description": "   "},
        {"performed_on": "2026-01-01", "kind": "polishing", "description": "x"},
        {"performed_on": "2026-01-01", "kind": "repair", "description": "x", "cost_sgd": -5},
    ],
)
def test_bad_maintenance_entry_is_422(client: TestClient, payload: object) -> None:
    assert client.post("/api/pipes/P-L1-W/maintenance", json=payload).status_code == 422


def test_bad_details_are_422(client: TestClient) -> None:
    future = (date.today() + timedelta(days=2)).isoformat()
    assert client.put("/api/pipes/P-L1-W/record", json={"installed_on": future}).status_code == 422
    assert client.put("/api/pipes/P-L1-W/record", json={"diameter_mm": 0}).status_code == 422
    assert client.put("/api/pipes/P-L1-W/record", json={"colour": "red"}).status_code == 422


def test_today_in_a_time_zone_ahead_of_the_server_is_accepted(client: TestClient) -> None:
    # A viewer in UTC+14 can be a day ahead of a server on UTC: their today is still not "the future".
    ahead = LatestDate.today_anywhere().isoformat()
    payload = {"performed_on": ahead, "kind": "inspection", "description": "Checked"}
    assert client.post("/api/pipes/P-L1-W/maintenance", json=payload).status_code == 201
    assert client.put("/api/pipes/P-L1-W/record", json={"installed_on": ahead}).status_code == 200
