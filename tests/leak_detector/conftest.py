import random

import pytest

from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway


@pytest.fixture
def network() -> PipeNetwork:
    return DemoBuildingFactory().create()


@pytest.fixture
def gateway() -> FakeAnalysisGateway:
    return FakeAnalysisGateway()


@pytest.fixture
def service(network: PipeNetwork, gateway: FakeAnalysisGateway) -> MonitoringService:
    return MonitoringService(network, ScenarioPlanner(network, random.Random(7)), gateway)
