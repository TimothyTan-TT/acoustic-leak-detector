"""Builds a labelled dataset from simulated events."""

from typing import Any

import numpy as np

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.building_noise import BuildingNoise
from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.model.labelled_dataset import LabelledDataset
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


class TrainingDataGenerator:
    """Simulates random scenarios and turns them into training examples.

    Pipe runs are 5 to 60 m long with 2 or 3 sensors. Each event gets a
    random pipe attenuation (covering copper through uPVC), about half get
    random building noise (pump, traffic, aircon) at 0.3x to 2x its typical
    level, and about 15% include one faulty sensor, which is dropped exactly
    as the analyser drops it at run time.
    """

    FAULT_PROBABILITY = 0.15
    BUILDING_NOISE_PROBABILITY = 0.5
    ATTENUATION_RANGE_PER_M: tuple[float, float] = (0.02, 0.12)

    def __init__(
        self,
        feature_builder: EventFeatureBuilder,
        fault_detector: SensorFaultDetector,
        seed: int = 0,
    ) -> None:
        self._feature_builder = feature_builder
        self._fault_detector = fault_detector
        self._rng = np.random.default_rng(seed)

    def generate(self, n_events: int) -> LabelledDataset:
        """Return ``n_events`` examples, balanced across the four classes."""
        kinds = list(LeakKind)
        rows: list[np.ndarray] = []
        labels: list[str] = []
        intensities: list[float] = []
        for i in range(n_events):
            kind = kinds[i % len(kinds)]
            sensors = self._random_sensors()
            scenario = self._random_scenario(kind, sensors)
            synthesizer = WaveformSynthesizer(
                seed=int(self._rng.integers(2**32)),
                attenuation_per_m=float(self._rng.uniform(*self.ATTENUATION_RANGE_PER_M)),
            )
            event = synthesizer.synthesize(scenario, sensors, f"train-{i}", "train")
            faulty = {f.sensor_id for f in self._fault_detector.detect_all(event.readings)}
            healthy = [r for r in event.readings if r.sensor_id not in faulty]
            if not healthy:
                continue
            rows.append(self._feature_builder.build(healthy))
            labels.append(kind.value)
            intensities.append(scenario.intensity if kind.is_leak else 0.0)
        return LabelledDataset(
            features=np.vstack(rows),
            labels=np.array(labels),
            intensities=np.array(intensities, dtype=np.float64),
        )

    def _random_sensors(self) -> list[SensorPlacement]:
        """Two sensors at the ends of a random 5-60 m pipe, sometimes with a third in between."""
        length = float(self._rng.uniform(5.0, 60.0))
        positions = [0.0, length]
        if self._rng.random() < 0.3:
            positions.insert(1, float(self._rng.uniform(0.2, 0.8)) * length)
        return [SensorPlacement(sensor_id=f"s{j}", position_m=p) for j, p in enumerate(positions)]

    def _random_scenario(self, kind: LeakKind, sensors: list[SensorPlacement]) -> ScenarioSpec:
        """A random scenario of this kind: position, intensity, noise source, building noise, sometimes a fault."""
        position = float(self._rng.uniform(0.0, sensors[-1].position_m))
        faulty_id: str | None = None
        fault: FaultKind | None = None
        if self._rng.random() < self.FAULT_PROBABILITY:
            faulty_id = sensors[int(self._rng.integers(len(sensors)))].sensor_id
            fault = list(FaultKind)[int(self._rng.integers(len(FaultKind)))]
        building = self._random_building_noise()
        match kind:
            case LeakKind.SMALL_LEAK:
                intensity = float(self._rng.uniform(0.02, 0.5))
            case LeakKind.LARGE_LEAK:
                intensity = float(self._rng.uniform(0.51, 1.0))
            case LeakKind.BACKGROUND_NOISE:
                intensity = float(self._rng.uniform(0.05, 1.0))
            case LeakKind.NO_LEAK:
                return ScenarioSpec(kind=kind, faulty_sensor_id=faulty_id, fault_kind=fault, **building)
        noise = (
            list(NoiseSource)[int(self._rng.integers(len(NoiseSource)))] if kind is LeakKind.BACKGROUND_NOISE else None
        )
        return ScenarioSpec(
            kind=kind,
            intensity=intensity,
            source_position_m=position,
            noise_source=noise,
            faulty_sensor_id=faulty_id,
            fault_kind=fault,
            **building,
        )

    def _random_building_noise(self) -> dict[str, Any]:
        """Random pump/traffic/aircon background (as ScenarioSpec fields) for some of the examples, else nothing."""
        if self._rng.random() >= self.BUILDING_NOISE_PROBABILITY:
            return {}
        chosen = tuple(source for source in BuildingNoise if self._rng.random() < 0.5)
        if not chosen:
            chosen = (list(BuildingNoise)[int(self._rng.integers(len(BuildingNoise)))],)
        return {"building_noise": chosen, "building_noise_level": float(self._rng.uniform(0.3, 2.0))}
