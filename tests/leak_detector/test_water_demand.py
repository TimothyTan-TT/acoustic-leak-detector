import random
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.tap_state import TapState
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.telemetry.demand_preset import DemandPreset
from leak_detector.telemetry.demand_profile import DemandProfile
from leak_detector.telemetry.demand_settings import DemandSettings
from leak_detector.telemetry.tap_usage_simulator import TapUsageSimulator
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def test_weekday_profile_peaks_morning_and_evening() -> None:
    profile = DemandProfile(DemandSettings())
    night, morning, midday, evening = (profile.open_share(h * 60) for h in (3, 7, 13, 20))
    assert night < 0.02
    assert morning > midday * 2
    assert evening > midday * 2


def test_settings_move_and_scale_the_peaks() -> None:
    base = DemandProfile(DemandSettings())
    later = DemandProfile(DemandSettings(preset=DemandPreset.CUSTOM, morning_peak_hour=10.0))
    double = DemandProfile(DemandSettings(preset=DemandPreset.CUSTOM, usage_percent=200.0))
    flat = DemandProfile(DemandSettings(preset=DemandPreset.CUSTOM, peak_height=0.0))
    assert later.open_share(10 * 60) > base.open_share(10 * 60)
    assert double.open_share(13 * 60) == pytest.approx(2 * base.open_share(13 * 60))
    assert flat.open_share(7 * 60) < base.open_share(7 * 60) / 2
    assert DemandSettings.of_preset(DemandPreset.QUIET).usage_percent == 50.0
    with pytest.raises(ValidationError):
        DemandSettings(usage_percent=1000)


def test_taps_run_about_as_often_as_the_profile_says() -> None:
    profile = DemandProfile(DemandSettings())
    simulator = TapUsageSimulator(random.Random(3))
    taps = [(f"t{i}", TapState.AUTO) for i in range(200)]
    minute = 7 * 60
    for _ in range(30):
        simulator.step(taps, profile, minute)
    open_share = sum(r.open for r in simulator.step(taps, profile, minute)) / len(taps)
    assert open_share == pytest.approx(profile.open_share(minute), abs=0.08)
    flows = {r.flow_lpm for r in simulator.step(taps, profile, minute) if r.open}
    assert len(flows) > 10  # households draw different flows
    assert all(3.0 <= f <= 9.0 for f in flows)


def test_manual_taps_override_the_profile() -> None:
    profile = DemandProfile(DemandSettings(preset=DemandPreset.CUSTOM, usage_percent=300.0))
    readings = TapUsageSimulator(random.Random(1)).step([("a", TapState.ON), ("b", TapState.OFF)], profile, 7 * 60)
    assert [(r.open, r.flow_lpm) for r in readings] == [(True, 6.0), (False, 0.0)]


def test_feed_reports_each_tap_and_hourly_expectation() -> None:
    network = DemoBuildingFactory().create(SINGLE_RISER)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    simulator = TelemetrySimulator(random.Random(2), lambda: now)
    simulator.snapshot(network, [])
    now += timedelta(seconds=1)
    view = simulator.snapshot(network, [])
    assert {t.tap_id for t in view.taps} == {t.tap_id for t in network.taps}
    assert view.flow[-1].metered_lpm == pytest.approx(sum(t.flow_lpm for t in view.taps), abs=0.11)
    hourly = view.demand_by_hour
    assert len(hourly) == 24
    assert hourly[7] > hourly[13] > hourly[3]
    simulator.set_demand(DemandSettings.of_preset(DemandPreset.QUIET))
    assert simulator.snapshot(network, []).demand_by_hour[7] < hourly[7]


def test_demand_api(client: TestClient) -> None:
    assert client.get("/api/demand").json()["preset"] == "weekday"
    weekend = client.put("/api/demand", json={"preset": "weekend", "usage_percent": 42}).json()
    assert weekend["usage_percent"] == 110.0  # a preset brings its own values
    custom = client.put("/api/demand", json={"preset": "custom", "usage_percent": 150, "evening_peak_hour": 21.5})
    assert custom.json()["evening_peak_hour"] == 21.5
    assert client.get("/api/telemetry").json()["demand"]["usage_percent"] == 150
    assert client.put("/api/demand", json={"usage_percent": 5}).status_code == 422
