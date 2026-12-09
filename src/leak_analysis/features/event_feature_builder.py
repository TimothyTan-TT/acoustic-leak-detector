"""Event-level feature vector built from several sensors."""

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from leak_analysis.domain.sensor_reading import SensorReading
from leak_analysis.features.signal_feature_extractor import SignalFeatureExtractor

FloatArray = NDArray[np.float64]


class EventFeatureBuilder:
    """Combines per-sensor features with cross-sensor features.

    Uses the loudest healthy sensor's features, then adds how well the two
    loudest sensors agree (peak normalised cross-correlation), their level
    difference and how many healthy sensors contributed.
    """

    CROSS_FEATURE_NAMES: tuple[str, ...] = (
        "cross_correlation_peak",
        "level_ratio_db",
        "healthy_sensor_count",
    )

    def __init__(self, extractor: SignalFeatureExtractor | None = None) -> None:
        self._extractor = extractor or SignalFeatureExtractor()

    @property
    def feature_names(self) -> list[str]:
        """Names of the event features, in output order."""
        return self._extractor.feature_names + list(self.CROSS_FEATURE_NAMES)

    def build(self, readings: list[SensorReading]) -> FloatArray:
        """Return the feature vector for the healthy readings of one event."""
        if not readings:
            raise ValueError("at least one healthy reading is required")
        signals = [np.asarray(r.samples, dtype=np.float64) for r in readings]
        order = np.argsort([-float(np.std(s)) for s in signals])
        loudest = signals[int(order[0])]
        base = self._extractor.extract(loudest, readings[int(order[0])].sample_rate_hz)
        if len(signals) < 2:
            cross = np.array([0.0, 0.0, 1.0])
        else:
            second = signals[int(order[1])]
            cross = np.array(
                [
                    self._correlation_peak(loudest, second),
                    20.0 * np.log10((np.std(loudest) + 1e-12) / (np.std(second) + 1e-12)),
                    float(len(signals)),
                ]
            )
        return np.concatenate([base, cross])

    @staticmethod
    def _correlation_peak(a: FloatArray, b: FloatArray) -> float:
        """Peak of the normalised cross-correlation of two signals (0 to 1): how alike the two sensors sound."""
        a = a - a.mean()
        b = b - b.mean()
        norm = float(np.sqrt(np.sum(a**2) * np.sum(b**2))) + 1e-12
        return float(np.max(np.abs(signal.correlate(a, b, mode="full", method="fft"))) / norm)
