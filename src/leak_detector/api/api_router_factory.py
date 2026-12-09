from typing import Any

from fastapi import APIRouter, HTTPException, Response, status

from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.analysis.pipe_sound import PipeSound
from leak_detector.api.http_errors import HttpErrors
from leak_detector.api.network_view import NetworkView
from leak_detector.api.sensor_status_update import SensorStatusUpdate
from leak_detector.api.tap_state_update import TapStateUpdate
from leak_detector.api.wav_encoder import WavEncoder
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.service.leak_ledger_view import LeakLedgerView
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.service.pipe_recording import PipeRecording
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
        """Build the /api router with every dashboard route bound to the service."""
        router = APIRouter(prefix="/api")
        service = self._service

        @router.get("/network")
        def get_network() -> NetworkView:
            """Sensors, pipes and taps with their live status."""
            return NetworkView.of(service.network)

        @router.put("/sensors/{sensor_id}/status")
        def put_sensor_status(sensor_id: str, update: SensorStatusUpdate) -> NetworkView:
            """Set a sensor online, offline or faulty by hand."""
            with HttpErrors.unknown("sensor", sensor_id):
                service.set_sensor_status(sensor_id, update.status)
            return NetworkView.of(service.network)

        @router.put("/taps/{tap_id}/state")
        def put_tap_state(tap_id: str, update: TapStateUpdate) -> NetworkView:
            """Turn a tap on, off or back to automatic."""
            with HttpErrors.unknown("tap", tap_id):
                service.set_tap_state(tap_id, update.state)
            return NetworkView.of(service.network)

        @router.post("/simulations")
        def post_simulation(request: SimulationRequest) -> SimulationOutcome:
            """Run a simulated event (random when the body is empty) and return the AI's verdict."""
            try:
                return service.simulate(request)
            except KeyError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error.args[0])) from error
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error

        @router.get("/events")
        def get_events() -> list[SimulationOutcome]:
            """Recent events, newest first."""
            return service.history()

        @router.post("/events/{event_id}/summary")
        def post_summary(event_id: str) -> EventSummary:
            """AI-written summary and work order for an event."""
            try:
                return service.summarise(event_id)
            except UnknownEventError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown event {event_id}") from error

        @router.get("/layout")
        def get_layout() -> BuildingLayout:
            """The current building layout."""
            return service.layout()

        @router.put("/layout")
        def put_layout(layout: BuildingLayout) -> BuildingLayout:
            """Replace the building layout (validated); active leaks follow their pipes."""
            service.replace_layout(layout)
            return service.layout()

        @router.post("/layout/generate")
        def generate_layout(parameters: LayoutParameters) -> BuildingLayout:
            """A generated building to edit. Nothing changes until it is saved with PUT /layout."""
            return DemoBuildingFactory().create_layout(parameters)

        @router.get("/leaks")
        def get_leaks() -> LeakLedgerView:
            """Active leaks, water lost and leak counts per pipe."""
            return service.leaks()

        @router.delete("/leaks/{leak_id}")
        def repair_leak(leak_id: str) -> LeakLedgerView:
            """Repair one active leak."""
            if not service.repair_leak(leak_id):
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"No active leak {leak_id}")
            return service.leaks()

        @router.delete("/leaks")
        def repair_all_leaks() -> LeakLedgerView:
            """Repair every active leak."""
            service.repair_all_leaks()
            return service.leaks()

        self._add_live_routes(router)
        self._add_pump_routes(router, service)
        self._add_sound_routes(router, service)

        @router.get("/model")
        def get_model() -> ModelDescription:
            """The classifier in use and its validation accuracy."""
            return service.describe_model()

        return router

    @staticmethod
    def _wav(sound: PipeSound) -> Response:
        """A sound as a WAV response; ``X-Channel-Sensors`` names the sensor on each channel, left first."""
        return Response(
            WavEncoder.encode(sound.channels, sound.sample_rate_hz),
            media_type="audio/wav",
            headers={"X-Channel-Sensors": ",".join(sound.sensor_ids), "Cache-Control": "no-store"},
        )

    @classmethod
    def _add_sound_routes(cls, router: APIRouter, service: MonitoringService) -> None:
        """Routes to listen to an active leak and to a pipe's last ten seconds."""
        wav: dict[int | str, dict[str, Any]] = {
            200: {"content": {"audio/wav": {}}, "description": "Stereo WAV, one sensor per channel"}
        }

        @router.get("/leaks/{leak_id}/sound", response_class=Response, responses=wav)
        def get_leak_sound(leak_id: str) -> Response:
            """What the two sensors bracketing an active leak hear (simulated): a stereo WAV for looping.

            404 for no such active leak, 422 when nothing can hear it.
            """
            with HttpErrors.unknown_or_invalid("active leak", leak_id):
                return cls._wav(service.leak_sound(leak_id))

        @router.get("/pipes/{pipe_id}/recording")
        def get_pipe_recording(pipe_id: str, until_s: int | None = None) -> PipeRecording:
            """What happened on a pipe each second of its last ten, up to ``until_s`` (Unix time; default now)."""
            with HttpErrors.unknown_or_invalid("pipe", pipe_id):
                return service.pipe_recording(pipe_id, until_s)

        @router.get("/pipes/{pipe_id}/recording.wav", response_class=Response, responses=wav)
        def get_pipe_recording_sound(pipe_id: str, until_s: int | None = None) -> Response:
            """The pipe's last ten seconds as its two end sensors recorded them: start sensor left, end sensor right.

            Pass the ``until_s`` from ``/recording`` to get the sound of exactly that window.
            """
            with HttpErrors.unknown_or_invalid("pipe", pipe_id):
                return cls._wav(service.pipe_recording_sound(pipe_id, until_s))

    @staticmethod
    def _add_pump_routes(router: APIRouter, service: MonitoringService) -> None:
        """Routes to swap the duty pump and repair failed pumps."""

        @router.put("/pumps/{sensor_id}/duty")
        def put_duty_pump(sensor_id: str) -> NetworkView:
            """Run this pump and put the others in its set on standby."""
            with HttpErrors.unknown_or_invalid("sensor", sensor_id):
                service.set_duty_pump(sensor_id)
            return NetworkView.of(service.network)

        @router.post("/pumps/{sensor_id}/repair")
        def post_repair_pump(sensor_id: str) -> NetworkView:
            """Repair a failed pump."""
            with HttpErrors.unknown_or_invalid("sensor", sensor_id):
                service.repair_pump(sensor_id)
            return NetworkView.of(service.network)

    def _add_live_routes(self, router: APIRouter) -> None:
        """Building clock, water use, live feed, sensor health and leak totals."""
        service = self._service

        @router.put("/sensors/{sensor_id}/health")
        def put_sensor_health(sensor_id: str, override: SensorHealthOverride) -> SensorHealthOverride:
            """Set a sensor's battery and/or signal by hand (null = automatic)."""
            with HttpErrors.unknown("sensor", sensor_id):
                service.set_sensor_health(sensor_id, override)
            return override

        @router.post("/sensors/{sensor_id}/battery", status_code=status.HTTP_204_NO_CONTENT)
        def replace_battery(sensor_id: str) -> None:
            """Put a fresh battery (100%) in a sensor."""
            with HttpErrors.unknown("sensor", sensor_id):
                service.replace_battery(sensor_id)

        @router.post("/sensors/{sensor_id}/signal", status_code=status.HTTP_204_NO_CONTENT)
        def fix_signal(sensor_id: str) -> None:
            """Restore a sensor's radio signal to a strong -60 dBm."""
            with HttpErrors.unknown("sensor", sensor_id):
                service.fix_signal(sensor_id)

        @router.delete("/sensors/health")
        def clear_sensor_health() -> None:
            """Put every sensor's battery and signal back to automatic."""
            service.clear_sensor_health()

        @router.post("/leaks/reset")
        def reset_leak_totals() -> LeakLedgerView:
            """Zero water lost, cost and leak counts; active leaks keep running."""
            service.reset_leak_totals()
            return service.leaks()

        @router.get("/clock")
        def get_clock() -> ClockSetting:
            """The building clock's time of day."""
            return service.clock()

        @router.put("/clock")
        def put_clock(setting: ClockSetting) -> ClockSetting:
            """Move the building clock; flow history restarts from there."""
            return service.set_clock(setting)

        @router.get("/telemetry")
        def get_telemetry() -> TelemetryView:
            """Simulated live feed: sensor readings and health, supply vs metered flow, night-flow check."""
            return service.telemetry()

        @router.get("/demand")
        def get_demand() -> DemandSettings:
            """Current water-use pattern."""
            return service.demand()

        @router.put("/demand")
        def put_demand(settings: DemandSettings) -> DemandSettings:
            """Change the water-use pattern (a preset or custom values)."""
            return service.set_demand(settings)
