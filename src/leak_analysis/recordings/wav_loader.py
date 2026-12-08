"""Reads WAV files into analysis-ready clips."""

import io
import math
import wave

import numpy as np
from numpy.typing import NDArray
from scipy import signal
from scipy.io import wavfile

from leak_analysis.recordings.audio_clip import AudioClip


class WavLoader:
    """Decodes WAV bytes to mono samples in -1..1, resampled to the model's rate.

    Accepts 8, 16, 24 and 32-bit integer and 32/64-bit float PCM, mono or
    multichannel (channels are averaged). Gain is kept as recorded: quiet
    recordings stay quiet, as a real sensor's would.
    """

    MIN_SECONDS = 0.1

    def __init__(self, sample_rate_hz: int = 8000, max_seconds: float = 30.0) -> None:
        if sample_rate_hz <= 0 or max_seconds <= 0:
            raise ValueError("sample rate and maximum length must be positive")
        self._sample_rate_hz = sample_rate_hz
        self._max_seconds = max_seconds

    def load(self, data: bytes) -> AudioClip:
        """Decode a WAV file; raises ``ValueError`` if it is not usable."""
        try:
            rate, raw = wavfile.read(io.BytesIO(data))
        except (ValueError, EOFError, wave.Error) as error:
            raise ValueError(f"not a readable WAV file: {error}") from error
        channels = 1 if raw.ndim == 1 else int(raw.shape[1])
        mono = self._to_float(raw)
        if mono.ndim == 2:
            mono = mono.mean(axis=1)
        if mono.size < self.MIN_SECONDS * rate:
            raise ValueError(f"recording is shorter than {self.MIN_SECONDS} s")
        mono = mono[: int(self._max_seconds * rate)]
        resampled = self._resample(mono, int(rate))
        if not np.all(np.isfinite(resampled)):
            raise ValueError("recording contains invalid samples")
        return AudioClip(
            samples=np.clip(resampled, -1.0, 1.0),
            sample_rate_hz=self._sample_rate_hz,
            original_sample_rate_hz=int(rate),
            original_channels=channels,
        )

    @staticmethod
    def _to_float(raw: NDArray[np.generic]) -> NDArray[np.float64]:
        if raw.dtype == np.uint8:
            return (np.asarray(raw, dtype=np.float64) - 128.0) / 128.0
        if np.issubdtype(raw.dtype, np.integer):
            return np.asarray(raw, dtype=np.float64) / 2.0 ** (8 * raw.dtype.itemsize - 1)
        if np.issubdtype(raw.dtype, np.floating):
            return np.asarray(raw, dtype=np.float64)
        raise ValueError(f"unsupported WAV sample format {raw.dtype}")

    def _resample(self, x: NDArray[np.float64], rate: int) -> NDArray[np.float64]:
        if rate == self._sample_rate_hz:
            return x
        divisor = math.gcd(rate, self._sample_rate_hz)
        resampled = signal.resample_poly(x, self._sample_rate_hz // divisor, rate // divisor)
        return np.asarray(resampled, dtype=np.float64)
