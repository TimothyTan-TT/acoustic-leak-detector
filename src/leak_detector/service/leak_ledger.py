from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.service.leak_ledger_view import LeakLedgerView


class LeakLedger:
    """Tracks simulated leaks that are still running and the water they waste.

    The demo clock runs fast (one real second is one building minute) so losses
    add up visibly. Flow and water price are demo assumptions. A leak in a part of
    the building with no water supply (its pumps have all failed) loses nothing
    until the supply comes back. There is no limit on how many leaks run at once.
    """

    DEMO_MINUTES_PER_SECOND = 1.0
    PRICE_SGD_PER_M3 = 1.50

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._active: dict[str, ActiveLeak] = {}
        self._lost_by_repaired_l = 0.0
        self._leak_counts: dict[str, int] = {}
        self._counted_from: datetime | None = None
        # Water each leak lost up to ``_settled_at`` (since the totals were reset); it flows on from there unless dry.
        self._settled_l: dict[str, float] = {}
        self._settled_at: dict[str, datetime] = {}
        self._dry_pipes: set[str] = set()

    @staticmethod
    def flow_for(intensity: float) -> float:
        """Leak flow in L/min for a simulated intensity (0.5 to 15 L/min, a demo guess)."""
        return round(0.5 + 14.5 * intensity, 1)

    @staticmethod
    def intensity_for(flow_lpm: float) -> float:
        """The simulated intensity (0 to 1) behind a leak flow: ``flow_for`` the other way round."""
        return min(1.0, max(0.0, (flow_lpm - 0.5) / 14.5))

    def add(  # noqa: PLR0917 - every field of a new leak
        self,
        leak_id: str,
        location: PipeLocation,
        intensity: float,
        work_order: str | None,
        tap_id: str | None = None,
        cause: str | None = None,
    ) -> None:
        """Start tracking a new active leak and count it against its pipe."""
        self._leak_counts[location.pipe_id] = self._leak_counts.get(location.pipe_id, 0) + 1
        now = self._clock()
        self._settled_l[leak_id] = 0.0
        self._settled_at[leak_id] = now
        self._active[leak_id] = ActiveLeak(
            leak_id=leak_id,
            location=location,
            flow_lpm=self.flow_for(intensity),
            started_at=now,
            work_order=work_order,
            tap_id=tap_id,
            cause=cause,
        )

    def repair(self, leak_id: str) -> bool:
        """Stop a leak, banking the water it lost; False if no such active leak."""
        leak = self._active.pop(leak_id, None)
        if leak is None:
            return False
        self._lost_by_repaired_l += self._lost(leak, self._clock())
        self._settled_l.pop(leak_id, None)
        self._settled_at.pop(leak_id, None)
        return True

    def repair_all(self) -> int:
        """Repair every active leak and return how many there were."""
        count = len(self._active)
        for leak_id in list(self._active):
            self.repair(leak_id)
        return count

    def reset_totals(self) -> None:
        """Start counting water lost, its cost and the leak history again from now. Active leaks keep running."""
        now = self._clock()
        self._lost_by_repaired_l = 0.0
        self._leak_counts = {}
        self._counted_from = now
        for leak_id in self._active:
            self._settled_l[leak_id] = 0.0
            self._settled_at[leak_id] = now

    def set_dry_pipes(self, pipe_ids: Iterable[str]) -> None:
        """Pipes with no water supply now. Leaks on them stop losing water until the supply comes back."""
        dry = set(pipe_ids)
        if dry == self._dry_pipes:
            return  # nothing changes, so there is nothing to bank (this runs on every request)
        self._settle()
        self._dry_pipes = dry

    def keep_pipes(self, pipe_ids: Iterable[str]) -> None:
        """Forget leaks on pipes that were removed from the building (their losses still count)."""
        keep = set(pipe_ids)
        self._leak_counts = {pipe_id: n for pipe_id, n in self._leak_counts.items() if pipe_id in keep}
        for leak_id, leak in list(self._active.items()):
            if leak.location.pipe_id not in keep:
                self.repair(leak_id)

    def relocate(self, move: Callable[[ActiveLeak], ActiveLeak | None]) -> None:
        """Put each running leak where ``move`` says after a building edit. None repairs it (its losses still count)."""
        self._settle()
        for leak_id, leak in list(self._active.items()):
            moved = move(leak)
            if moved is None:
                self.repair(leak_id)
            else:
                self._active[leak_id] = moved

    def sounding(self) -> list[ActiveLeak]:
        """Active leaks whose pipes have water, as stored: cheaper than ``view`` (no totals or water lost)."""
        return [leak for leak in self._active.values() if self._flowing(leak)]

    def view(self) -> LeakLedgerView:
        """Active leaks with water lost so far, totals, cost and leak counts per pipe."""
        now = self._clock()
        active = [
            leak.model_copy(
                update={
                    "water_lost_l": round(self._lost(leak, now), 1),
                    "minutes_running": round(self._minutes(leak.started_at, now), 1),
                    "flowing": self._flowing(leak),
                }
            )
            for leak in self._active.values()
        ]
        lost = self._lost_by_repaired_l + sum(leak.water_lost_l for leak in active)
        return LeakLedgerView(
            active=active,
            leak_flow_lpm=round(sum(leak.flow_lpm for leak in active if leak.flowing), 1),
            water_lost_l=round(lost, 1),
            cost_sgd=round(lost / 1000 * self.PRICE_SGD_PER_M3, 2),
            demo_minutes_per_second=self.DEMO_MINUTES_PER_SECOND,
            price_sgd_per_m3=self.PRICE_SGD_PER_M3,
            leak_counts=dict(self._leak_counts),
        )

    def _flowing(self, leak: ActiveLeak) -> bool:
        """True unless the leak's pipe is dry (its pumps have all failed)."""
        return leak.location.pipe_id not in self._dry_pipes

    def _settle(self) -> None:
        """Bank each leak's loss so far, before what decides its flow (dry pipes, its pipe) changes."""
        now = self._clock()
        for leak_id, leak in self._active.items():
            self._settled_l[leak_id] = self._lost(leak, now)
            self._settled_at[leak_id] = now

    def _lost(self, leak: ActiveLeak, now: datetime) -> float:
        """Litres a leak has lost by ``now``, counting only time with water and since the last reset."""
        settled = self._settled_l.get(leak.leak_id, 0.0)
        if not self._flowing(leak):
            return settled
        since = self._settled_at.get(leak.leak_id, leak.started_at)
        if self._counted_from is not None:
            since = max(since, self._counted_from)
        return settled + leak.flow_lpm * self._minutes(since, now)

    def _minutes(self, since: datetime, now: datetime) -> float:
        """Building minutes between two wall-clock times (the demo clock runs fast)."""
        return max((now - since).total_seconds(), 0.0) * self.DEMO_MINUTES_PER_SECOND
