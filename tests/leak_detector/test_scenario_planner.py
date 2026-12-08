import random
from collections import Counter

import pytest

from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest


def test_random_plans_are_valid_and_varied(network: PipeNetwork) -> None:
    planner = ScenarioPlanner(random.Random(1))
    plans = [planner.plan(SimulationRequest(), network) for _ in range(300)]
    kinds = Counter(plan.event_type for plan in plans)
    assert set(kinds) == set(EventType)
    for plan in plans:
        pipe = network.pipe(plan.location.pipe_id)
        assert 0.0 <= plan.location.offset_m <= pipe.length_m
        if plan.event_type is EventType.SENSOR_FAULT:
            assert plan.faulty_sensor_id is not None
            assert plan.fault_kind is not None
            assert plan.intensity == 0.0
        elif plan.event_type is EventType.PUMP_FAILURE:
            assert plan.pump_id == network.duty_pump_id
        else:
            assert 0.1 <= plan.intensity <= 1.0


def test_configured_plan_is_respected(network: PipeNetwork) -> None:
    planner = ScenarioPlanner(random.Random(1))
    request = SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L3-E2", position_fraction=0.25, intensity=0.8)
    plan = planner.plan(request, network)
    assert plan.event_type is EventType.LEAK
    assert plan.location.pipe_id == "P-L3-E2"
    assert plan.location.offset_m == pytest.approx(5.5)
    assert plan.intensity == 0.8
    assert plan.faulty_sensor_id is None


def test_fault_kind_alone_picks_a_pipe_end(network: PipeNetwork) -> None:
    planner = ScenarioPlanner(random.Random(1))
    plan = planner.plan(
        SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L1-W", fault_kind=FaultKind.SPIKES), network
    )
    assert plan.faulty_sensor_id in {"L1-R", "L1-W"}


def test_unknown_ids_are_rejected(network: PipeNetwork) -> None:
    planner = ScenarioPlanner()
    with pytest.raises(KeyError):
        planner.plan(SimulationRequest(pipe_id="nope"), network)
    with pytest.raises(KeyError):
        planner.plan(SimulationRequest(faulty_sensor_id="nope"), network)


def test_material_comes_from_the_pipe_unless_overridden(network: PipeNetwork) -> None:
    planner = ScenarioPlanner(random.Random(1))
    riser = planner.plan(SimulationRequest(event_type=EventType.LEAK, pipe_id="P-RISER-1"), network)
    branch = planner.plan(SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L1-W"), network)
    forced = planner.plan(
        SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L1-W", material=PipeMaterial.COPPER), network
    )
    assert riser.material is PipeMaterial.COPPER
    assert branch.material is PipeMaterial.UPVC
    assert forced.material is PipeMaterial.COPPER
