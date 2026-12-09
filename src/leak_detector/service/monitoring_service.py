import random
import threading
import uuid
from collections import OrderedDict
from datetime import UTC, datetime

from leak_detector.analysis.analysis_gateway import AnalysisGateway
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.building.layout_store import LayoutStore
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.domain.tap_state import TapState
from leak_detector.service.leak_ledger import LeakLedger
from leak_detector.service.leak_ledger_view import LeakLedgerView
from leak_detector.service.leak_relocator import LeakRelocator
from leak_detector.service.pump_failure import PumpFailure
from leak_detector.service.simulation_outcome import SimulationOutcome
from leak_detector.service.unknown_event_error import UnknownEventError
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_plan import ScenarioPlan
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest
from leak_detector.telemetry.clock_setting import ClockSetting
from leak_detector.telemetry.demand_preset import DemandPreset
from leak_detector.telemetry.demand_settings import DemandSettings
from leak_detector.telemetry.sensor_health_override import SensorHealthOverride
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator
from leak_detector.telemetry.telemetry_view import TelemetryView


class MonitoringService:
    """Runs simulated events through the analysis engine and keeps the network state."""

    HISTORY_SIZE = 50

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
    ) -> None:
        self._network = network
        self._layout_name = layout_name
        self._planner = planner
        self._gateway = gateway
        self._store = store or LayoutStore(None)
        self._ledger = ledger or LeakLedger()
        self._telemetry = telemetry or TelemetrySimulator(random.Random())
        self._work_orders = 0
        self._history: OrderedDict[str, SimulationOutcome] = OrderedDict()
        self._summaries: dict[str, EventSummary] = {}
        self._lock = threading.Lock()

    @property
    def network(self) -> PipeNetwork:
        with self._lock:
            self._sync()
            return self._network

    def layout(self) -> BuildingLayout:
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
                outcome = self._pump_failure(event_id, plan)
            elif run is None:
                outcome = self._unheard(event_id, plan)
            else:
                self._check_fault_target(plan, run)
                outcome = self._analyse(event_id, plan, run)
            if plan.event_type is EventType.LEAK:
                self._ledger.add(outcome.event_id, plan.location, plan.intensity, outcome.work_order, plan.tap_id)
            caused = []
            for i, (location, intensity) in enumerate(self._planner.quake_cracks(plan, self._network), start=1):
                caused.append(leak_id := f"{event_id}-q{i}")
                self._ledger.add(leak_id, location, intensity, None, cause="earthquake")
            if caused:
                outcome = outcome.model_copy(update={"caused_leak_ids": caused})
            self._sync()  # a failed pump can leave part of the building, and its leaks, without water
            self._remember(outcome)
            return outcome

    def leaks(self) -> LeakLedgerView:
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
        with self._lock:
            return self._telemetry.demand

    def set_demand(self, settings: DemandSettings) -> DemandSettings:
        """Apply new water-use settings. A named preset replaces the individual values."""
        if settings.preset is not DemandPreset.CUSTOM:
            settings = DemandSettings.of_preset(settings.preset)
        with self._lock:
            self._telemetry.set_demand(settings)
            return settings

    def repair_leak(self, leak_id: str) -> bool:
        with self._lock:
            return self._ledger.repair(leak_id)

    def reset_leak_totals(self) -> None:
        with self._lock:
            self._ledger.reset_totals()

    def clock(self) -> ClockSetting:
        with self._lock:
            return ClockSetting(minute_of_day=self._telemetry.clock_minute_of_day)

    def set_clock(self, setting: ClockSetting) -> ClockSetting:
        """Move the building clock to a chosen time of day."""
        with self._lock:
            self._sync()
            leak_flow = self._ledger.view().leak_flow_lpm
            self._telemetry.set_time(setting.minute_of_day, leak_flow)
            return setting

    def repair_all_leaks(self) -> int:
        with self._lock:
            return self._ledger.repair_all()

    def summarise(self, event_id: str) -> EventSummary:
        """AI summary for an analysed event. Cached, because it may call an LLM."""
        with self._lock:
            if event_id in self._summaries:
                return self._summaries[event_id]
            outcome = self._history.get(event_id)
        if outcome is None:
            raise UnknownEventError(event_id)
        if outcome.analysis is None:
            summary = EventSummary(
                event_id=event_id, summary=outcome.note or "No sensor heard this event.", source="system"
            )
        else:
            summary = self._gateway.summarise(event_id)
        with self._lock:
            self._summaries[event_id] = summary
        return summary

    def history(self) -> list[SimulationOutcome]:
        with self._lock:
            return list(reversed(self._history.values()))

    def set_sensor_status(self, sensor_id: str, status: SensorStatus) -> None:
        with self._lock:
            self._network.set_status(sensor_id, status)

    def set_sensor_health(self, sensor_id: str, override: SensorHealthOverride) -> None:
        with self._lock:
            self._network.sensor(sensor_id)  # raises KeyError for an unknown sensor
            self._telemetry.set_sensor_health(sensor_id, override)
            self._sync()

    def replace_battery(self, sensor_id: str) -> None:
        with self._lock:
            self._network.sensor(sensor_id)  # raises KeyError for an unknown sensor
            self._telemetry.replace_battery(sensor_id)
            self._sync()

    def fix_signal(self, sensor_id: str) -> None:
        with self._lock:
            self._network.sensor(sensor_id)  # raises KeyError for an unknown sensor
            self._telemetry.fix_signal(sensor_id)

    def clear_sensor_health(self) -> None:
        with self._lock:
            self._telemetry.clear_sensor_health()
            self._sync()

    def set_duty_pump(self, sensor_id: str) -> None:
        with self._lock:
            self._network.set_duty_pump(sensor_id)
            self._sync()

    def repair_pump(self, sensor_id: str) -> None:
        with self._lock:
            self._network.repair_pump(sensor_id)
            self._sync()

    def set_tap_state(self, tap_id: str, state: TapState) -> None:
        with self._lock:
            self._network.set_tap_state(tap_id, state)

    def describe_model(self) -> ModelDescription:
        return self._gateway.describe_model()

    def _sync(self) -> None:
        """Carry the live state across: flat batteries stop sensors hearing, and dry pipes stop leaks losing water.

        Call with the lock held.
        """
        self._network.set_flat_batteries(self._telemetry.flat_battery_ids())
        self._ledger.set_dry_pipes(self._network.dry_pipe_ids())

    def _analyse(self, event_id: str, plan: ScenarioPlan, run: PipeRun) -> SimulationOutcome:
        analysis = self._gateway.analyse(event_id, plan, run)
        for fault in analysis.sensor_faults:
            self._network.set_status(fault.sensor_id, SensorStatus.FAULT)
        error = None
        if analysis.estimated_location is not None and plan.event_type is not EventType.SENSOR_FAULT:
            error = round(abs(run.position_of(analysis.estimated_location) - run.position_of(plan.location)), 2)
        work_order = None
        if analysis.is_leak:
            self._work_orders += 1
            work_order = f"WO-{100 + self._work_orders}"
        return SimulationOutcome(
            event_id=event_id,
            created_at=datetime.now(UTC),
            scenario=plan,
            listening_sensor_ids=[run.start_sensor_id, run.end_sensor_id],
            analysis=analysis,
            location_error_m=error,
            work_order=work_order,
        )

    def _pump_failure(self, event_id: str, plan: ScenarioPlan) -> SimulationOutcome:
        assert plan.pump_id is not None  # the planner always names the pump
        takeover = self._network.fail_pump(plan.pump_id)
        if takeover is not None:
            note = f"Pump {plan.pump_id} failed. Standby pump {takeover} took over, so water supply continues."
        elif self._network.duty_pump_id is None:
            note = f"Pump {plan.pump_id} failed and no working pump is left: the building has no water supply."
        elif self._network.pump_set(plan.pump_id) - {plan.pump_id} <= self._network.failed_pump_ids:
            note = (
                f"Pump {plan.pump_id} failed and no other pump in its set works: "
                "the floors it feeds have no water until it is repaired."
            )
        else:
            note = f"Standby pump {plan.pump_id} failed. The running pump is unaffected, but there is no backup."
        return SimulationOutcome(
            event_id=event_id,
            created_at=datetime.now(UTC),
            scenario=plan,
            listening_sensor_ids=[],
            analysis=None,
            location_error_m=None,
            note=note,
            pump_failure=PumpFailure(failed_pump_id=plan.pump_id, takeover_pump_id=takeover),
        )

    def _unheard(self, event_id: str, plan: ScenarioPlan) -> SimulationOutcome:
        return SimulationOutcome(
            event_id=event_id,
            created_at=datetime.now(UTC),
            scenario=plan,
            listening_sensor_ids=[],
            analysis=None,
            location_error_m=None,
            note="No two online sensors bracket this pipe, so the event went undetected.",
        )

    def _check_fault_target(self, plan: ScenarioPlan, run: PipeRun) -> None:
        listening = {run.start_sensor_id, run.end_sensor_id}
        if plan.faulty_sensor_id is not None and plan.faulty_sensor_id not in listening:
            raise ValueError(
                f"Sensor {plan.faulty_sensor_id} does not listen to this pipe; choose one of {sorted(listening)}"
            )

    def _remember(self, outcome: SimulationOutcome) -> None:
        self._history[outcome.event_id] = outcome
        while len(self._history) > self.HISTORY_SIZE:
            evicted, _ = self._history.popitem(last=False)
            self._summaries.pop(evicted, None)
