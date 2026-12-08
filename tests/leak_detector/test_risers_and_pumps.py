import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor_kind import SensorKind
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway


@pytest.fixture
def client(gateway: FakeAnalysisGateway) -> TestClient:
    service = MonitoringService(DemoBuildingFactory().create(), ScenarioPlanner(), gateway)
    return TestClient(AppFactory(service).create())


def test_default_block_has_two_risers_and_a_duty_standby_pair() -> None:
    layout = DemoBuildingFactory().create_layout()
    pumps = [s for s in layout.sensors if s.kind is SensorKind.PUMP]
    assert [(p.sensor_id, p.standby) for p in pumps] == [("PUMP-1", False), ("PUMP-2", True)]
    risers = {s.sensor_id for s in layout.sensors if s.sensor_id in {"L1-A", "L1-B"}}
    assert risers == {"L1-A", "L1-B"}
    network = PipeNetwork.from_layout(layout)
    run = network.run_for(PipeLocation(pipe_id="P-L3-BE", offset_m=5.0))
    assert run is not None
    assert {run.start_sensor_id, run.end_sensor_id} == {"L3-B", "L3-BE"}


def test_three_risers_three_pumps() -> None:
    layout = DemoBuildingFactory().create_layout(LayoutParameters(floors=2, risers=3, pumps=3))
    assert {s.sensor_id for s in layout.sensors} >= {"L2-C", "BASE-C", "PUMP-3"}
    assert layout.name == "2-storey block, 3 risers, 3 pumps"


def test_swapping_duty_pump(client: TestClient) -> None:
    body = client.put("/api/pumps/PUMP-2/duty").json()
    standby = {s["sensor_id"]: s["standby"] for s in body["sensors"] if s["kind"] == "pump"}
    assert standby == {"PUMP-1": True, "PUMP-2": False}
    assert client.get("/api/layout").json()["sensors"][1]["standby"] is True
    assert client.put("/api/pumps/L1-A/duty").status_code == 422
    assert client.put("/api/pumps/nope/duty").status_code == 404


def test_only_pumps_can_be_on_standby() -> None:
    with pytest.raises(ValueError, match="only a pump"):
        SensorSpec(sensor_id="X", label="X", x=1, y=1, standby=True)
