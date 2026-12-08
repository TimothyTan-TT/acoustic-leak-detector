import numpy as np
import pytest

from leak_analysis.domain.building_noise import BuildingNoise
from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


def test_one_reading_per_sensor(sensors: list[SensorPlacement]) -> None:
    event = WaveformSynthesizer(seed=1).synthesize(ScenarioSpec.leak(0.4, 10.0), sensors, "e1", "p1")
    assert [r.sensor_id for r in event.readings] == ["A", "B"]
    assert all(len(r.samples) == 8000 for r in event.readings)
    assert all(max(abs(v) for v in r.samples) <= 1.0 for r in event.readings)


def test_closer_sensor_is_louder(sensors: list[SensorPlacement]) -> None:
    event = WaveformSynthesizer(seed=2).synthesize(ScenarioSpec.leak(0.9, 3.0), sensors, "e", "p")
    near, far = (float(np.std(r.samples)) for r in event.readings)
    assert near > far


def test_same_seed_is_reproducible(sensors: list[SensorPlacement]) -> None:
    spec = ScenarioSpec(kind=LeakKind.NO_LEAK)
    a = WaveformSynthesizer(seed=5).synthesize(spec, sensors, "e", "p")
    b = WaveformSynthesizer(seed=5).synthesize(spec, sensors, "e", "p")
    assert a.readings[0].samples == b.readings[0].samples


def test_unknown_faulty_sensor_rejected(sensors: list[SensorPlacement]) -> None:
    spec = ScenarioSpec(kind=LeakKind.NO_LEAK, faulty_sensor_id="Z", fault_kind="flat_line")
    with pytest.raises(ValueError, match="unknown faulty sensor"):
        WaveformSynthesizer().synthesize(spec, sensors, "e", "p")


def test_rejects_negative_attenuation() -> None:
    with pytest.raises(ValueError, match="attenuation"):
        WaveformSynthesizer(attenuation_per_m=-0.1)


def test_building_noise_raises_level_on_every_sensor(sensors: list[SensorPlacement]) -> None:
    quiet = WaveformSynthesizer(seed=8).synthesize(ScenarioSpec(kind=LeakKind.NO_LEAK), sensors, "e", "p")
    noisy_spec = ScenarioSpec(kind=LeakKind.NO_LEAK, building_noise=(BuildingNoise.PUMP, BuildingNoise.TRAFFIC))
    noisy = WaveformSynthesizer(seed=8).synthesize(noisy_spec, sensors, "e", "p")
    for before, after in zip(quiet.readings, noisy.readings, strict=True):
        assert np.std(after.samples) > 3 * np.std(before.samples)


def test_dead_sensor_hears_no_building_noise(sensors: list[SensorPlacement]) -> None:
    spec = ScenarioSpec(
        kind=LeakKind.NO_LEAK,
        faulty_sensor_id="A",
        fault_kind=FaultKind.FLAT_LINE,
        building_noise=tuple(BuildingNoise),
    )
    event = WaveformSynthesizer(seed=9).synthesize(spec, sensors, "e", "p")
    assert np.ptp(event.readings[0].samples) == 0.0
