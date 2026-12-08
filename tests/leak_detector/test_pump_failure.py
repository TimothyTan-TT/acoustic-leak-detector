import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.tap_state import TapState
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest
from leak_detector.telemetry.clock_setting import ClockSetting
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway


@pytest.fixture
def client(gateway: FakeAnalysisGateway) -> TestClient:
    service = MonitoringService(DemoBuildingFactory().create(), ScenarioPlanner(), gateway)
    return TestClient(AppFactory(service).create())


def pumps(client: TestClient) -> dict[str, tuple[bool, bool]]:
    sensors = client.get("/api/network").json()["sensors"]
    return {s["sensor_id"]: (s["standby"], s["failed"]) for s in sensors if s["kind"] == "pump"}


def test_standby_takes_over_when_duty_pump_fails(client: TestClient) -> None:
    outcome = client.post("/api/simulations", json={"event_type": "pump_failure"}).json()
    assert outcome["pump_failure"] == {"failed_pump_id": "PUMP-1", "takeover_pump_id": "PUMP-2"}
    assert outcome["analysis"] is None
    assert "took over" in outcome["note"]
    assert pumps(client) == {"PUMP-1": (True, True), "PUMP-2": (False, False)}


def test_failed_pump_cannot_run_until_repaired(client: TestClient) -> None:
    client.post("/api/simulations", json={"event_type": "pump_failure"})
    assert client.put("/api/pumps/PUMP-1/duty").status_code == 422
    assert client.post("/api/pumps/PUMP-1/repair").status_code == 200
    assert pumps(client) == {"PUMP-1": (True, False), "PUMP-2": (False, False)}
    assert client.put("/api/pumps/PUMP-1/duty").status_code == 200


def test_losing_every_pump_and_repairing_one(client: TestClient) -> None:
    client.post("/api/simulations", json={"event_type": "pump_failure"})
    last = client.post("/api/simulations", json={"event_type": "pump_failure"}).json()
    assert last["pump_failure"] == {"failed_pump_id": "PUMP-2", "takeover_pump_id": None}
    assert "no water supply" in last["note"]
    assert client.post("/api/simulations", json={"event_type": "pump_failure"}).status_code == 422
    client.post("/api/pumps/PUMP-2/repair")
    assert pumps(client)["PUMP-2"] == (False, False)  # the only working pump runs again


def test_failing_a_named_standby_pump(client: TestClient) -> None:
    outcome = client.post("/api/simulations", json={"event_type": "pump_failure", "pump_id": "PUMP-2"}).json()
    assert outcome["pump_failure"]["takeover_pump_id"] is None
    assert "no backup" in outcome["note"]
    assert pumps(client) == {"PUMP-1": (False, False), "PUMP-2": (True, True)}


def test_pump_errors(client: TestClient) -> None:
    assert client.post("/api/pumps/NOPE/repair").status_code == 404
    assert client.post("/api/pumps/L1-A/repair").status_code == 422
    assert client.post("/api/pumps/PUMP-1/repair").status_code == 422  # not broken
    bad = client.post("/api/simulations", json={"event_type": "pump_failure", "pump_id": "L1-A"})
    assert bad.status_code == 422


def test_random_events_skip_pump_failures_without_a_running_pump() -> None:
    layout = DemoBuildingFactory().create_layout(LayoutParameters(risers=1, pumps=1))
    network = PipeNetwork.from_layout(layout)
    network.fail_pump("PUMP")
    planner = ScenarioPlanner()
    kinds = {planner.plan(SimulationRequest(), network).event_type for _ in range(200)}
    assert "pump_failure" not in kinds


def test_failures_survive_a_layout_edit(gateway: FakeAnalysisGateway) -> None:
    service = MonitoringService(DemoBuildingFactory().create(), ScenarioPlanner(), gateway)
    service.network.fail_pump("PUMP-1")
    service.replace_layout(service.layout())
    assert service.network.is_failed("PUMP-1")


def test_no_water_flows_when_every_pump_has_failed(gateway: FakeAnalysisGateway) -> None:
    service = MonitoringService(DemoBuildingFactory().create(), ScenarioPlanner(), gateway)
    for tap in service.network.taps:
        service.set_tap_state(tap.tap_id, TapState.ON)
    service.network.fail_pump("PUMP-1")
    service.network.fail_pump("PUMP-2")
    service.telemetry()  # the feed notices the building has run dry
    service.set_clock(ClockSetting(minute_of_day=600))
    latest = service.telemetry().flow[-1]
    assert latest.supply_lpm == 0.0
    assert latest.metered_lpm == 0.0
