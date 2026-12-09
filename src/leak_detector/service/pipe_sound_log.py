import math
import time
from collections import deque
from collections.abc import Callable, Iterable

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.service.leak_ledger import LeakLedger
from leak_detector.service.pipe_second import PipeSecond
from leak_detector.service.pipe_sound_state import PipeSoundState
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_plan import ScenarioPlan


class PipeSoundLog:
    """A rolling log of what every pipe sounded like, so the last seconds of any pipe can be played back.

    Keeping raw audio for every pipe would be heavy (ten seconds of 8 kHz stereo is 320 kB a pipe), so the log keeps
    what makes the sound instead: a snapshot of every pipe's state (its leaks and which of its sensors listen) each
    time that changes, and every event with the moment it happened. The sound of a second is synthesised from that
    on request with a fixed seed per pipe and second, so it is the same every time it is played.
    """

    WINDOW_S = 10
    """How many seconds a recording covers."""
    KEEP_S = 60
    """How far back the log reaches, so a recording can still be fetched a little after it was listed."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._snapshots: deque[tuple[float, dict[str, PipeSoundState]]] = deque()
        self._events: deque[tuple[float, ScenarioPlan]] = deque()

    def now(self) -> float:
        """The log's clock, in Unix seconds."""
        return self._clock()

    def observe(self, network: PipeNetwork, leaks: Iterable[ActiveLeak]) -> None:
        """Note every pipe's current state; nothing is stored unless something changed since the last snapshot."""
        snapshot = self._snapshot(network, leaks)
        if self._snapshots:
            previous = self._snapshots[-1][1]
            if previous == snapshot:
                return
            # Share every pipe state that did not change with the previous snapshot, so a burst of new leaks costs
            # one new state per change instead of a copy of every leak in the building each time.
            snapshot = {
                pipe_id: previous[pipe_id] if previous.get(pipe_id) == state else state
                for pipe_id, state in snapshot.items()
            }
        self._snapshots.append((self._clock(), snapshot))
        self._prune()

    def add_event(self, plan: ScenarioPlan) -> None:
        """Note an event happening now. Pump failures make no sound in the pipes and are left out."""
        if plan.event_type is EventType.PUMP_FAILURE:
            return
        self._events.append((self._clock(), plan))
        self._prune()

    def seconds(self, pipe_id: str, until_s: int) -> list[PipeSecond]:
        """The ``WINDOW_S`` whole seconds before ``until_s`` on one pipe, oldest first.

        Building-wide events (thunder, lightning, earthquakes) are heard on every pipe, so they appear on each one,
        moved to its middle.
        """
        result = []
        for start in range(until_s - self.WINDOW_S, until_s):
            state = self._state_at(pipe_id, start)
            events = tuple(
                self._on_pipe(plan, state)
                for at, plan in self._events
                if start <= at < start + 1 and state is not None and self._heard_on(plan, pipe_id)
            )
            result.append(PipeSecond(start_s=start, state=state, events=events))
        return result

    def earliest_until(self) -> int:
        """The oldest ``until_s`` whose whole window is still in the log."""
        return math.floor(self._clock()) - self.KEEP_S + self.WINDOW_S

    def _state_at(self, pipe_id: str, second: int) -> PipeSoundState | None:
        """The pipe's state at the start of a second: the latest snapshot taken by then."""
        state = None
        for at, snapshot in self._snapshots:
            if at > second:
                break
            state = snapshot.get(pipe_id)
        return state

    @staticmethod
    def _heard_on(plan: ScenarioPlan, pipe_id: str) -> bool:
        """Whether an event makes sound on a pipe: its own pipe, or every pipe for building-wide events."""
        return plan.location.pipe_id == pipe_id or plan.event_type.is_extreme

    @staticmethod
    def _on_pipe(plan: ScenarioPlan, state: PipeSoundState | None) -> ScenarioPlan:
        """An event as this pipe's two end sensors hear it.

        A building-wide event from another pipe is placed at this pipe's middle, and a sensor fault on a sensor
        that isn't one of this pipe's ends is dropped (the event may have been heard along a longer run).
        """
        if state is None:
            return plan
        pipe = state.pipe
        update: dict[str, object] = {}
        if plan.location.pipe_id != pipe.pipe_id:
            update["location"] = PipeLocation(pipe_id=pipe.pipe_id, offset_m=pipe.length_m / 2)
            update["tap_id"] = None
        if plan.faulty_sensor_id not in (None, pipe.start_sensor_id, pipe.end_sensor_id):
            update["faulty_sensor_id"] = None
            update["fault_kind"] = None
        return plan.model_copy(update=update) if update else plan

    @staticmethod
    def _snapshot(network: PipeNetwork, leaks: Iterable[ActiveLeak]) -> dict[str, PipeSoundState]:
        """Every pipe's state now. A leak on a pipe without water makes no sound, so it is left out."""
        by_pipe: dict[str, list[ScenarioPlan]] = {}
        for leak in leaks:
            if not leak.flowing:
                continue
            plan = ScenarioPlan(
                event_type=EventType.LEAK,
                location=leak.location,
                intensity=LeakLedger.intensity_for(leak.flow_lpm),
                material=network.pipe(leak.location.pipe_id).material,
                tap_id=leak.tap_id,
            )
            by_pipe.setdefault(leak.location.pipe_id, []).append(plan)
        return {
            pipe.pipe_id: PipeSoundState(
                pipe=pipe,
                start_listening=network.is_listening(pipe.start_sensor_id),
                end_listening=network.is_listening(pipe.end_sensor_id),
                leaks=tuple(by_pipe.get(pipe.pipe_id, ())),
            )
            for pipe in network.pipes
        }

    def _prune(self) -> None:
        """Forget what is older than ``KEEP_S``, keeping the snapshot that was in force at the cut-off."""
        cutoff = self._clock() - self.KEEP_S - 1
        while len(self._snapshots) > 1 and self._snapshots[1][0] <= cutoff:
            self._snapshots.popleft()
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()
