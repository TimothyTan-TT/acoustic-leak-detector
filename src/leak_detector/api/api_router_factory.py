from fastapi import APIRouter, HTTPException, status

from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.api.network_view import NetworkView
from leak_detector.api.sensor_status_update import SensorStatusUpdate
from leak_detector.api.tap_state_update import TapStateUpdate
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.service.leak_ledger_view import LeakLedgerView
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.service.simulation_outcome import SimulationOutcome
from leak_detector.service.unknown_event_error import UnknownEventError
from leak_detector.simulation.simulation_request import SimulationRequest
from leak_detector.telemetry.clock_setting import ClockSetting
from leak_detector.telemetry.demand_settings import DemandSettings
from leak_detector.telemetry.sensor_health_override import SensorHealthOverride
from leak_detector.telemetry.telemetry_view import TelemetryView


class ApiRouterFactory:
    """Builds the JSON API used by the dashboard."""

    def __init__(self, service: MonitoringService) -> None:
        self._service = service

    def create(self) -> APIRouter:
        router = APIRouter(prefix="/api")
        service = self._service

        @router.get("/network")
        def get_network() -> NetworkView:
            return NetworkView.of(service.network)

        @router.put("/sensors/{sensor_id}/status")
        def put_sensor_status(sensor_id: str, update: SensorStatusUpdate) -> NetworkView:
            try:
                service.set_sensor_status(sensor_id, update.status)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown sensor {sensor_id}") from error
            return NetworkView.of(service.network)

        @router.put("/taps/{tap_id}/state")
        def put_tap_state(tap_id: str, update: TapStateUpdate) -> NetworkView:
            try:
                service.set_tap_state(tap_id, update.state)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown tap {tap_id}") from error
            return NetworkView.of(service.network)

        @router.post("/simulations")
        def post_simulation(request: SimulationRequest) -> SimulationOutcome:
            try:
                return service.simulate(request)
            except KeyError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error.args[0])) from error
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error

        @router.get("/events")
        def get_events() -> list[SimulationOutcome]:
            return service.history()

        @router.post("/events/{event_id}/summary")
        def post_summary(event_id: str) -> EventSummary:
            try:
                return service.summarise(event_id)
            except UnknownEventError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown event {event_id}") from error

        @router.get("/layout")
        def get_layout() -> BuildingLayout:
            return service.layout()

        @router.put("/layout")
        def put_layout(layout: BuildingLayout) -> BuildingLayout:
            service.replace_layout(layout)
            return service.layout()

        @router.post("/layout/generate")
        def generate_layout(parameters: LayoutParameters) -> BuildingLayout:
            """A generated building to edit. Nothing changes until it is saved with PUT /layout."""
            return DemoBuildingFactory().create_layout(parameters)

        @router.get("/leaks")
        def get_leaks() -> LeakLedgerView:
            return service.leaks()

        @router.delete("/leaks/{leak_id}")
        def repair_leak(leak_id: str) -> LeakLedgerView:
            if not service.repair_leak(leak_id):
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"No active leak {leak_id}")
            return service.leaks()

        @router.delete("/leaks")
        def repair_all_leaks() -> LeakLedgerView:
            service.repair_all_leaks()
            return service.leaks()

        self._add_live_routes(router)
        self._add_pump_routes(router, service)

        @router.get("/model")
        def get_model() -> ModelDescription:
            return service.describe_model()

        return router

    @staticmethod
    def _add_pump_routes(router: APIRouter, service: MonitoringService) -> None:
        @router.put("/pumps/{sensor_id}/duty")
        def put_duty_pump(sensor_id: str) -> NetworkView:
            try:
                service.set_duty_pump(sensor_id)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown sensor {sensor_id}") from error
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
            return NetworkView.of(service.network)

        @router.post("/pumps/{sensor_id}/repair")
        def post_repair_pump(sensor_id: str) -> NetworkView:
            try:
                service.repair_pump(sensor_id)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown sensor {sensor_id}") from error
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
            return NetworkView.of(service.network)

    def _add_live_routes(self, router: APIRouter) -> None:
        """Building clock, water use, live feed, sensor health and leak totals."""
        service = self._service

        @router.put("/sensors/{sensor_id}/health")
        def put_sensor_health(sensor_id: str, override: SensorHealthOverride) -> SensorHealthOverride:
            try:
                service.set_sensor_health(sensor_id, override)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown sensor {sensor_id}") from error
            return override

        @router.post("/sensors/{sensor_id}/battery", status_code=status.HTTP_204_NO_CONTENT)
        def replace_battery(sensor_id: str) -> None:
            try:
                service.replace_battery(sensor_id)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown sensor {sensor_id}") from error

        @router.post("/sensors/{sensor_id}/signal", status_code=status.HTTP_204_NO_CONTENT)
        def fix_signal(sensor_id: str) -> None:
            try:
                service.fix_signal(sensor_id)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown sensor {sensor_id}") from error

        @router.delete("/sensors/health")
        def clear_sensor_health() -> None:
            service.clear_sensor_health()

        @router.post("/leaks/reset")
        def reset_leak_totals() -> LeakLedgerView:
            service.reset_leak_totals()
            return service.leaks()

        @router.get("/clock")
        def get_clock() -> ClockSetting:
            return service.clock()

        @router.put("/clock")
        def put_clock(setting: ClockSetting) -> ClockSetting:
            return service.set_clock(setting)

        @router.get("/telemetry")
        def get_telemetry() -> TelemetryView:
            return service.telemetry()

        @router.get("/demand")
        def get_demand() -> DemandSettings:
            return service.demand()

        @router.put("/demand")
        def put_demand(settings: DemandSettings) -> DemandSettings:
            return service.set_demand(settings)
