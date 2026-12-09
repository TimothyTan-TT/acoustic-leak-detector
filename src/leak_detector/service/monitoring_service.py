import math
import random
import threading
import uuid
from collections.abc import Callable
from types import MappingProxyType
from typing import ClassVar

from leak_detector.analysis.analysis_gateway import AnalysisGateway
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.analysis.pipe_sound import PipeSound
from leak_detector.building.layout_store import LayoutStore
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.domain.tap_state import TapState
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.service.event_history import EventHistory
from leak_detector.service.leak_ledger import LeakLedger
from leak_detector.service.leak_ledger_view import LeakLedgerView
from leak_detector.service.leak_relocator import LeakRelocator
from leak_detector.service.outcome_factory import OutcomeFactory
from leak_detector.service.pipe_recording import PipeRecording
from leak_detector.service.pipe_recording_renderer import PipeRecordingRenderer
from leak_detector.service.pipe_second import PipeSecond
from leak_detector.service.pipe_sound_log import PipeSoundLog
from leak_detector.service.recording_second import RecordingSecond
from leak_detector.service.simulation_outcome import SimulationOutcome
from leak_detector.service.unknown_event_error import UnknownEventError
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_plan import ScenarioPlan
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest
from leak_detector.telemetry.clock_setting import ClockSetting
from leak_detector.telemetry.day_type import DayType
from leak_detector.telemetry.demand_preset import DemandPreset
from leak_detector.telemetry.demand_settings import DemandSettings
from leak_detector.telemetry.sensor_health_override import SensorHealthOverride
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator
from leak_detector.telemetry.telemetry_view import TelemetryView


