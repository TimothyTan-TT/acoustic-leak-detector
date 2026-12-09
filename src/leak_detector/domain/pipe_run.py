from dataclasses import dataclass

from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_location import PipeLocation


@dataclass(frozen=True, slots=True)
class PipeRun:
    """An ordered chain of pipe segments between two listening sensors.

    Normally a run is a single segment. When a segment's end sensor is offline,
    the run extends past it to the next online sensor, so the leak is still
    bracketed by two sensors. Positions along the run are metres from
    ``start_sensor_id``.
    """

    start_sensor_id: str
    end_sensor_id: str
    pipes: tuple[Pipe, ...]
    # Sensor at the start of each pipe in walking order (same length as ``pipes``).
    entry_sensor_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        """Reject an empty run or one without an entry sensor per pipe."""
        if not self.pipes:
            raise ValueError("A pipe run needs at least one pipe")
        if len(self.pipes) != len(self.entry_sensor_ids):
            raise ValueError("Each pipe in a run needs an entry sensor")

    @property
    def length_m(self) -> float:
        """Total length of the run in metres."""
        return sum(pipe.length_m for pipe in self.pipes)

    def position_of(self, location: PipeLocation) -> float:
        """Distance along the run (from the start sensor) of a point on one of its pipes."""
        walked = 0.0
        for pipe, entry in zip(self.pipes, self.entry_sensor_ids, strict=True):
            if pipe.pipe_id == location.pipe_id:
                return walked + pipe.offset_from(entry, location.offset_m)
            walked += pipe.length_m
        raise ValueError(f"Pipe {location.pipe_id} is not part of this run")

    def location_at(self, position_m: float) -> PipeLocation:
        """Map a distance along the run back to a point on one of its pipes."""
        remaining = min(max(position_m, 0.0), self.length_m)
        for pipe, entry in zip(self.pipes, self.entry_sensor_ids, strict=True):
            if remaining <= pipe.length_m:
                offset_from_entry = remaining
                if entry == pipe.start_sensor_id:
                    return PipeLocation(pipe_id=pipe.pipe_id, offset_m=offset_from_entry)
                return PipeLocation(pipe_id=pipe.pipe_id, offset_m=pipe.length_m - offset_from_entry)
            remaining -= pipe.length_m
        last = self.pipes[-1]
        end_offset = last.length_m if self.entry_sensor_ids[-1] == last.start_sensor_id else 0.0
        return PipeLocation(pipe_id=last.pipe_id, offset_m=end_offset)
