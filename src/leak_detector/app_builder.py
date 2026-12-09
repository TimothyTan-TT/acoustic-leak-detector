import os
import random
from pathlib import Path

from fastapi import FastAPI

from leak_analysis import LeakAnalyzer
from leak_analysis.recordings.recording_store import RecordingStore
from leak_detector.analysis.leak_analysis_gateway import LeakAnalysisGateway
from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_store import LayoutStore
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.recordings.recording_gateway import RecordingGateway
from leak_detector.records.demo_record_seeder import DemoRecordSeeder
from leak_detector.records.pipe_record_service import PipeRecordService
from leak_detector.records.pipe_record_store import PipeRecordStore
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator


class AppBuilder:
    """Composition root: wires the demo building, simulator, AI analysis and web app."""

    LAYOUT_PATH_ENV = "LEAK_DETECTOR_LAYOUT_PATH"
    DEFAULT_LAYOUT_PATH = Path.home() / ".config" / "leak_detector" / "layout.json"
    RECORDS_PATH_ENV = "LEAK_DETECTOR_RECORDS_PATH"
    DEFAULT_RECORDS_PATH = Path.home() / ".config" / "leak_detector" / "pipe_records.sqlite3"

    def __init__(self, seed: int | None = None) -> None:
        self._seed = seed

    def build(self) -> FastAPI:
        """Wire up the layout store, planner, analysis engine, service and recordings into the web app."""
        store = LayoutStore(Path(os.environ.get(self.LAYOUT_PATH_ENV, self.DEFAULT_LAYOUT_PATH)))
        layout = store.load() or DemoBuildingFactory().create_layout()
        planner = ScenarioPlanner(random.Random(self._seed))
        analyzer = LeakAnalyzer.load_default()
        gateway = LeakAnalysisGateway(analyzer, LeakAnalysisGateway.synthesizers_for(self._seed))
        service = MonitoringService(
            PipeNetwork.from_layout(layout),
            planner,
            gateway,
            store=store,
            layout_name=layout.name,
            telemetry=TelemetrySimulator(random.Random(self._seed)),
        )
        recordings = RecordingGateway(analyzer, RecordingStore.default())
        records = PipeRecordService(
            PipeRecordStore(Path(os.environ.get(self.RECORDS_PATH_ENV, self.DEFAULT_RECORDS_PATH))),
            lambda: service.network,
            seeder=DemoRecordSeeder(),
        )
        service.add_repair_listener(records.log_leak_repair)
        return AppFactory(service, recordings, records).create()
