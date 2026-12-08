import random

import pytest
from fastapi.testclient import TestClient

from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer
from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def test_leak_at_a_tap_sits_on_the_tap(client: TestClient) -> None:
    tap = client.get("/api/layout").json()["taps"][0]
    outcome = client.post("/api/simulations", json={"event_type": "leak", "tap_id": tap["tap_id"]}).json()
    assert outcome["scenario"]["tap_id"] == tap["tap_id"]
    assert outcome["scenario"]["location"]["pipe_id"] == tap["pipe_id"]
    leak = client.get("/api/leaks").json()["active"][0]
    assert leak["tap_id"] == tap["tap_id"]
    assert client.post("/api/simulations", json={"tap_id": "nope"}).status_code == 422


def test_some_random_leaks_land_on_taps() -> None:
    network = DemoBuildingFactory().create(SINGLE_RISER)
    planner = ScenarioPlanner(random.Random(3))
    plans = [planner.plan(SimulationRequest(event_type=EventType.LEAK), network) for _ in range(60)]
    at_taps = [p for p in plans if p.tap_id]
    assert 5 < len(at_taps) < 40
    pipe_placed = planner.plan(SimulationRequest(event_type=EventType.LEAK, pipe_id=network.pipes[0].pipe_id), network)
    assert pipe_placed.tap_id is None


@pytest.mark.parametrize("event_type", ["thunderstorm", "lightning", "earthquake"])
def test_extreme_noise_is_loud_noise(client: TestClient, event_type: str) -> None:
    outcome = client.post("/api/simulations", json={"event_type": event_type, "intensity": 0.5}).json()
    assert outcome["scenario"]["event_type"] == event_type
    assert client.get("/api/leaks").json()["active"] == []
    assert EventType(event_type).is_noise


def test_random_extreme_noise_is_loud() -> None:
    network = DemoBuildingFactory().create(SINGLE_RISER)
    planner = ScenarioPlanner(random.Random(1))
    plan = planner.plan(SimulationRequest(event_type=EventType.THUNDERSTORM), network)
    assert plan.intensity >= 0.5


def test_strong_earthquake_cracks_pipes(client: TestClient) -> None:
    outcome = client.post("/api/simulations", json={"event_type": "earthquake", "intensity": 0.9}).json()
    assert len(outcome["caused_leak_ids"]) == 2
    active = client.get("/api/leaks").json()["active"]
    assert {leak["leak_id"] for leak in active} == set(outcome["caused_leak_ids"])
    assert all(leak["cause"] == "earthquake" for leak in active)
    weak = client.post("/api/simulations", json={"event_type": "earthquake", "intensity": 0.3}).json()
    assert weak["caused_leak_ids"] == []


def test_structure_borne_noise_arrives_everywhere_at_once() -> None:
    synth = WaveformSynthesizer(seed=2)
    sensors = [SensorPlacement(sensor_id="a", position_m=0.0), SensorPlacement(sensor_id="b", position_m=30.0)]
    for source in (NoiseSource.THUNDERSTORM, NoiseSource.LIGHTNING, NoiseSource.EARTHQUAKE):
        spec = ScenarioSpec(kind=LeakKind.BACKGROUND_NOISE, intensity=1.0, source_position_m=2.0, noise_source=source)
        a, b = (r.samples for r in synth.synthesize(spec, sensors, "e", "p").readings)
        peak_a, peak_b = max(map(abs, a)), max(map(abs, b))
        assert 0.5 < peak_a < 0.98
        assert 0.6 < peak_a / peak_b < 1.6  # no 30 m of pipe attenuation
