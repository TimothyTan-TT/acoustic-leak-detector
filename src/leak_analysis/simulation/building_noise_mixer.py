"""Adds pump, traffic and aircon noise to sensor signals."""

from collections.abc import Iterable
from types import MappingProxyType
from typing import ClassVar

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from leak_analysis.domain.building_noise import BuildingNoise

FloatArray = NDArray[np.float64]


class BuildingNoiseMixer:
    """Generates building noise and mixes it into a signal.

    These sources sit mostly below 250 Hz, under the band where leak hiss
    sits. Levels are demo assumptions (RMS at ``level_scale`` 1.0), chosen
    to match the dashboard's building noise.
    """

    LEVELS: ClassVar[MappingProxyType[BuildingNoise, float]] = MappingProxyType(
        {BuildingNoise.PUMP: 0.02, BuildingNoise.TRAFFIC: 0.015, BuildingNoise.AIRCON: 0.01}
    )

    def __init__(self, sample_rate_hz: int, rng: np.random.Generator | None = None) -> None:
        if sample_rate_hz <= 0:
            raise ValueError("sample rate must be positive")
        self._fs = sample_rate_hz
        self._rng = rng if rng is not None else np.random.default_rng()

    def noise(self, sources: Iterable[BuildingNoise], n_samples: int, level_scale: float = 1.0) -> FloatArray:
        """Return ``n_samples`` of the combined noise from ``sources``."""
        if level_scale < 0:
            raise ValueError("level scale must not be negative")
        total = np.zeros(n_samples)
        for source in sources:
            total += level_scale * self.LEVELS[source] * self._unit(source, n_samples)
        return total

    def _unit(self, source: BuildingNoise, n: int) -> FloatArray:
        """One building noise source (pump, traffic or aircon) at roughly unit level."""
        t = np.arange(n) / self._fs
        match source:
            case BuildingNoise.PUMP:
                f0 = self._rng.uniform(24.0, 30.0)
                harmonics = sum(
                    np.sin(2 * np.pi * f0 * k * t + self._rng.uniform(0, 2 * np.pi)) / k for k in range(1, 7)
                )
                x = np.asarray(harmonics, dtype=np.float64) + 0.5 * self._low_noise(n, 200.0)
            case BuildingNoise.TRAFFIC:
                swell = 1.0 + 0.5 * np.sin(2 * np.pi * self._rng.uniform(0.3, 1.0) * t)
                x = self._low_noise(n, 150.0) * swell
            case BuildingNoise.AIRCON:
                f0 = self._rng.uniform(110.0, 180.0)
                x = np.sin(2 * np.pi * f0 * t) + 0.4 * np.sin(4 * np.pi * f0 * t) + 0.3 * self._low_noise(n, 400.0)
        return np.asarray(x / (float(np.std(x)) + 1e-12), dtype=np.float64)

    def _low_noise(self, n: int, cutoff_hz: float) -> FloatArray:
        """Low-pass filtered white noise."""
        sos = signal.butter(4, cutoff_hz, btype="low", fs=self._fs, output="sos")
        return np.asarray(signal.sosfilt(sos, self._rng.normal(0.0, 1.0, n)), dtype=np.float64)
