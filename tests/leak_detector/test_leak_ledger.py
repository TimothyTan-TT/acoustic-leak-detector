from datetime import UTC, datetime, timedelta

import pytest

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.service.leak_ledger import LeakLedger


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def test_losses_accumulate_until_repaired() -> None:
    clock = FakeClock()
    ledger = LeakLedger(clock)
    ledger.add("a", PipeLocation(pipe_id="P", offset_m=1.0), intensity=1.0, work_order="WO-101")
    clock.now += timedelta(seconds=10)  # ten demo minutes at 15 L/min
    view = ledger.view()
    assert view.leak_flow_lpm == pytest.approx(15.0)
    assert view.water_lost_l == pytest.approx(150.0)
    assert view.cost_sgd == pytest.approx(0.225, abs=0.01)
    assert ledger.repair("a")
    assert not ledger.repair("a")
    clock.now += timedelta(seconds=10)
    after = ledger.view()
    assert after.active == []
    assert after.water_lost_l == pytest.approx(150.0)


def test_no_limit_and_pruning() -> None:
    ledger = LeakLedger(FakeClock())
    for i in range(30):
        ledger.add(str(i), PipeLocation(pipe_id="P" if i % 2 else "Q", offset_m=0.0), intensity=0.0, work_order=None)
    assert len(ledger.view().active) == 30  # a disaster can start any number of leaks; none is closed by itself
    ledger.keep_pipes(["P"])
    assert {leak.location.pipe_id for leak in ledger.view().active} == {"P"}
    assert ledger.repair_all() > 0
    assert ledger.view().active == []


def test_leak_counts_survive_repair_and_follow_layout() -> None:
    ledger = LeakLedger(FakeClock())
    for leak_id, pipe_id in (("a", "P"), ("b", "P"), ("c", "Q")):
        ledger.add(leak_id, PipeLocation(pipe_id=pipe_id, offset_m=0.0), intensity=0.5, work_order=None)
    ledger.repair_all()
    assert ledger.view().leak_counts == {"P": 2, "Q": 1}
    ledger.keep_pipes(["Q"])
    assert ledger.view().leak_counts == {"Q": 1}


def test_leak_without_water_supply_loses_nothing() -> None:
    clock = FakeClock()
    ledger = LeakLedger(clock)
    ledger.add("a", PipeLocation(pipe_id="P", offset_m=1.0), intensity=1.0, work_order=None)  # 15 L/min
    clock.now += timedelta(seconds=10)
    ledger.set_dry_pipes({"P"})  # its pumps fail: 150 L lost so far
    clock.now += timedelta(seconds=100)
    view = ledger.view()
    assert view.water_lost_l == pytest.approx(150.0)
    assert view.leak_flow_lpm == 0.0
    assert view.active[0].flowing is False
    assert view.active[0].minutes_running == pytest.approx(110.0)  # it is still there, waiting for repair
    ledger.set_dry_pipes(set())  # supply back
    clock.now += timedelta(seconds=10)
    assert ledger.view().water_lost_l == pytest.approx(300.0)
    ledger.reset_totals()
    clock.now += timedelta(seconds=2)
    assert ledger.view().water_lost_l == pytest.approx(30.0)
    ledger.set_dry_pipes({"P"})
    clock.now += timedelta(seconds=5)
    assert ledger.repair("a")
    assert ledger.view().water_lost_l == pytest.approx(30.0)
