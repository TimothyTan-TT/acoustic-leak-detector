import random

from fastapi import FastAPI

from leak_detector.analysis.leak_analysis_gateway import LeakAnalysisGateway
from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.scenario_planner import ScenarioPlanner


class AppBuilder:
    """Composition root: wires the demo building, simulator, AI analysis and web app."""

    def __init__(self, seed: int | None = None) -> None:
        self._seed = seed

    def build(self) -> FastAPI:
        network = DemoBuildingFactory().create()
        planner = ScenarioPlanner(network, random.Random(self._seed))
        gateway = LeakAnalysisGateway.create_default(seed=self._seed)
        service = MonitoringService(network, planner, gateway)
        return AppFactory(service).create()
