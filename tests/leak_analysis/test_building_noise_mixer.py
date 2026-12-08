import numpy as np
import pytest

from leak_analysis.domain.building_noise import BuildingNoise
from leak_analysis.simulation.building_noise_mixer import BuildingNoiseMixer


@pytest.mark.parametrize("source", list(BuildingNoise))
def test_each_source_has_its_nominal_level(source: BuildingNoise) -> None:
    noise = BuildingNoiseMixer(8000, np.random.default_rng(0)).noise((source,), 8000)
    assert float(np.std(noise)) == pytest.approx(BuildingNoiseMixer.LEVELS[source], rel=0.01)


def test_mostly_below_leak_band() -> None:
    noise = BuildingNoiseMixer(8000, np.random.default_rng(1)).noise(tuple(BuildingNoise), 8000)
    power = np.abs(np.fft.rfft(noise)) ** 2
    freqs = np.fft.rfftfreq(noise.size, d=1 / 8000)
    assert power[freqs < 500].sum() / power.sum() > 0.9


def test_no_sources_is_silence() -> None:
    assert not BuildingNoiseMixer(8000).noise((), 100).any()


def test_level_scale_validated() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        BuildingNoiseMixer(8000).noise((BuildingNoise.PUMP,), 100, level_scale=-1.0)
    with pytest.raises(ValueError, match="must be positive"):
        BuildingNoiseMixer(0)
