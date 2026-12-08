import heapq
from collections.abc import Iterable

from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor import Sensor
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.domain.sensor_status import SensorStatus


class PipeNetwork:
    """Graph of sensors (nodes) joined by pipe segments (edges), with live sensor status."""

    def __init__(self, sensors: Iterable[Sensor], pipes: Iterable[Pipe]) -> None:
        self._sensors: dict[str, Sensor] = {}
        for sensor in sensors:
            if sensor.sensor_id in self._sensors:
                raise ValueError(f"Duplicate sensor id {sensor.sensor_id}")
            self._sensors[sensor.sensor_id] = sensor
        self._pipes: dict[str, Pipe] = {}
        self._adjacency: dict[str, list[Pipe]] = {sensor_id: [] for sensor_id in self._sensors}
        for pipe in pipes:
            if pipe.pipe_id in self._pipes:
                raise ValueError(f"Duplicate pipe id {pipe.pipe_id}")
            for end in (pipe.start_sensor_id, pipe.end_sensor_id):
                if end not in self._sensors:
                    raise ValueError(f"Pipe {pipe.pipe_id} references unknown sensor {end}")
            self._pipes[pipe.pipe_id] = pipe
            self._adjacency[pipe.start_sensor_id].append(pipe)
            self._adjacency[pipe.end_sensor_id].append(pipe)
        self._status: dict[str, SensorStatus] = dict.fromkeys(self._sensors, SensorStatus.OK)

    @classmethod
    def from_layout(cls, layout: BuildingLayout) -> "PipeNetwork":
        return cls(
            (Sensor(s.sensor_id, s.label, s.x, s.y) for s in layout.sensors),
            (
                Pipe(p.pipe_id, p.label, p.start_sensor_id, p.end_sensor_id, p.length_m, p.material)
                for p in layout.pipes
            ),
        )

    def to_layout(self, name: str) -> BuildingLayout:
        return BuildingLayout(
            name=name,
            sensors=[SensorSpec(sensor_id=s.sensor_id, label=s.label, x=s.x, y=s.y) for s in self.sensors],
            pipes=[
                PipeSpec(
                    pipe_id=p.pipe_id,
                    label=p.label,
                    start_sensor_id=p.start_sensor_id,
                    end_sensor_id=p.end_sensor_id,
                    length_m=p.length_m,
                    material=p.material,
                )
                for p in self.pipes
            ],
        )

    def copy_statuses_from(self, other: "PipeNetwork") -> None:
        """Keep the status of sensors that exist in both networks (used when the layout is edited)."""
        for sensor_id in self._sensors:
            if sensor_id in other._status:
                self._status[sensor_id] = other._status[sensor_id]

    @property
    def sensors(self) -> list[Sensor]:
        return list(self._sensors.values())

    @property
    def pipes(self) -> list[Pipe]:
        return list(self._pipes.values())

    def sensor(self, sensor_id: str) -> Sensor:
        try:
            return self._sensors[sensor_id]
        except KeyError as error:
            raise KeyError(f"Unknown sensor {sensor_id}") from error

    def pipe(self, pipe_id: str) -> Pipe:
        try:
            return self._pipes[pipe_id]
        except KeyError as error:
            raise KeyError(f"Unknown pipe {pipe_id}") from error

    def status(self, sensor_id: str) -> SensorStatus:
        self.sensor(sensor_id)
        return self._status[sensor_id]

    def set_status(self, sensor_id: str, status: SensorStatus) -> None:
        self.sensor(sensor_id)
        self._status[sensor_id] = status

    def is_listening(self, sensor_id: str) -> bool:
        """An offline sensor sends nothing; faulty sensors still send (bad) data."""
        return self.status(sensor_id) is not SensorStatus.OFFLINE

    def run_for(self, location: PipeLocation) -> PipeRun | None:
        """Find the run of pipe bracketing ``location`` between two listening sensors.

        Returns ``None`` when no two listening sensors bracket the location.
        """
        pipe = self.pipe(location.pipe_id)
        before = self._path_to_listening(pipe.start_sensor_id, excluded_pipe=pipe)
        after = self._path_to_listening(pipe.end_sensor_id, excluded_pipe=pipe)
        if before is None or after is None:
            return None
        start_sensor, outward_before = before
        end_sensor, outward_after = after

        pipes: list[Pipe] = []
        entries: list[str] = []
        # ``outward_before`` walks from the pipe's start outwards; reverse it to walk inwards.
        for walked_pipe, walked_from in reversed(outward_before):
            pipes.append(walked_pipe)
            entries.append(walked_pipe.other_end(walked_from))
        pipes.append(pipe)
        entries.append(pipe.start_sensor_id)
        for walked_pipe, walked_from in outward_after:
            pipes.append(walked_pipe)
            entries.append(walked_from)
        return PipeRun(
            start_sensor_id=start_sensor,
            end_sensor_id=end_sensor,
            pipes=tuple(pipes),
            entry_sensor_ids=tuple(entries),
        )

    def _path_to_listening(self, origin: str, excluded_pipe: Pipe) -> tuple[str, list[tuple[Pipe, str]]] | None:
        """Shortest path from ``origin`` to the nearest listening sensor.

        The path is a list of ``(pipe, sensor walked from)`` steps leading outwards.
        """
        if self.is_listening(origin):
            return origin, []
        best: dict[str, float] = {origin: 0.0}
        previous: dict[str, tuple[Pipe, str]] = {}
        queue: list[tuple[float, str]] = [(0.0, origin)]
        while queue:
            distance, current = heapq.heappop(queue)
            if distance > best.get(current, float("inf")):
                continue
            if current != origin and self.is_listening(current):
                steps: list[tuple[Pipe, str]] = []
                node = current
                while node != origin:
                    step = previous[node]
                    steps.append(step)
                    node = step[1]
                steps.reverse()
                return current, steps
            for pipe in self._adjacency[current]:
                if pipe.pipe_id == excluded_pipe.pipe_id:
                    continue
                neighbour = pipe.other_end(current)
                candidate = distance + pipe.length_m
                if candidate < best.get(neighbour, float("inf")):
                    best[neighbour] = candidate
                    previous[neighbour] = (pipe, current)
                    heapq.heappush(queue, (candidate, neighbour))
        return None
