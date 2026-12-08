import pytest

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


@pytest.mark.parametrize("fault", list(FaultKind))
def test_detects_each_simulated_fault(sensors: list[SensorPlacement], fault: FaultKind) -> None:
    spec = ScenarioSpec.leak(0.6, 10.0, faulty_sensor_id="B", fault_kind=fault)
    event = WaveformSynthesizer(seed=3).synthesize(spec, sensors, "e", "p")
    faults = SensorFaultDetector().detect_all(event.readings)
    assert [(f.sensor_id, f.fault_kind) for f in faults] == [("B", fault)]


@pytest.mark.parametrize("seed", range(10))
def test_healthy_sensors_pass(sensors: list[SensorPlacement], seed: int) -> None:
    for spec in (ScenarioSpec(kind=LeakKind.NO_LEAK), ScenarioSpec.leak(1.0, 0.0)):
        event = WaveformSynthesizer(seed=seed).synthesize(spec, sensors, "e", "p")
        assert SensorFaultDetector().detect_all(event.readings) == []
