import random

import pytest

from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


@pytest.fixture
def network() -> PipeNetwork:
    return DemoBuildingFactory().create(SINGLE_RISER)


@pytest.fixture
def gateway() -> FakeAnalysisGateway:
    return FakeAnalysisGateway()


@pytest.fixture
def service(network: PipeNetwork, gateway: FakeAnalysisGateway) -> MonitoringService:
    # Seed the live feed too, so a test run never depends on which random battery levels come up.
    telemetry = TelemetrySimulator(random.Random(7))
    return MonitoringService(network, ScenarioPlanner(random.Random(7)), gateway, telemetry=telemetry)
