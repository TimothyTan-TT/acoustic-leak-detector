import random
from types import MappingProxyType
from typing import ClassVar

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind
from leak_detector.simulation.scenario_plan import ScenarioPlan
from leak_detector.simulation.simulation_request import SimulationRequest


class ScenarioPlanner:
    """Turns a (possibly partial) simulation request into a concrete scenario.

    Random events are weighted so roughly half are leaks (some at taps), a third are
    background noises that should be dismissed as false alarms (a few of them loud weather
    or an earthquake), and the rest are sensor faults.
    """

    EVENT_WEIGHTS: ClassVar[MappingProxyType[EventType, float]] = MappingProxyType(
        {
            EventType.LEAK: 0.46,
            EventType.FAN: 0.10,
            EventType.TAPPING: 0.10,
            EventType.RUNNING_WATER: 0.10,
            EventType.SENSOR_FAULT: 0.12,
            EventType.THUNDERSTORM: 0.04,
            EventType.LIGHTNING: 0.04,
            EventType.EARTHQUAKE: 0.04,
        }
    )
    LEAK_INTENSITY_RANGE = (0.1, 1.0)
    NOISE_INTENSITY_RANGE = (0.2, 0.9)
    EXTREME_INTENSITY_RANGE = (0.5, 1.0)
    TAP_LEAK_SHARE = 0.3
    """Share of random leaks placed at a tap (fittings and valves fail more often than straight pipe)."""
    QUAKE_CRACK_INTENSITY = 0.6
    """Earthquakes at least this strong crack a pipe; above 0.85 they crack two."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()

    def plan(self, request: SimulationRequest, network: PipeNetwork) -> ScenarioPlan:
        event_type = request.event_type or self._random_event_type()
        tap_id = self._tap_for(request, event_type, network)
        location = self._tap_location(tap_id, network) if tap_id else self._location(request, network)
        intensity = self._intensity(event_type, request.intensity)
        faulty_sensor_id = request.faulty_sensor_id
        fault_kind = request.fault_kind
        if faulty_sensor_id is not None:
            network.sensor(faulty_sensor_id)
        if event_type is EventType.SENSOR_FAULT or faulty_sensor_id is not None or fault_kind is not None:
            fault_kind = fault_kind or self._rng.choice(list(FaultKind))
            faulty_sensor_id = faulty_sensor_id or self._sensor_near(location, network)
        return ScenarioPlan(
            event_type=event_type,
            location=location,
            intensity=intensity,
            faulty_sensor_id=faulty_sensor_id,
            fault_kind=fault_kind,
            material=request.material or network.pipe(location.pipe_id).material,
            background=tuple(dict.fromkeys(request.background)),
            tap_id=tap_id,
        )

    def quake_cracks(self, plan: ScenarioPlan, network: PipeNetwork) -> list[tuple[PipeLocation, float]]:
        """Pipes a strong earthquake cracks, with each new leak's intensity. Longer pipes crack more often."""
        if plan.event_type is not EventType.EARTHQUAKE or plan.intensity < self.QUAKE_CRACK_INTENSITY:
            return []
        count = 2 if plan.intensity >= 0.85 else 1
        pipes = network.pipes
        cracks = []
        for pipe in self._rng.choices(pipes, weights=[p.length_m for p in pipes], k=count):
            offset = round(self._rng.uniform(0.1, 0.9) * pipe.length_m, 2)
            cracks.append((PipeLocation(pipe_id=pipe.pipe_id, offset_m=offset), round(self._rng.uniform(0.2, 0.6), 2)))
        return cracks

    def _tap_for(self, request: SimulationRequest, event_type: EventType, network: PipeNetwork) -> str | None:
        if request.tap_id is not None:
            network.tap(request.tap_id)  # raises KeyError for an unknown tap
            return request.tap_id
        placed = request.pipe_id is not None or request.position_fraction is not None
        if event_type is EventType.LEAK and not placed and network.taps and self._rng.random() < self.TAP_LEAK_SHARE:
            return self._rng.choice(network.taps).tap_id
        return None

    @staticmethod
    def _tap_location(tap_id: str, network: PipeNetwork) -> PipeLocation:
        tap = network.tap(tap_id)
        pipe = network.pipe(tap.pipe_id)
        return PipeLocation(pipe_id=pipe.pipe_id, offset_m=round(tap.position_fraction * pipe.length_m, 2))

    def _random_event_type(self) -> EventType:
        types = list(self.EVENT_WEIGHTS)
        return self._rng.choices(types, weights=[self.EVENT_WEIGHTS[t] for t in types])[0]

    def _location(self, request: SimulationRequest, network: PipeNetwork) -> PipeLocation:
        if request.pipe_id is not None:
            pipe = network.pipe(request.pipe_id)
        else:
            pipes = network.pipes
            pipe = self._rng.choices(pipes, weights=[p.length_m for p in pipes])[0]
        fraction = request.position_fraction
        if fraction is None:
            fraction = self._rng.uniform(0.05, 0.95)
        return PipeLocation(pipe_id=pipe.pipe_id, offset_m=round(fraction * pipe.length_m, 2))

    def _intensity(self, event_type: EventType, requested: float | None) -> float:
        if event_type is EventType.SENSOR_FAULT:
            return 0.0
        if requested is not None:
            return requested
        if event_type is EventType.LEAK:
            low, high = self.LEAK_INTENSITY_RANGE
        elif event_type.is_extreme:
            low, high = self.EXTREME_INTENSITY_RANGE
        else:
            low, high = self.NOISE_INTENSITY_RANGE
        return round(self._rng.uniform(low, high), 2)

    def _sensor_near(self, location: PipeLocation, network: PipeNetwork) -> str:
        run = network.run_for(location)
        if run is None:
            pipe = network.pipe(location.pipe_id)
            return self._rng.choice([pipe.start_sensor_id, pipe.end_sensor_id])
        return self._rng.choice([run.start_sensor_id, run.end_sensor_id])
