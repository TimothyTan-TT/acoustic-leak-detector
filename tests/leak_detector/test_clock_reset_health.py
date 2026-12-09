import random
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.service.leak_ledger import LeakLedger
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.telemetry.sensor_health_override import SensorHealthOverride
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 8, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def test_clock_can_be_set_and_history_follows(client: TestClient) -> None:
    assert client.get("/api/clock").json() == {
        "minute_of_day": TelemetrySimulator.CLOCK_NOW_AT_START,
        "day_type": "weekday",
    }
    assert client.put("/api/clock", json={"minute_of_day": 7 * 60 + 30}).status_code == 200
    telemetry = client.get("/api/telemetry").json()
    assert telemetry["clock_minute_of_day"] in {7 * 60 + 30, 7 * 60 + 31}
    assert telemetry["flow"][0]["minute_of_day"] < telemetry["flow"][-1]["minute_of_day"]
    assert client.put("/api/clock", json={"minute_of_day": 1440}).status_code == 422


def test_jumping_past_the_night_window_with_a_leak_flags_it() -> None:
    sim = TelemetrySimulator(random.Random(1), clock=_Clock())
    sim.set_time(5 * 60, leak_flow=6.0)
    report = sim.snapshot(DemoBuildingFactory().create(SINGLE_RISER), []).night_flow
    assert report.state == "leak_suspected"
    sim.set_time(5 * 60)
    assert sim.snapshot(DemoBuildingFactory().create(SINGLE_RISER), []).night_flow.state == "clear"


def test_reset_totals_zeroes_losses_but_keeps_leaks_and_their_age() -> None:
    clock = _Clock()
    ledger = LeakLedger(clock)
    pipe_id = DemoBuildingFactory().create(SINGLE_RISER).pipes[0].pipe_id
    ledger.add("a", PipeLocation(pipe_id=pipe_id, offset_m=1.0), 0.5, None)
    clock.now += timedelta(seconds=10)
    ledger.repair("a")
    ledger.add("b", PipeLocation(pipe_id=pipe_id, offset_m=2.0), 0.5, None)
    clock.now += timedelta(seconds=10)
    assert ledger.view().water_lost_l > 0
    ledger.reset_totals()
    view = ledger.view()
    assert view.water_lost_l == 0.0
    assert view.cost_sgd == 0.0
    assert view.leak_counts == {}
    assert [leak.leak_id for leak in view.active] == ["b"]
    clock.now += timedelta(seconds=5)
    leak = ledger.view().active[0]
    assert leak.minutes_running == pytest.approx(15.0)
    assert leak.water_lost_l == pytest.approx(leak.flow_lpm * 5, abs=0.1)


def test_reset_endpoint(client: TestClient) -> None:
    body = client.post("/api/leaks/reset").json()
    assert body["water_lost_l"] == 0.0


def test_sensor_health_can_be_set_and_cleared(client: TestClient) -> None:
    sensor_id = client.get("/api/network").json()["sensors"][1]["sensor_id"]

    def reading() -> dict[str, object]:
        rows = client.get("/api/telemetry").json()["readings"]
        return next(r for r in rows if r["sensor_id"] == sensor_id)

    assert client.put(f"/api/sensors/{sensor_id}/health", json={"battery_pct": 5}).status_code == 200
    assert reading()["health"] == "low battery"
    assert reading()["battery_pct"] == 5.0
    assert reading()["health_manual"] is True
    client.put(f"/api/sensors/{sensor_id}/health", json={"battery_pct": 90, "signal_dbm": -100})
    assert reading()["health"] == "weak signal"
    client.put(f"/api/sensors/{sensor_id}/health", json={})
    assert reading()["health_manual"] is False
    client.put(f"/api/sensors/{sensor_id}/health", json={"signal_dbm": -100})
    assert client.delete("/api/sensors/health").status_code == 200
    assert reading()["health_manual"] is False
    assert client.put("/api/sensors/nope/health", json={}).status_code == 404
    assert client.put(f"/api/sensors/{sensor_id}/health", json={"battery_pct": 150}).status_code == 422


def test_override_model_knows_when_it_is_automatic() -> None:
    assert SensorHealthOverride().is_automatic
    assert not SensorHealthOverride(signal_dbm=-60).is_automatic


def test_back_to_automatic_restores_the_drifting_values(client: TestClient) -> None:
    sensor_id = client.get("/api/network").json()["sensors"][0]["sensor_id"]

    def battery() -> float:
        rows = client.get("/api/telemetry").json()["readings"]
        return float(next(r for r in rows if r["sensor_id"] == sensor_id)["battery_pct"])

    automatic = battery()
    client.put(f"/api/sensors/{sensor_id}/health", json={"battery_pct": 3})
    assert battery() == 3.0
    client.put(f"/api/sensors/{sensor_id}/health", json={})
    # The automatic level keeps draining by a hair on every read and is rounded to 0.1, so it can land
    # one rounding step lower than before (and 48.9 - 48.8 is a touch over 0.1 in floating point).
    assert battery() == pytest.approx(automatic, abs=0.15)
    assert battery() <= automatic


def test_replace_battery_resets_to_full_and_drops_a_hand_set_level(client: TestClient) -> None:
    sensor_id = client.get("/api/network").json()["sensors"][1]["sensor_id"]
    client.put(f"/api/sensors/{sensor_id}/health", json={"battery_pct": 5, "signal_dbm": -100})
    assert client.post(f"/api/sensors/{sensor_id}/battery").status_code == 204
    reading = next(r for r in client.get("/api/telemetry").json()["readings"] if r["sensor_id"] == sensor_id)
    assert reading["battery_pct"] >= 99.9
    assert reading["signal_dbm"] == -100  # the signal setting stays
    assert client.post("/api/sensors/NOPE/battery").status_code == 404


def test_fix_signal_gives_a_strong_signal_and_drops_a_hand_set_one(client: TestClient) -> None:
    sensors = client.get("/api/network").json()["sensors"]
    read_first, never_read = sensors[2]["sensor_id"], sensors[3]["sensor_id"]
    client.put(f"/api/sensors/{read_first}/health", json={"battery_pct": 50, "signal_dbm": -110})
    client.get("/api/telemetry")
    assert client.post(f"/api/sensors/{read_first}/signal").status_code == 204
    assert client.post(f"/api/sensors/{never_read}/signal").status_code == 204
    readings = {r["sensor_id"]: r for r in client.get("/api/telemetry").json()["readings"]}
    for sensor_id in (read_first, never_read):
        assert readings[sensor_id]["signal_dbm"] > -65  # strong again (it drifts a little on each read)
        assert readings[sensor_id]["health"] != "weak signal"
    assert readings[read_first]["battery_pct"] == 50  # the battery setting stays
    assert client.post("/api/sensors/NOPE/signal").status_code == 404
