import pytest

from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.localisation.leak_localiser import LeakLocaliser
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


@pytest.mark.parametrize("position", [4.0, 12.0, 21.0, 27.0])
def test_estimates_position(sensors: list[SensorPlacement], position: float) -> None:
    event = WaveformSynthesizer(seed=11).synthesize(ScenarioSpec.leak(0.7, position), sensors, "e", "p")
    a, b = event.readings
    assert LeakLocaliser().estimate_position(a, b) == pytest.approx(position, abs=1.0)
    assert LeakLocaliser().estimate_position(b, a) == pytest.approx(position, abs=1.0)


def test_ranks_nearest_first() -> None:
    placements = [
        SensorPlacement(sensor_id="A", position_m=0.0),
        SensorPlacement(sensor_id="B", position_m=20.0),
        SensorPlacement(sensor_id="C", position_m=50.0),
    ]
    event = WaveformSynthesizer(seed=4).synthesize(ScenarioSpec.leak(0.8, 45.0), placements, "e", "p")
    ranked = LeakLocaliser().rank_by_proximity(event.readings)
    assert [r.sensor_id for r in ranked][:2] == ["C", "B"]
