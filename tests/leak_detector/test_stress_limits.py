"""Limits and fixes from the stress pass: body size, short 422s, sound log memory and long histories."""

import json
import random
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.records.maintenance_kind import MaintenanceKind
from leak_detector.records.new_maintenance_entry import NewMaintenanceEntry
from leak_detector.records.pipe_record_service import PipeRecordService
from leak_detector.records.pipe_record_store import PipeRecordStore
from leak_detector.service.leak_ledger import LeakLedger
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.service.pipe_sound_log import PipeSoundLog
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway

TODAY = date(2026, 6, 15)


@pytest.fixture
def records(service: MonitoringService) -> PipeRecordService:
    return PipeRecordService(PipeRecordStore(None), lambda: service.network, today=lambda: TODAY)


@pytest.fixture
def client(service: MonitoringService, records: PipeRecordService) -> TestClient:
    return TestClient(AppFactory(service, records=records).create())


def test_a_json_body_over_the_limit_is_refused_before_parsing(client: TestClient) -> None:
    body = b'{"name": "' + b"a" * (AppFactory.MAX_JSON_BYTES + 10) + b'"}'
    response = client.put("/api/layout", content=body, headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert "2 MB" in response.json()["detail"]
    assert len(response.content) < 200


def test_a_streamed_body_without_a_length_is_counted_too(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b'{"name": "'
        for _ in range(3):
            yield b"a" * 1024 * 1024
        yield b'"}'

    response = client.put("/api/layout", content=chunks(), headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_bodies_under_the_limit_still_reach_the_routes(client: TestClient) -> None:
    layout = client.get("/api/layout").json()
    assert (
        client.put("/api/layout", content=json.dumps(layout), headers={"content-type": "application/json"}).status_code
        == 200
    )
    assert client.post("/api/simulations", json={"event_type": "leak"}).status_code == 200


def test_validation_errors_do_not_echo_the_request(client: TestClient) -> None:
    huge = "x" * 100_000
    response = client.post("/api/simulations", json={"intensity": huge, huge: 1})
    assert response.status_code == 422
    assert len(response.content) < 2_000
    detail = response.json()["detail"]
    assert all("input" not in error for error in detail)
    assert {"type", "loc", "msg"} <= detail[0].keys()


def test_validation_errors_are_capped(client: TestClient) -> None:
    sensors = [{"sensor_id": "bad id!", "label": "", "x": -1, "y": -1} for _ in range(100)]
    response = client.put("/api/layout", json={"sensors": sensors, "pipes": []})
    assert response.status_code == 422
    assert len(response.json()["detail"]) == 20


def test_a_long_message_from_a_validator_is_shortened(client: TestClient) -> None:
    layout = client.get("/api/layout").json()
    layout["pipes"][0]["end_sensor_id"] = "Z" * 50_000
    response = client.put("/api/layout", json=layout)
    assert response.status_code == 422
    assert len(response.json()["detail"][0]["msg"]) <= 300


def test_unchanged_pipe_states_are_shared_between_snapshots(network: PipeNetwork) -> None:
    gateway = FakeAnalysisGateway()
    log = PipeSoundLog()
    service = MonitoringService(
        network,
        ScenarioPlanner(random.Random(3)),
        gateway,
        telemetry=TelemetrySimulator(random.Random(3)),
        sound_log=log,
    )
    service.simulate(SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L2-E2", intensity=0.5))
    service.simulate(SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L3-E2", intensity=0.5))
    snapshots = [snapshot for _, snapshot in log._snapshots]
    assert len(snapshots) >= 2
    before, after = snapshots[-2], snapshots[-1]
    assert after["P-L3-E2"] is not before["P-L3-E2"]
    shared = [pipe_id for pipe_id in after if pipe_id != "P-L3-E2"]
    assert all(after[pipe_id] is before[pipe_id] for pipe_id in shared)


def test_sounding_leaks_skip_dry_pipes() -> None:
    ledger = LeakLedger()
    ledger.add("a", PipeLocation(pipe_id="P-1", offset_m=1.0), 0.5, None)
    ledger.add("b", PipeLocation(pipe_id="P-2", offset_m=1.0), 0.5, None)
    ledger.set_dry_pipes(["P-2"])
    assert [leak.leak_id for leak in ledger.sounding()] == ["a"]


def test_setting_the_same_dry_pipes_again_changes_no_totals() -> None:
    ledger = LeakLedger()
    ledger.add("a", PipeLocation(pipe_id="P-1", offset_m=1.0), 0.5, None)
    first = ledger.view().water_lost_l
    for _ in range(50):
        ledger.set_dry_pipes([])
    assert ledger.view().water_lost_l >= first


def test_a_long_history_sends_only_the_newest_entries(records: PipeRecordService) -> None:
    for day in range(1, 29):
        for month in range(1, 6):
            entry = NewMaintenanceEntry(
                performed_on=date(2025, month, day), kind=MaintenanceKind.INSPECTION, description=f"{month}/{day}"
            )
            records.add_entry("P-L2-E2", entry)
    view = records.record("P-L2-E2")
    assert view.entry_count == 140
    assert len(view.entries) == PipeRecordService.SHOWN_ENTRIES
    assert view.entries[0].performed_on == date(2025, 5, 28)  # newest first
    assert view.last_inspected == date(2025, 5, 28)


def test_huge_entry_ids_are_not_found_rather_than_crashing(client: TestClient) -> None:
    for entry_id in ("99999999999999999999999", "-9223372036854775809"):
        assert client.delete(f"/api/pipes/P-L2-E2/maintenance/{entry_id}").status_code == 404
