from datetime import UTC, datetime

from leak_detector.analysis.analysis_gateway import AnalysisGateway
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.service.pump_failure import PumpFailure
from leak_detector.service.simulation_outcome import SimulationOutcome
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_plan import ScenarioPlan


class OutcomeFactory:
    """Turns a planned event into a ``SimulationOutcome``: analysed, unheard, or a pump failure.

    Applies the event's side effects to the network (faulty sensors, failed pumps) and numbers
    the work orders raised for confirmed leaks. Not thread-safe; the owner serialises access.
    """

    def __init__(self, gateway: AnalysisGateway) -> None:
        self._gateway = gateway
        self._work_orders = 0

    def analysed(self, network: PipeNetwork, event_id: str, plan: ScenarioPlan, run: PipeRun) -> SimulationOutcome:
        """Let the two sensors bracketing ``run`` hear the event and record the AI's verdict.

        Sensors the AI flags as faulty are marked FAULT, the localisation error against the
        simulated source is measured, and a confirmed leak gets the next work-order number.
        """
        analysis = self._gateway.analyse(event_id, plan, run)
        for fault in analysis.sensor_faults:
            network.set_status(fault.sensor_id, SensorStatus.FAULT)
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

    @staticmethod
    def pump_failure(network: PipeNetwork, event_id: str, plan: ScenarioPlan) -> SimulationOutcome:
        """Break the planned pump, let a standby take over if one can, and explain the effect on supply."""
        assert plan.pump_id is not None  # the planner always names the pump
        takeover = network.fail_pump(plan.pump_id)
        if takeover is not None:
            note = f"Pump {plan.pump_id} failed. Standby pump {takeover} took over, so water supply continues."
        elif network.duty_pump_id is None:
            note = f"Pump {plan.pump_id} failed and no working pump is left: the building has no water supply."
        elif network.pump_set(plan.pump_id) - {plan.pump_id} <= network.failed_pump_ids:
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

    @staticmethod
    def unheard(event_id: str, plan: ScenarioPlan) -> SimulationOutcome:
        """An event on a pipe that no two online sensors bracket, so nothing was analysed."""
        return SimulationOutcome(
            event_id=event_id,
            created_at=datetime.now(UTC),
            scenario=plan,
            listening_sensor_ids=[],
            analysis=None,
            location_error_m=None,
            note="No two online sensors bracket this pipe, so the event went undetected.",
        )
