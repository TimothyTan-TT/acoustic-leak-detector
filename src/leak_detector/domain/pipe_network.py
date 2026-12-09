import heapq
from collections.abc import Iterable

from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.default_tap_placer import DefaultTapPlacer
from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor import Sensor
from leak_detector.domain.sensor_kind import SensorKind
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.domain.tap import Tap
from leak_detector.domain.tap_spec import TapSpec
from leak_detector.domain.tap_state import TapState


class PipeNetwork:
    """Graph of sensors (nodes) joined by pipe segments (edges), with live sensor status."""

    def __init__(self, sensors: Iterable[Sensor], pipes: Iterable[Pipe], taps: Iterable[Tap] = ()) -> None:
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
        self._taps: dict[str, Tap] = {}
        for tap in taps:
            if tap.tap_id in self._taps:
                raise ValueError(f"Duplicate tap id {tap.tap_id}")
            if tap.pipe_id not in self._pipes:
                raise ValueError(f"Tap {tap.tap_id} is on unknown pipe {tap.pipe_id}")
            self._taps[tap.tap_id] = tap
        self._tap_state: dict[str, TapState] = dict.fromkeys(self._taps, TapState.AUTO)
        self._standby: set[str] = set()
        self._failed: set[str] = set()
        self._flat: set[str] = set()  # sensors whose battery is flat: no radio, no hearing

    @classmethod
    def from_layout(cls, layout: BuildingLayout) -> "PipeNetwork":
        """Build a network from a saved layout, placing default taps if it has none and one duty pump per set."""
        taps = layout.taps if layout.taps is not None else DefaultTapPlacer().place(layout.sensors, layout.pipes)
        network = cls(
            (Sensor(s.sensor_id, s.label, s.x, s.y, s.kind) for s in layout.sensors),
            (
                Pipe(p.pipe_id, p.label, p.start_sensor_id, p.end_sensor_id, p.length_m, p.material)
                for p in layout.pipes
            ),
            (Tap(t.tap_id, t.label, t.pipe_id, t.position_fraction) for t in taps),
        )
        network._standby = {s.sensor_id for s in layout.sensors if s.standby}
        network._one_duty_pump_per_set()
        return network

    def _one_duty_pump_per_set(self) -> None:
        """Each pump set runs one working pump: the first running one, else its first working pump.

        A failed pump never runs, so a set whose pumps have all failed runs none.
        """
        done: set[str] = set()
        for pump in self.pumps:
            if pump.sensor_id in done:
                continue
            members = [p.sensor_id for p in self.pumps if p.sensor_id in self.pump_set(pump.sensor_id)]
            done.update(members)
            working = [m for m in members if m not in self._failed]
            running = [m for m in working if m not in self._standby]
            self._standby.update(members)
            if running or working:
                self._standby.discard(running[0] if running else working[0])

    @property
    def pumps(self) -> list[Sensor]:
        """Every pump node."""
        return [s for s in self._sensors.values() if s.kind is SensorKind.PUMP]

    def is_standby(self, sensor_id: str) -> bool:
        """True if this pump is on standby rather than running."""
        return sensor_id in self._standby

    def set_duty_pump(self, sensor_id: str) -> None:
        """Run this pump and put the other pumps of its set on standby (swapping a duty/standby pair)."""
        self._require_pump(sensor_id)
        if sensor_id in self._failed:
            raise ValueError(f"Pump {sensor_id} has failed; repair it before running it")
        self._standby |= self.pump_set(sensor_id) - {sensor_id}
        self._standby.discard(sensor_id)

    def pump_set(self, sensor_id: str) -> set[str]:
        """The pumps working together with this one: those piped to it or to the same header.

        A building can have more than one set (say a low zone and a high zone); each set runs one pump.
        """

        def neighbours(node: str) -> set[str]:
            """Sensors one pipe away from ``node``."""
            return {
                p.end_sensor_id if p.start_sensor_id == node else p.start_sensor_id
                for p in self._pipes.values()
                if node in (p.start_sensor_id, p.end_sensor_id)
            }

        pumps = {p.sensor_id for p in self.pumps}
        near = neighbours(sensor_id)
        shared = set().union(*(neighbours(n) for n in near - pumps)) if near - pumps else set()
        return {sensor_id} | ((near | shared) & pumps)

    def is_failed(self, sensor_id: str) -> bool:
        """True if this pump has failed and not been repaired."""
        return sensor_id in self._failed

    @property
    def failed_pump_ids(self) -> set[str]:
        """Ids of every failed pump."""
        return set(self._failed)

    @property
    def duty_pump_id(self) -> str | None:
        """The pump that is running, if any."""
        return next((p.sensor_id for p in self.pumps if p.sensor_id not in self._standby), None)

    @property
    def running_pump_ids(self) -> list[str]:
        """Every pump that is running: one per working pump set."""
        return [p.sensor_id for p in self.pumps if p.sensor_id not in self._standby]

    def dry_sensor_ids(self) -> set[str]:
        """Sensors no running pump reaches through the pipes: that part of the building has no water.

        Empty when the building has no pumps at all (it is fed straight from the mains).
        """
        if not self.pumps:
            return set()
        reached = set(self.running_pump_ids)
        idle = {p.sensor_id for p in self.pumps} - reached
        todo = list(reached)
        while todo:
            node = todo.pop()
            if node in idle:
                continue  # water doesn't flow on through a pump that is stopped
            for pipe in self._pipes.values():
                if node in (pipe.start_sensor_id, pipe.end_sensor_id):
                    other = pipe.end_sensor_id if pipe.start_sensor_id == node else pipe.start_sensor_id
                    if other not in reached:
                        reached.add(other)
                        todo.append(other)
        return set(self._sensors) - reached

    def dry_pipe_ids(self) -> set[str]:
        """Pipes with no water in them: both ends are in a part of the building no running pump reaches."""
        dry = self.dry_sensor_ids()
        return {p.pipe_id for p in self._pipes.values() if p.start_sensor_id in dry and p.end_sensor_id in dry}

    def fail_pump(self, sensor_id: str) -> str | None:
        """Break a pump. If it was running, the first working standby pump takes over; returns that pump's id."""
        self._require_pump(sensor_id)
        if sensor_id in self._failed:
            raise ValueError(f"Pump {sensor_id} has already failed")
        was_running = sensor_id not in self._standby
        self._failed.add(sensor_id)
        self._standby.add(sensor_id)
        if not was_running:
            return None
        group = self.pump_set(sensor_id)
        takeover = next(
            (p.sensor_id for p in self.pumps if p.sensor_id in group and p.sensor_id not in self._failed), None
        )
        if takeover is not None:
            self._standby.discard(takeover)
        return takeover

    def repair_pump(self, sensor_id: str) -> None:
        """Fix a failed pump. It goes back on standby, or runs if no other pump is running."""
        self._require_pump(sensor_id)
        if sensor_id not in self._failed:
            raise ValueError(f"Pump {sensor_id} has not failed")
        self._failed.discard(sensor_id)
        if self.pump_set(sensor_id) <= self._standby:  # nothing in its set is running
            self._standby.discard(sensor_id)

    def _require_pump(self, sensor_id: str) -> None:
        """Raise ValueError unless the sensor is a pump (KeyError if it doesn't exist)."""
        if self.sensor(sensor_id).kind is not SensorKind.PUMP:
            raise ValueError(f"{sensor_id} is not a pump")

    def to_layout(self, name: str) -> BuildingLayout:
        """The network as a saveable layout, including which pumps are on standby."""
        return BuildingLayout(
            name=name,
            sensors=[
                SensorSpec(
                    sensor_id=s.sensor_id,
                    label=s.label,
                    x=s.x,
                    y=s.y,
                    kind=s.kind,
                    standby=s.sensor_id in self._standby,
                )
                for s in self.sensors
            ],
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
            taps=[
                TapSpec(tap_id=t.tap_id, label=t.label, pipe_id=t.pipe_id, position_fraction=t.position_fraction)
                for t in self.taps
            ],
        )

    def copy_statuses_from(self, other: "PipeNetwork") -> None:
        """Keep the status of sensors that exist in both networks (used when the layout is edited)."""
        for sensor_id in self._sensors:
            if sensor_id in other._status:
                self._status[sensor_id] = other._status[sensor_id]
        self._failed = {p.sensor_id for p in self.pumps if p.sensor_id in other._failed}
        self._one_duty_pump_per_set()  # a pump that is still broken can't be the one running
        for tap_id, state in other._tap_state.items():
            if tap_id in self._tap_state:
                self._tap_state[tap_id] = state

    @property
    def taps(self) -> list[Tap]:
        """Every tap."""
        return list(self._taps.values())

    def tap(self, tap_id: str) -> Tap:
        """The tap with this id; KeyError if unknown."""
        try:
            return self._taps[tap_id]
        except KeyError as error:
            raise KeyError(f"Unknown tap {tap_id}") from error

    def tap_state(self, tap_id: str) -> TapState:
        """Whether a tap is forced on, off, or left automatic."""
        return self._tap_state[tap_id]

    def set_tap_state(self, tap_id: str, state: TapState) -> None:
        """Force a tap on or off, or hand it back to automatic; KeyError if unknown."""
        if tap_id not in self._taps:
            raise KeyError(tap_id)
        self._tap_state[tap_id] = state

    @property
    def sensors(self) -> list[Sensor]:
        """Every sensor and pump node."""
        return list(self._sensors.values())

    @property
    def pipes(self) -> list[Pipe]:
        """Every pipe."""
        return list(self._pipes.values())

    def sensor(self, sensor_id: str) -> Sensor:
        """The sensor with this id; KeyError if unknown."""
        try:
            return self._sensors[sensor_id]
        except KeyError as error:
            raise KeyError(f"Unknown sensor {sensor_id}") from error

    def pipe(self, pipe_id: str) -> Pipe:
        """The pipe with this id; KeyError if unknown."""
        try:
            return self._pipes[pipe_id]
        except KeyError as error:
            raise KeyError(f"Unknown pipe {pipe_id}") from error

    def status(self, sensor_id: str) -> SensorStatus:
        """A sensor's status (ok, offline or fault); KeyError if unknown."""
        self.sensor(sensor_id)
        return self._status[sensor_id]

    def set_status(self, sensor_id: str, status: SensorStatus) -> None:
        """Set a sensor's status; KeyError if unknown."""
        self.sensor(sensor_id)
        self._status[sensor_id] = status

    def set_flat_batteries(self, sensor_ids: Iterable[str]) -> None:
        """Sensors whose battery is flat (0%). They hear nothing and send nothing until the battery is replaced."""
        self._flat = set(sensor_ids) & set(self._sensors)

    def has_flat_battery(self, sensor_id: str) -> bool:
        """True if the sensor's battery is flat, so it hears nothing."""
        return sensor_id in self._flat

    def is_listening(self, sensor_id: str) -> bool:
        """An offline sensor or one with a flat battery sends nothing; faulty sensors still send (bad) data."""
        return self.status(sensor_id) is not SensorStatus.OFFLINE and sensor_id not in self._flat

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
