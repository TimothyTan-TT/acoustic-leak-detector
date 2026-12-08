import random

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_kind import SensorKind
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.domain.tap_state import TapState
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.event_type import EventType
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


def two_zone_network() -> PipeNetwork:
    layout = DemoBuildingFactory().create_layout()
    sensors = [
        *layout.sensors,
        SensorSpec(sensor_id="HDR-C", label="Zone 2 header", x=1300, y=600),
        SensorSpec(sensor_id="PUMP-3", label="Zone 2 duty", x=1255, y=680, kind=SensorKind.PUMP),
        SensorSpec(sensor_id="PUMP-4", label="Zone 2 standby", x=1345, y=680, kind=SensorKind.PUMP, standby=True),
        SensorSpec(sensor_id="L1-C", label="Level 1 riser C", x=1300, y=500),
    ]
    pipes = [
        *layout.pipes,
        PipeSpec(pipe_id="P-PUMP-3", label="p3", start_sensor_id="HDR-C", end_sensor_id="PUMP-3", length_m=2),
        PipeSpec(pipe_id="P-PUMP-4", label="p4", start_sensor_id="HDR-C", end_sensor_id="PUMP-4", length_m=2),
        PipeSpec(pipe_id="P-RISER-C1", label="rc", start_sensor_id="HDR-C", end_sensor_id="L1-C", length_m=15),
    ]
    return PipeNetwork.from_layout(layout.model_copy(update={"sensors": sensors, "pipes": pipes}))


def test_each_pump_set_runs_its_own_pump() -> None:
    network = two_zone_network()
    assert network.pump_set("PUMP-1") == {"PUMP-1", "PUMP-2"}
    assert network.pump_set("PUMP-4") == {"PUMP-3", "PUMP-4"}
    network.set_duty_pump("PUMP-2")  # swapping zone 1 leaves zone 2 running
    assert {p.sensor_id for p in network.pumps if not network.is_standby(p.sensor_id)} == {"PUMP-2", "PUMP-3"}


def test_takeover_and_repair_stay_in_the_same_set() -> None:
    network = two_zone_network()
    assert network.fail_pump("PUMP-3") == "PUMP-4"
    assert not network.is_standby("PUMP-1")
    assert network.fail_pump("PUMP-4") is None  # zone 2 has no pump left; zone 1 still runs
    assert network.duty_pump_id == "PUMP-1"
    network.repair_pump("PUMP-3")
    assert not network.is_standby("PUMP-3")  # nothing else ran in its set
    network.repair_pump("PUMP-4")
    assert network.is_standby("PUMP-4")


def test_loading_a_layout_leaves_one_running_pump_in_each_set() -> None:
    layout = DemoBuildingFactory().create_layout()
    sensors = [s.model_copy(update={"standby": s.kind is SensorKind.PUMP}) for s in layout.sensors]  # all on standby
    network = PipeNetwork.from_layout(layout.model_copy(update={"sensors": sensors}))
    assert [p.sensor_id for p in network.pumps if not network.is_standby(p.sensor_id)] == ["PUMP-1"]
    sensors = [s.model_copy(update={"standby": False}) for s in layout.sensors]  # all running
    network = PipeNetwork.from_layout(layout.model_copy(update={"sensors": sensors}))
    assert [p.sensor_id for p in network.pumps if not network.is_standby(p.sensor_id)] == ["PUMP-1"]


def test_a_zone_whose_pumps_all_fail_runs_dry_while_the_rest_has_water() -> None:
    network = two_zone_network()
    assert network.dry_sensor_ids() == set()
    network.fail_pump("PUMP-3")
    network.fail_pump("PUMP-4")
    assert network.running_pump_ids == ["PUMP-1"]
    dry = network.dry_sensor_ids()
    assert {"L1-C", "HDR-C"} <= dry
    assert "L1-A" not in dry


def test_random_pump_failures_reach_every_zone() -> None:
    network = two_zone_network()
    planner = ScenarioPlanner(random.Random(3))
    request = SimulationRequest(event_type=EventType.PUMP_FAILURE)
    failed = {planner.plan(request, network).pump_id for _ in range(30)}
    assert failed == {"PUMP-1", "PUMP-3"}


def test_a_layout_edit_never_restarts_a_broken_pump(gateway: FakeAnalysisGateway) -> None:
    service = MonitoringService(DemoBuildingFactory().create(), ScenarioPlanner(random.Random(1)), gateway)
    service.network.fail_pump("PUMP-1")
    service.network.fail_pump("PUMP-2")
    service.replace_layout(service.layout())
    assert service.network.running_pump_ids == []
    assert service.network.duty_pump_id is None
    service.network.repair_pump("PUMP-2")
    assert service.network.running_pump_ids == ["PUMP-2"]


def test_a_layout_edit_hands_a_broken_running_pump_over_to_its_standby(gateway: FakeAnalysisGateway) -> None:
    service = MonitoringService(DemoBuildingFactory().create(), ScenarioPlanner(random.Random(1)), gateway)
    service.network.fail_pump("PUMP-1")
    layout = service.layout()
    # The editor sends the broken pump back as the one running (it only knows about duty and standby).
    sensors = [s.model_copy(update={"standby": s.sensor_id == "PUMP-2"}) for s in layout.sensors]
    service.replace_layout(layout.model_copy(update={"sensors": sensors}))
    assert service.network.running_pump_ids == ["PUMP-2"]


def test_water_does_not_flow_on_through_a_stopped_pump() -> None:
    layout = DemoBuildingFactory().create_layout()
    sensors = [
        *layout.sensors,
        SensorSpec(sensor_id="BOOST", label="Booster", x=900, y=600, kind=SensorKind.PUMP),
        SensorSpec(sensor_id="TANK", label="Roof tank", x=900, y=500),
    ]
    pipes = [
        *layout.pipes,
        PipeSpec(pipe_id="P-BOOST-IN", label="in", start_sensor_id="L1-A", end_sensor_id="BOOST", length_m=2),
        PipeSpec(pipe_id="P-BOOST-OUT", label="out", start_sensor_id="BOOST", end_sensor_id="TANK", length_m=5),
    ]
    network = PipeNetwork.from_layout(layout.model_copy(update={"sensors": sensors, "pipes": pipes}))
    assert network.pump_set("BOOST") == {"BOOST"}  # a booster on its own, not part of the main pump set
    assert "TANK" not in network.dry_sensor_ids()
    network.fail_pump("BOOST")
    assert "TANK" in network.dry_sensor_ids()
