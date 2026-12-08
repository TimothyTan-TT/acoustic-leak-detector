import random
from datetime import UTC, datetime, timedelta

import pytest

from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.telemetry.flow_sample import FlowSample
from leak_detector.telemetry.night_flow_check import NightFlowCheck
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


def _sample(minute_of_day: int, supply: float) -> FlowSample:
    return FlowSample(minute=minute_of_day, minute_of_day=minute_of_day, supply_lpm=supply, metered_lpm=0.0)


def _night(check: NightFlowCheck, flows: list[float]) -> None:
    for i, flow in enumerate(flows):
        check.observe(_sample(NightFlowCheck.START_MINUTE + i, flow))


def test_waits_then_checks_then_reports_clear() -> None:
    check = NightFlowCheck()
    check.observe(_sample(60, 5.0))
    assert check.report().state == "waiting"
    _night(check, [3.0, 0.0, 2.0])
    report = check.report()
    assert report.state == "in_progress"
    assert report.minimum_lpm == 0.0
    check.observe(_sample(NightFlowCheck.END_MINUTE, 9.0))
    assert check.report().state == "clear"


def test_flow_that_never_stops_is_a_probable_leak() -> None:
    check = NightFlowCheck()
    _night(check, [2.5, 3.1, 2.4])
    check.observe(_sample(NightFlowCheck.END_MINUTE, 9.0))
    report = check.report()
    assert report.state == "leak_suspected"
    assert report.minimum_lpm == pytest.approx(2.4)
    assert "Probable leak" in report.message


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.mark.parametrize(("leak_flow", "expected"), [(None, "clear"), (3.0, "leak_suspected")])
def test_simulated_night_matches_leaks(leak_flow: float | None, expected: str) -> None:
    network = DemoBuildingFactory().create(SINGLE_RISER)
    clock = FakeClock()
    simulator = TelemetrySimulator(random.Random(5), clock)
    leaks = []
    if leak_flow is not None:
        leaks = [
            ActiveLeak(
                leak_id="x",
                location=PipeLocation(pipe_id="P-L1-W", offset_m=3.0),
                flow_lpm=leak_flow,
                started_at=clock.now,
                work_order=None,
            )
        ]
    view = simulator.snapshot(network, leaks)
    assert view.clock_minute_of_day == TelemetrySimulator.CLOCK_NOW_AT_START
    assert view.night_flow.state == "waiting"
    minutes_to_after_check = (4 * 60 + 20 - TelemetrySimulator.CLOCK_NOW_AT_START) % (24 * 60)
    for _ in range(minutes_to_after_check // 20):
        clock.now += timedelta(seconds=20)
        view = simulator.snapshot(network, leaks)
    assert view.clock_minute_of_day == 4 * 60 + 20
    assert view.night_flow.state == expected
    night = [s for s in view.flow if 2 * 60 <= s.minute_of_day < 4 * 60]
    assert max(s.metered_lpm for s in night) < 30  # an occasional flush or two, never the evening rush
