"""Running leaks stay on their pipe, or at their tap, when the building is edited."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.service.monitoring_service import MonitoringService


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def _leak(client: TestClient, **request: object) -> dict[str, Any]:
    outcome = client.post("/api/simulations", json={"event_type": "leak", "intensity": 0.5, **request}).json()
    leaks: list[dict[str, Any]] = client.get("/api/leaks").json()["active"]
    return next(leak for leak in leaks if leak["leak_id"] == outcome["event_id"])


def _edit(client: TestClient, change: Any) -> list[dict[str, Any]]:
    layout = client.get("/api/layout").json()
    change(layout)
    assert client.put("/api/layout", json=layout).status_code == 200
    active: list[dict[str, Any]] = client.get("/api/leaks").json()["active"]
    return active


def _pipe(layout: dict[str, Any], pipe_id: str) -> dict[str, Any]:
    return next(p for p in layout["pipes"] if p["pipe_id"] == pipe_id)


def test_shortened_pipe_keeps_the_leak_on_it(client: TestClient) -> None:
    leak = _leak(client, pipe_id="P-L1-E2", position_fraction=0.75)  # 16.5 m along a 22 m pipe
    assert leak["location"]["offset_m"] == pytest.approx(16.5)
    active = _edit(client, lambda layout: _pipe(layout, "P-L1-E2").update(length_m=4.0))
    assert active[0]["location"] == {"pipe_id": "P-L1-E2", "offset_m": 3.0}


def test_swapped_pipe_ends_keep_the_leak_in_place(client: TestClient) -> None:
    _leak(client, pipe_id="P-L1-E2", position_fraction=0.25)

    def swap(layout: dict[str, Any]) -> None:
        pipe = _pipe(layout, "P-L1-E2")
        pipe["start_sensor_id"], pipe["end_sensor_id"] = pipe["end_sensor_id"], pipe["start_sensor_id"]

    active = _edit(client, swap)
    assert active[0]["location"]["offset_m"] == pytest.approx(16.5)  # now measured from the other end


def test_tap_leak_follows_its_tap(client: TestClient) -> None:
    leak = _leak(client, tap_id="T-L1-W-1")
    assert leak["tap_id"] == "T-L1-W-1"

    def move_tap(layout: dict[str, Any]) -> None:
        tap = next(t for t in layout["taps"] if t["tap_id"] == "T-L1-W-1")
        tap.update(pipe_id="P-L1-E1", position_fraction=0.5)

    active = _edit(client, move_tap)
    assert active[0]["tap_id"] == "T-L1-W-1"
    assert active[0]["location"] == {"pipe_id": "P-L1-E1", "offset_m": 9.0}


def test_deleted_tap_leaves_a_pipe_leak(client: TestClient) -> None:
    leak = _leak(client, tap_id="T-L1-W-1")
    active = _edit(client, lambda layout: layout.update(taps=[t for t in layout["taps"] if t["tap_id"] != "T-L1-W-1"]))
    assert active[0]["tap_id"] is None
    assert active[0]["location"] == leak["location"]


def test_deleted_pipe_ends_its_leak(client: TestClient) -> None:
    _leak(client, pipe_id="P-L1-E2")

    def remove(layout: dict[str, Any]) -> None:
        layout["pipes"] = [p for p in layout["pipes"] if p["pipe_id"] != "P-L1-E2"]
        layout["sensors"] = [s for s in layout["sensors"] if s["sensor_id"] != "L1-E2"]
        layout["taps"] = [t for t in layout["taps"] if t["pipe_id"] != "P-L1-E2"]

    assert _edit(client, remove) == []
    assert client.get("/api/leaks").json()["water_lost_l"] >= 0


def test_generating_a_building_is_only_a_draft(client: TestClient) -> None:
    before = client.get("/api/layout").json()
    _leak(client, pipe_id="P-L1-W")
    generated = client.post("/api/layout/generate", json={"floors": 9, "risers": 3}).json()
    assert len(generated["sensors"]) > len(before["sensors"])
    assert client.get("/api/layout").json() == before  # the live building only changes on Save (PUT /api/layout)
    assert len(client.get("/api/leaks").json()["active"]) == 1
