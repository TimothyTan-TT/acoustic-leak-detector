"""Triangular mel-scale filterbank used to compute MFCCs."""

import numpy as np
from numpy.typing import NDArray


class MelFilterbank:
    """Maps a linear power spectrum onto mel-spaced bands."""

    def __init__(
        self,
        sample_rate_hz: int,
        n_fft: int,
        n_mels: int = 40,
        min_hz: float = 50.0,
        max_hz: float | None = None,
    ) -> None:
        top = max_hz if max_hz is not None else sample_rate_hz / 2
        if not 0 <= min_hz < top <= sample_rate_hz / 2:
            raise ValueError("frequency range must lie within 0 and Nyquist")
        mel_points = np.linspace(self._hz_to_mel(min_hz), self._hz_to_mel(top), n_mels + 2)
        hz_points = self._mel_to_hz(mel_points)
        bin_freqs = np.fft.rfftfreq(n_fft, d=1.0 / sample_rate_hz)
        weights = np.zeros((n_mels, bin_freqs.size))
        for m in range(n_mels):
            left, centre, right = hz_points[m], hz_points[m + 1], hz_points[m + 2]
            rising = (bin_freqs - left) / (centre - left)
            falling = (right - bin_freqs) / (right - centre)
            weights[m] = np.maximum(0.0, np.minimum(rising, falling))
        self._weights: NDArray[np.float64] = weights

    @property
    def n_mels(self) -> int:
        """Number of mel bands."""
        return int(self._weights.shape[0])

    def apply(self, power_spectrogram: NDArray[np.float64]) -> NDArray[np.float64]:
        """Project a (bins, frames) power spectrogram to (mels, frames)."""
        return np.asarray(self._weights @ power_spectrogram, dtype=np.float64)

    @staticmethod
    def _hz_to_mel(hz: float | NDArray[np.float64]) -> NDArray[np.float64]:
        """Convert hertz to mels (HTK formula)."""
        return np.asarray(2595.0 * np.log10(1.0 + np.asarray(hz) / 700.0), dtype=np.float64)

    @staticmethod
    def _mel_to_hz(mel: NDArray[np.float64]) -> NDArray[np.float64]:
        """Convert mels back to hertz (HTK formula)."""
        return np.asarray(700.0 * (10.0 ** (mel / 2595.0) - 1.0), dtype=np.float64)
