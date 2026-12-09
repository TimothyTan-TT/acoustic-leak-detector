"""Leaks with no water supply stop losing water; a sensor with a flat battery hears and sends nothing."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.service.monitoring_service import MonitoringService


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def _sensor(client: TestClient, sensor_id: str) -> dict[str, Any]:
    sensors: list[dict[str, Any]] = client.get("/api/network").json()["sensors"]
    return next(s for s in sensors if s["sensor_id"] == sensor_id)


def _reading(client: TestClient, sensor_id: str) -> dict[str, Any]:
    readings: list[dict[str, Any]] = client.get("/api/telemetry").json()["readings"]
    return next(r for r in readings if r["sensor_id"] == sensor_id)


def test_leak_stops_losing_water_when_its_pumps_fail(client: TestClient) -> None:
    client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "P-L1-W", "intensity": 1.0})
    assert client.get("/api/leaks").json()["leak_flow_lpm"] == 15.0
    client.post("/api/simulations", json={"event_type": "pump_failure", "pump_id": "PUMP"})  # the only pump
    leaks = client.get("/api/leaks").json()
    assert leaks["leak_flow_lpm"] == 0.0
    assert leaks["active"][0]["flowing"] is False
    lost = leaks["water_lost_l"]
    assert client.get("/api/leaks").json()["water_lost_l"] == lost  # frozen while dry
    client.post("/api/pumps/PUMP/repair")
    leaks = client.get("/api/leaks").json()
    assert leaks["active"][0]["flowing"] is True
    assert leaks["leak_flow_lpm"] == 15.0


def test_flat_battery_sensor_hears_nothing(client: TestClient) -> None:
    assert client.put("/api/sensors/L1-W/health", json={"battery_pct": 0}).status_code == 200
    assert _sensor(client, "L1-W")["flat_battery"] is True
    reading = _reading(client, "L1-W")
    assert reading["health"] == "flat battery"
    assert reading["leak_band_db"] is None
    assert reading["signal_dbm"] == -120.0
    # The leak on its pipe is now bracketed by the next sensor along, as if L1-W were offline.
    outcome = client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "P-L1-W"}).json()
    assert "L1-W" not in outcome["listening_sensor_ids"]
    client.post("/api/sensors/L1-W/battery")
    assert _sensor(client, "L1-W")["flat_battery"] is False
    assert _reading(client, "L1-W")["health"] != "flat battery"
    outcome = client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "P-L1-W"}).json()
    assert "L1-W" in outcome["listening_sensor_ids"]


def test_clearing_health_overrides_revives_a_flat_sensor(client: TestClient) -> None:
    client.put("/api/sensors/L1-W/health", json={"battery_pct": 0})
    client.delete("/api/sensors/health")
    assert _sensor(client, "L1-W")["flat_battery"] is False
