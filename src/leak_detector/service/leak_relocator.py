from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.service.active_leak import ActiveLeak


class LeakRelocator:
    """Moves running leaks onto an edited building so each one stays on its pipe, or at its tap.

    A leak at a tap follows the tap wherever it was moved. Any other leak keeps its share of the
    way along its pipe, so a pipe that got shorter (or had its ends swapped) never ends up with a
    leak past its end. A leak whose pipe was deleted is dropped; one whose tap was deleted stays
    where it was, as a leak along the pipe.
    """

    def __init__(self, old: PipeNetwork, new: PipeNetwork) -> None:
        self._old_pipes = {pipe.pipe_id: pipe for pipe in old.pipes}
        self._new_pipes = {pipe.pipe_id: pipe for pipe in new.pipes}
        self._new_taps = {tap.tap_id: tap for tap in new.taps}

    def relocate(self, leak: ActiveLeak) -> ActiveLeak | None:
        """The leak as it sits on the new building, or None when its pipe is gone."""
        tap = self._new_taps.get(leak.tap_id) if leak.tap_id is not None else None
        if tap is not None:
            pipe = self._new_pipes[tap.pipe_id]
            return self._moved(leak, pipe, tap.position_fraction, tap.tap_id)
        on_pipe = self._new_pipes.get(leak.location.pipe_id)
        if on_pipe is None:
            return None
        return self._moved(leak, on_pipe, self._fraction_on_new(leak.location, on_pipe), None)

    def _fraction_on_new(self, location: PipeLocation, pipe: Pipe) -> float:
        """How far along the new pipe the leak sits: same fraction as before, mirrored if the ends swapped."""
        old = self._old_pipes.get(location.pipe_id)
        if old is None:
            return min(max(location.offset_m / pipe.length_m, 0.0), 1.0)
        fraction = min(max(location.offset_m / old.length_m, 0.0), 1.0)
        swapped = (old.start_sensor_id, old.end_sensor_id) == (pipe.end_sensor_id, pipe.start_sensor_id)
        return 1.0 - fraction if swapped else fraction

    @staticmethod
    def _moved(leak: ActiveLeak, pipe: Pipe, fraction: float, tap_id: str | None) -> ActiveLeak:
        """The leak moved to a fraction along a pipe, attached to ``tap_id`` (or none)."""
        location = PipeLocation(pipe_id=pipe.pipe_id, offset_m=round(fraction * pipe.length_m, 2))
        return leak.model_copy(update={"location": location, "tap_id": tap_id})
