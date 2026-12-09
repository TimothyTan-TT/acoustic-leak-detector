from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.service.leak_ledger_view import LeakLedgerView


class LeakLedger:
    """Tracks simulated leaks that are still running and the water they waste.

    The demo clock runs fast (one real second is one building minute) so losses
    add up visibly. Flow and water price are demo assumptions.
    """

    DEMO_MINUTES_PER_SECOND = 1.0
    PRICE_SGD_PER_M3 = 1.50
    MAX_ACTIVE = 8

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._active: dict[str, ActiveLeak] = {}
        self._lost_by_repaired_l = 0.0
        self._leak_counts: dict[str, int] = {}
        self._counted_from: datetime | None = None

    @staticmethod
    def flow_for(intensity: float) -> float:
        """Leak flow in L/min for a simulated intensity (0.5 to 15 L/min, a demo guess)."""
        return round(0.5 + 14.5 * intensity, 1)

    def add(  # noqa: PLR0917 - every field of a new leak
        self,
        leak_id: str,
        location: PipeLocation,
        intensity: float,
        work_order: str | None,
        tap_id: str | None = None,
        cause: str | None = None,
    ) -> None:
        if len(self._active) >= self.MAX_ACTIVE:
            self.repair(next(iter(self._active)))
        self._leak_counts[location.pipe_id] = self._leak_counts.get(location.pipe_id, 0) + 1
        self._active[leak_id] = ActiveLeak(
            leak_id=leak_id,
            location=location,
            flow_lpm=self.flow_for(intensity),
            started_at=self._clock(),
            work_order=work_order,
            tap_id=tap_id,
            cause=cause,
        )

    def repair(self, leak_id: str) -> bool:
        leak = self._active.pop(leak_id, None)
        if leak is None:
            return False
        self._lost_by_repaired_l += self._lost(leak, self._clock())
        return True

    def repair_all(self) -> int:
        count = len(self._active)
        for leak_id in list(self._active):
            self.repair(leak_id)
        return count

    def reset_totals(self) -> None:
        """Start counting water lost, its cost and the leak history again from now. Active leaks keep running."""
        self._lost_by_repaired_l = 0.0
        self._leak_counts = {}
        self._counted_from = self._clock()

    def keep_pipes(self, pipe_ids: Iterable[str]) -> None:
        """Forget leaks on pipes that were removed from the building (their losses still count)."""
        keep = set(pipe_ids)
        self._leak_counts = {pipe_id: n for pipe_id, n in self._leak_counts.items() if pipe_id in keep}
        for leak_id, leak in list(self._active.items()):
            if leak.location.pipe_id not in keep:
                self.repair(leak_id)

    def relocate(self, move: Callable[[ActiveLeak], ActiveLeak | None]) -> None:
        """Put each running leak where ``move`` says after a building edit. None repairs it (its losses still count)."""
        for leak_id, leak in list(self._active.items()):
            moved = move(leak)
            if moved is None:
                self.repair(leak_id)
            else:
                self._active[leak_id] = moved

    def view(self) -> LeakLedgerView:
        now = self._clock()
        active = [
            leak.model_copy(
                update={
                    "water_lost_l": round(self._lost(leak, now), 1),
                    "minutes_running": round(self._minutes(leak.started_at, now), 1),
                }
            )
            for leak in self._active.values()
        ]
        lost = self._lost_by_repaired_l + sum(leak.water_lost_l for leak in active)
        return LeakLedgerView(
            active=active,
            leak_flow_lpm=round(sum(leak.flow_lpm for leak in active), 1),
            water_lost_l=round(lost, 1),
            cost_sgd=round(lost / 1000 * self.PRICE_SGD_PER_M3, 2),
            demo_minutes_per_second=self.DEMO_MINUTES_PER_SECOND,
            price_sgd_per_m3=self.PRICE_SGD_PER_M3,
            leak_counts=dict(self._leak_counts),
        )

    def _lost(self, leak: ActiveLeak, now: datetime) -> float:
        since = leak.started_at if self._counted_from is None else max(leak.started_at, self._counted_from)
        return leak.flow_lpm * self._minutes(since, now)

    def _minutes(self, since: datetime, now: datetime) -> float:
        return max((now - since).total_seconds(), 0.0) * self.DEMO_MINUTES_PER_SECOND
