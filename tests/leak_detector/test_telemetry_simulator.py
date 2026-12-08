import random
from datetime import UTC, datetime, timedelta

import pytest

from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def network() -> PipeNetwork:
    return DemoBuildingFactory().create(SINGLE_RISER)


def _leak(network: PipeNetwork, flow: float = 15.0) -> ActiveLeak:
    pipe = next(p for p in network.pipes if p.pipe_id == "P-L2-E1")
    return ActiveLeak(
        leak_id="x",
        location=PipeLocation(pipe_id=pipe.pipe_id, offset_m=pipe.length_m / 2),
        flow_lpm=flow,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        work_order=None,
    )


def test_quiet_building_has_full_history_and_low_probabilities(network: PipeNetwork) -> None:
    view = TelemetrySimulator(random.Random(1), FakeClock()).snapshot(network, [])
    assert len(view.flow) == TelemetrySimulator.HISTORY_MINUTES
    assert all(sample.supply_lpm == sample.metered_lpm for sample in view.flow)
    assert all(0 <= sample.metered_lpm <= 24 * 9.0 for sample in view.flow)  # never more than every tap at full flow
    assert {r.sensor_id for r in view.readings} == {s.sensor_id for s in network.sensors}
    assert all(r.leak_probability is not None and r.leak_probability < 0.5 for r in view.readings)


def test_leak_raises_bracketing_sensors_and_supply(network: PipeNetwork) -> None:
    clock = FakeClock()
    simulator = TelemetrySimulator(random.Random(2), clock)
    simulator.snapshot(network, [])
    clock.now += timedelta(seconds=5)
    leak = _leak(network)
    view = simulator.snapshot(network, [leak])
    run = network.run_for(leak.location)
    assert run is not None
    loud = {r.sensor_id for r in view.readings if r.leak_probability is not None and r.leak_probability > 0.5}
    assert loud == {run.start_sensor_id, run.end_sensor_id}
    latest = view.flow[-5:]
    assert all(s.supply_lpm == pytest.approx(s.metered_lpm + 15.0, abs=0.11) for s in latest)
    assert view.flow[-1].minute - view.flow[0].minute == TelemetrySimulator.HISTORY_MINUTES - 1


def test_catch_up_is_capped(network: PipeNetwork) -> None:
    clock = FakeClock()
    simulator = TelemetrySimulator(random.Random(3), clock)
    first = simulator.snapshot(network, []).flow[-1].minute
    clock.now += timedelta(hours=5)
    view = simulator.snapshot(network, [])
    assert view.flow[-1].minute == first + TelemetrySimulator.MAX_CATCH_UP_MINUTES
    clock.now += timedelta(seconds=2)
    assert simulator.snapshot(network, []).flow[-1].minute == first + TelemetrySimulator.MAX_CATCH_UP_MINUTES + 2


def test_health_reflects_status_and_last_heard(network: PipeNetwork) -> None:
    clock = FakeClock()
    simulator = TelemetrySimulator(random.Random(4), clock)
    simulator.snapshot(network, [])
    network.set_status("PUMP", SensorStatus.OFFLINE)
    network.set_status("L1-W", SensorStatus.FAULT)
    clock.now += timedelta(seconds=30)
    readings = {r.sensor_id: r for r in simulator.snapshot(network, []).readings}
    assert readings["PUMP"].health == "offline"
    assert readings["PUMP"].leak_band_db is None
    assert readings["PUMP"].last_heard_s == pytest.approx(30.0)
    assert readings["L1-W"].health == "fault"
    assert readings["L1-W"].leak_probability is None
    assert readings["L1-R"].last_heard_s == 0.0
    assert readings["L1-R"].health in {"good", "low battery", "weak signal"}


def test_baseline_is_stable_per_sensor() -> None:
    assert TelemetrySimulator.baseline_db("L1-R") == TelemetrySimulator.baseline_db("L1-R")
    assert 38.0 <= TelemetrySimulator.baseline_db("anything") <= 44.0