class MonitoringService:
    """Runs simulated events through the analysis engine and keeps the network state."""

    HISTORY_SIZE = 50
    LISTEN_SECONDS = 4.0
    DAY_TYPE_OF_PRESET: ClassVar[MappingProxyType[DemandPreset, DayType]] = MappingProxyType(
        {DemandPreset.WEEKDAY: DayType.WEEKDAY, DemandPreset.WEEKEND: DayType.WEEKEND}
    )
    """Water-use patterns that belong to a kind of day; the clock and the pattern are kept in step."""
    """Length of the sound clip of a leak; the browser loops it."""

    def __init__(
        self,
        network: PipeNetwork,
        planner: ScenarioPlanner,
        gateway: AnalysisGateway,
        *,
        store: LayoutStore | None = None,
        layout_name: str = "Demo building",
        ledger: LeakLedger | None = None,
        telemetry: TelemetrySimulator | None = None,
        sound_log: PipeSoundLog | None = None,
    ) -> None:
        self._network = network
        self._sounds = sound_log or PipeSoundLog()
        self._recordings = PipeRecordingRenderer(gateway)
        self._layout_name = layout_name
        self._planner = planner
        self._gateway = gateway
        self._store = store or LayoutStore(None)
        self._ledger = ledger or LeakLedger()
        self._telemetry = telemetry or TelemetrySimulator(random.Random())
        self._outcomes = OutcomeFactory(gateway)
        self._history = EventHistory(self.HISTORY_SIZE)
        self._repair_listeners: list[Callable[[ActiveLeak], None]] = []
        self._lock = threading.Lock()
        self._sounds.observe(self._network, self._ledger.view().active)  # every pipe is recorded from the start

    def add_repair_listener(self, listener: Callable[[ActiveLeak], None]) -> None:
        """Call ``listener`` with each leak an operator repairs (one at a time or with Repair all).

        It runs after the service's lock is released, so it may call back into the service.
        """
        self._repair_listeners.append(listener)

    @property
    def network(self) -> PipeNetwork:
        """The live pipe network, with flat batteries and dry pipes brought up to date."""
        with self._lock:
            self._sync()
            return self._network

    def layout(self) -> BuildingLayout:
        """The current building as a saveable layout."""
        with self._lock:
            return self._network.to_layout(self._layout_name)

    def replace_layout(self, layout: BuildingLayout) -> None:
        """Swap in an edited building. Sensors that keep their id keep their status."""
        network = PipeNetwork.from_layout(layout)
        with self._lock:
            network.copy_statuses_from(self._network)
            self._ledger.relocate(LeakRelocator(self._network, network).relocate)
            self._ledger.keep_pipes(p.pipe_id for p in layout.pipes)
            self._network = network
            self._layout_name = layout.name
            self._sync()
            self._store.save(layout)

    def simulate(self, request: SimulationRequest) -> SimulationOutcome:
        """Plan an event, let the two bracketing sensors 'hear' it, and analyse the result."""
        with self._lock:
            self._sync()  # a sensor whose battery just went flat no longer hears anything
            plan = self._planner.plan(request, self._network)
            run = self._network.run_for(plan.location)
            event_id = uuid.uuid4().hex[:12]
            if plan.event_type is EventType.PUMP_FAILURE:
                outcome = self._outcomes.pump_failure(self._network, event_id, plan)
            elif run is None:
                outcome = self._outcomes.unheard(event_id, plan)
            else:
                self._check_fault_target(plan, run)
                outcome = self._outcomes.analysed(self._network, event_id, plan, run)
            if plan.event_type is EventType.LEAK:
                self._ledger.add(outcome.event_id, plan.location, plan.intensity, outcome.work_order, plan.tap_id)
            caused = []
            for i, (location, intensity) in enumerate(self._planner.quake_cracks(plan, self._network), start=1):
                caused.append(leak_id := f"{event_id}-q{i}")
                self._ledger.add(leak_id, location, intensity, None, cause="earthquake")
            if caused:
                outcome = outcome.model_copy(update={"caused_leak_ids": caused})
            self._sounds.add_event(plan)  # before _sync, so a new leak's first second is the event itself
            self._sync()  # a failed pump can leave part of the building, and its leaks, without water
            self._history.remember(outcome)
            return outcome

    def leaks(self) -> LeakLedgerView:
        """Active leaks, water lost and leak counts."""
        with self._lock:
            self._sync()
            return self._ledger.view()

    def telemetry(self) -> TelemetryView:
        """Simulated live feed: sensor readings and health, and supply vs metered flow."""
        with self._lock:
            self._sync()
            snapshot = self._telemetry.snapshot(self._network, self._ledger.view().active)
            self._sync()  # batteries drained a little while being read
            return snapshot

    def demand(self) -> DemandSettings:
        """Current water-use settings."""
        with self._lock:
            return self._telemetry.demand

    def set_demand(self, settings: DemandSettings) -> DemandSettings:
        """Apply new water-use settings. A named preset replaces the individual values.

        Picking the weekday or weekend pattern also moves the building clock to that kind of day.
        """
        if settings.preset is not DemandPreset.CUSTOM:
            settings = DemandSettings.of_preset(settings.preset)
        with self._lock:
            self._telemetry.set_demand(settings)
            day_type = self.DAY_TYPE_OF_PRESET.get(settings.preset)
            if day_type is not None:
                self._telemetry.day_type = day_type
            return settings

    def repair_leak(self, leak_id: str) -> bool:
        """Repair one leak; False if no such active leak."""
        with self._lock:
            leak = next((leak for leak in self._ledger.view().active if leak.leak_id == leak_id), None)
            repaired = self._ledger.repair(leak_id)
            self._sync()  # the pipe goes quiet in its recording
        if repaired and leak is not None:
            self._announce_repairs([leak])
        return repaired

    def leak_sound(self, leak_id: str) -> PipeSound:
        """What the two sensors bracketing an active leak hear right now (simulated), for listening to it.

        Raises KeyError when there is no such active leak, and ValueError when the leak makes no sound a sensor
        could pick up: its pipe has no water, or no two working sensors bracket it.
        """
        with self._lock:
            self._sync()
            leak = next((leak for leak in self._ledger.view().active if leak.leak_id == leak_id), None)
            if leak is None:
                raise KeyError(leak_id)
            if not leak.flowing:
                raise ValueError(
                    "This leak's pipe has no water right now (its pumps have failed), so it makes no sound"
                )
            run = self._network.run_for(leak.location)
            if run is None:
                raise ValueError("No two working sensors bracket this leak, so no sensor can hear it")
            plan = ScenarioPlan(
                event_type=EventType.LEAK,
                location=leak.location,
                intensity=LeakLedger.intensity_for(leak.flow_lpm),
                material=self._network.pipe(leak.location.pipe_id).material,
                tap_id=leak.tap_id,
            )
            # Inside the lock: the synthesizers are shared with simulate() and are not thread-safe.
            return self._gateway.listen(plan, run, self.LISTEN_SECONDS)

    def pipe_recording(self, pipe_id: str, until_s: int | None = None) -> PipeRecording:
        """What happened on a pipe each second of its last ten (by default up to now); the sound is
        ``pipe_recording_sound`` with the same ``until_s``.

        Raises KeyError for an unknown pipe and ValueError for a window in the future or older than the log keeps.
        """
        pipe, until, seconds = self._pipe_seconds(pipe_id, until_s)
        return PipeRecording(
            pipe_id=pipe.pipe_id,
            sensor_ids=(pipe.start_sensor_id, pipe.end_sensor_id),
            until_s=until,
            seconds=[RecordingSecond.of(second) for second in seconds],
        )

    def pipe_recording_sound(self, pipe_id: str, until_s: int | None = None) -> PipeSound:
        """The sound of a pipe's last ten seconds as its two end sensors recorded it. Errors as ``pipe_recording``."""
        pipe, _, seconds = self._pipe_seconds(pipe_id, until_s)
        return self._recordings.render(pipe, seconds)  # outside the lock: rendering shares nothing

    def _pipe_seconds(self, pipe_id: str, until_s: int | None) -> tuple[Pipe, int, list[PipeSecond]]:
        """The pipe, the end of the window, and the logged seconds before it."""
        with self._lock:
            pipe = self._network.pipe(pipe_id)
            self._sync()
            now = math.floor(self._sounds.now())
            until = now if until_s is None else until_s
            if until > now:
                raise ValueError("A recording can't end in the future")
            if until < self._sounds.earliest_until():
                raise ValueError(f"Only the last {PipeSoundLog.KEEP_S} seconds are kept")
            return pipe, until, self._sounds.seconds(pipe_id, until)

    def reset_leak_totals(self) -> None:
        """Zero water lost, cost and leak counts while active leaks keep running."""
        with self._lock:
            self._ledger.reset_totals()

    def clock(self) -> ClockSetting:
        """The building clock's current time of day."""
        with self._lock:
            return ClockSetting(minute_of_day=self._telemetry.clock_minute_of_day, day_type=self._telemetry.day_type)

    def set_clock(self, setting: ClockSetting) -> ClockSetting:
        """Move the building clock to a chosen time of day and, if given, a weekday or the weekend.

        While water use follows the weekday or weekend pattern, changing the day switches to the other
        pattern. A quiet or custom pattern is kept as the operator set it.
        """
        with self._lock:
            self._sync()
            if setting.day_type is not None and setting.day_type is not self._telemetry.day_type:
                self._telemetry.day_type = setting.day_type
                if self._telemetry.demand.preset in self.DAY_TYPE_OF_PRESET:
                    self._telemetry.set_demand(DemandSettings.of_preset(DemandPreset(setting.day_type.value)))
            leak_flow = self._ledger.view().leak_flow_lpm
            self._telemetry.set_time(setting.minute_of_day, leak_flow)
            return ClockSetting(minute_of_day=setting.minute_of_day, day_type=self._telemetry.day_type)

    def repair_all_leaks(self) -> int:
        """Repair every active leak; returns how many were repaired."""
        with self._lock:
            leaks = self._ledger.view().active
            count = self._ledger.repair_all()
            self._sync()
        self._announce_repairs(leaks)
        return count

    def _announce_repairs(self, leaks: list[ActiveLeak]) -> None:
        """Tell the repair listeners about leaks just repaired (called without the lock held)."""
        for leak in leaks:
            for listener in self._repair_listeners:
                listener(leak)

    def summarise(self, event_id: str) -> EventSummary:
        """AI summary for an analysed event. Cached, because it may call an LLM."""
        with self._lock:
            cached = self._history.summary(event_id)
            if cached is not None:
                return cached
            outcome = self._history.outcome(event_id)
        if outcome is None:
            raise UnknownEventError(event_id)
        if outcome.analysis is None:
            summary = EventSummary(
                event_id=event_id, summary=outcome.note or "No sensor heard this event.", source="system"
            )
        else:
            summary = self._gateway.summarise(event_id)
        with self._lock:
            self._history.keep_summary(summary)
        return summary

    def history(self) -> list[SimulationOutcome]:
        """Recent events, newest first."""
        with self._lock:
            return self._history.newest_first()

    def set_sensor_status(self, sensor_id: str, status: SensorStatus) -> None:
        """Set a sensor online, offline or faulty; KeyError if unknown."""
        with self._lock:
            self._network.set_status(sensor_id, status)
            self._sync()  # pipe recordings go silent on this sensor's side from now

    def set_sensor_health(self, sensor_id: str, override: SensorHealthOverride) -> None:
        """Override a sensor's battery and/or signal; KeyError if unknown."""
        with self._lock:
            self._network.sensor(sensor_id)  # raises KeyError for an unknown sensor
            self._telemetry.set_sensor_health(sensor_id, override)
            self._sync()

    def replace_battery(self, sensor_id: str) -> None:
        """Fit a fresh battery; KeyError if unknown."""
        with self._lock:
            self._network.sensor(sensor_id)  # raises KeyError for an unknown sensor
            self._telemetry.replace_battery(sensor_id)
            self._sync()

    def fix_signal(self, sensor_id: str) -> None:
        """Restore a sensor's radio signal; KeyError if unknown."""
        with self._lock:
            self._network.sensor(sensor_id)  # raises KeyError for an unknown sensor
            self._telemetry.fix_signal(sensor_id)

    def clear_sensor_health(self) -> None:
        """Return every sensor's battery and signal to automatic."""
        with self._lock:
            self._telemetry.clear_sensor_health()
            self._sync()

    def set_duty_pump(self, sensor_id: str) -> None:
        """Run this pump and put the rest of its set on standby."""
        with self._lock:
            self._network.set_duty_pump(sensor_id)
            self._sync()

    def repair_pump(self, sensor_id: str) -> None:
        """Repair a failed pump."""
        with self._lock:
            self._network.repair_pump(sensor_id)
            self._sync()

    def set_tap_state(self, tap_id: str, state: TapState) -> None:
        """Force a tap on or off, or back to automatic."""
        with self._lock:
            self._network.set_tap_state(tap_id, state)

    def describe_model(self) -> ModelDescription:
        """The classifier in use."""
        return self._gateway.describe_model()

    def _sync(self) -> None:
        """Carry the live state across: flat batteries stop sensors hearing, and dry pipes stop leaks losing water.

        Call with the lock held.
        """
        self._network.set_flat_batteries(self._telemetry.flat_battery_ids())
        self._ledger.set_dry_pipes(self._network.dry_pipe_ids())
        self._sounds.observe(self._network, self._ledger.view().active)  # stores a snapshot only on a change

    def _check_fault_target(self, plan: ScenarioPlan, run: PipeRun) -> None:
        """Refuse a requested sensor fault on a sensor that doesn't listen to the event's pipe."""
        listening = {run.start_sensor_id, run.end_sensor_id}
        if plan.faulty_sensor_id is not None and plan.faulty_sensor_id not in listening:
            raise ValueError(
                f"Sensor {plan.faulty_sensor_id} does not listen to this pipe; choose one of {sorted(listening)}"
            )
