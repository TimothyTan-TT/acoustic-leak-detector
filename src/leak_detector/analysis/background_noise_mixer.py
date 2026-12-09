from types import MappingProxyType
from typing import ClassVar

import numpy as np
import numpy.typing as npt
from scipy import signal

from leak_detector.simulation.background_noise import BackgroundNoise

FloatArray = npt.NDArray[np.float64]


class BackgroundNoiseMixer:
    """Adds building noise (pump, road traffic, aircon) to what a sensor hears.

    These sources are mostly below 250 Hz, under the band where leak hiss sits.
    Levels are demo assumptions chosen to trip a simple loudness alarm.
    """

    LEVELS: ClassVar[MappingProxyType[BackgroundNoise, float]] = MappingProxyType(
        {BackgroundNoise.PUMP: 0.02, BackgroundNoise.TRAFFIC: 0.015, BackgroundNoise.AIRCON: 0.01}
    )

    def __init__(self, sample_rate_hz: int, seed: int | None = None) -> None:
        self._fs = sample_rate_hz
        self._rng = np.random.default_rng(seed)

    def mix(self, samples: list[float], sources: tuple[BackgroundNoise, ...]) -> list[float]:
        """Add the chosen building noise sources to a waveform, clipped to -1..1; unchanged when none are chosen."""
        if not sources:
            return samples
        out = np.asarray(samples, dtype=np.float64)
        for source in sources:
            out = out + self.LEVELS[source] * self._unit(source, out.size)
        return [float(v) for v in np.clip(out, -1.0, 1.0)]

    def _unit(self, source: BackgroundNoise, n: int) -> FloatArray:
        """One noise source (pump, traffic or aircon) at roughly unit level."""
        t = np.arange(n) / self._fs
        if source is BackgroundNoise.PUMP:
            f0 = self._rng.uniform(24.0, 30.0)
            x = sum(np.sin(2 * np.pi * f0 * k * t + self._rng.uniform(0, 6.3)) / k for k in range(1, 7))
            x = np.asarray(x, dtype=np.float64) + 0.5 * self._low_noise(n, 200.0)
        elif source is BackgroundNoise.TRAFFIC:
            swell = 1.0 + 0.5 * np.sin(2 * np.pi * self._rng.uniform(0.3, 1.0) * t)
            x = self._low_noise(n, 150.0) * swell
        else:
            f0 = self._rng.uniform(110.0, 180.0)
            x = np.sin(2 * np.pi * f0 * t) + 0.4 * np.sin(4 * np.pi * f0 * t) + 0.3 * self._low_noise(n, 400.0)
        return np.asarray(x / (float(np.std(x)) + 1e-12), dtype=np.float64)

    def _low_noise(self, n: int, cutoff_hz: float) -> FloatArray:
        """Low-pass filtered white noise."""
        sos = signal.butter(4, cutoff_hz, btype="low", fs=self._fs, output="sos")
        return np.asarray(signal.sosfilt(sos, self._rng.normal(0.0, 1.0, n)), dtype=np.float64)
