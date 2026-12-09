"""Ranks sensors by proximity and estimates the source position."""

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from leak_analysis.domain.sensor_reading import SensorReading

FloatArray = NDArray[np.float64]


class LeakLocaliser:
    """Locates an acoustic source between sensors on one pipe run.

    The closest sensor is the one with the most energy in the leak band.
    The position comes from the time delay between the two closest sensors,
    found by cross-correlation: x = (p1 + p2 + v * (t1 - t2)) / 2.
    """

    def __init__(
        self,
        wave_speed_m_s: float = 1200.0,
        band_hz: tuple[float, float] = (100.0, 3000.0),
    ) -> None:
        self._wave_speed_m_s = wave_speed_m_s
        self._band_hz = band_hz

    def rank_by_proximity(self, readings: list[SensorReading]) -> list[SensorReading]:
        """Return readings ordered from closest to furthest from the source."""
        return sorted(readings, key=self._band_energy, reverse=True)

    def estimate_position(self, first: SensorReading, second: SensorReading) -> float | None:
        """Estimate where the source sits between two sensors, in metres."""
        if first.sample_rate_hz != second.sample_rate_hz or first.position_m == second.position_m:
            return None
        rate = first.sample_rate_hz
        a = self._filtered(first)
        b = self._filtered(second)
        correlation = signal.correlate(a, b, mode="full", method="fft")
        lags = signal.correlation_lags(a.size, b.size, mode="full")
        spacing = abs(first.position_m - second.position_m)
        max_lag = int(np.ceil(spacing / self._wave_speed_m_s * rate)) + 1
        window = np.abs(lags) <= max_lag
        best_lag = int(lags[window][int(np.argmax(correlation[window]))])
        delta_t = best_lag / rate
        # Signed so that delta_t = t_first - t_second, with first and second at
        # their own positions along the pipe.
        direction = 1.0 if first.position_m < second.position_m else -1.0
        low, high = sorted((first.position_m, second.position_m))
        position = (low + high + direction * self._wave_speed_m_s * delta_t) / 2.0
        return float(np.clip(position, low, high))

    def _filtered(self, reading: SensorReading) -> FloatArray:
        """The reading band-passed to the leak band, with its DC offset removed."""
        x = np.asarray(reading.samples, dtype=np.float64)
        nyquist = reading.sample_rate_hz / 2
        high = min(self._band_hz[1], nyquist * 0.95)
        sos = signal.butter(4, [self._band_hz[0], high], btype="band", fs=reading.sample_rate_hz, output="sos")
        return np.asarray(signal.sosfilt(sos, x - x.mean()), dtype=np.float64)

    def _band_energy(self, reading: SensorReading) -> float:
        """Mean power of the reading in the leak band; used to rank which sensor is closest."""
        return float(np.mean(self._filtered(reading) ** 2))
