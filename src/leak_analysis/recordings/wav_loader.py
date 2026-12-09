"""Reads WAV files into analysis-ready clips."""

import io
import math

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
    MIN_RATE_HZ = 1000
    MAX_RATE_HZ = 384_000
    ANALYSIS_BAND_HZ = 4000
    """Highest frequency the model looks at (half the 8 kHz analysis rate)."""
    MAX_POLYPHASE_FACTOR = 1000
    """Above this up/down factor a polyphase filter gets huge and slow, so an FFT resample is used instead."""

    def __init__(self, sample_rate_hz: int = 8000, max_seconds: float = 30.0) -> None:
        if sample_rate_hz <= 0 or max_seconds <= 0:
            raise ValueError("sample rate and maximum length must be positive")
        self._sample_rate_hz = sample_rate_hz
        self._max_seconds = max_seconds

    def load(self, data: bytes) -> AudioClip:
        """Decode a WAV file; raises ``ValueError`` if it is not usable."""
        try:
            rate, raw = wavfile.read(io.BytesIO(data))
        except Exception as error:  # scipy's parser fails in many ways on a damaged file (struct, zero division...)
            raise ValueError(f"not a readable WAV file: {error}") from error
        if not self.MIN_RATE_HZ <= rate <= self.MAX_RATE_HZ:
            raise ValueError(f"sample rate {rate} Hz is outside {self.MIN_RATE_HZ} to {self.MAX_RATE_HZ} Hz")
        if raw.ndim == 2 and raw.shape[1] == 0:
            raise ValueError("recording has no audio channels")
        channels = 1 if raw.ndim == 1 else int(raw.shape[1])
        warnings = self._format_warnings(raw, int(rate))
        mono = self._to_float(raw)
        if mono.ndim == 2:
            mono = mono.mean(axis=1)
        if mono.size < self.MIN_SECONDS * rate:
            raise ValueError(f"recording is shorter than {self.MIN_SECONDS} s")
        if mono.size > self._max_seconds * rate:
            warnings.append(f"Only the first {self._max_seconds:g} s of {mono.size / rate:.0f} s was used.")
        mono = mono[: int(self._max_seconds * rate)]
        resampled = self._resample(mono, int(rate))
        if not np.all(np.isfinite(resampled)):
            raise ValueError("recording contains invalid samples")
        return AudioClip(
            samples=np.clip(resampled, -1.0, 1.0),
            sample_rate_hz=self._sample_rate_hz,
            original_sample_rate_hz=int(rate),
            original_channels=channels,
            warnings=tuple(warnings),
        )

    def _format_warnings(self, raw: NDArray[np.generic], rate: int) -> list[str]:
        """Plain-language notes on file formats that distort what the model hears."""
        warnings: list[str] = []
        if raw.dtype == np.uint8:
            warnings.append(
                "8-bit recording: its rounding noise is louder than a quiet pipe, so a quiet pipe can sound "
                "like a small leak's hiss. Record at 16-bit or better."
            )
        if np.issubdtype(raw.dtype, np.floating) and float(np.max(np.abs(raw[np.isfinite(raw)]), initial=0.0)) > 1.0:
            warnings.append(
                "Float samples go beyond -1..1 (the file is not normalised), so the loud parts were cut off. "
                "Scale the file to -1..1 before uploading."
            )
        if rate < 2 * self.ANALYSIS_BAND_HZ:
            warnings.append(
                f"Recorded at {rate} Hz, so nothing above {rate // 2} Hz was captured; small-leak hiss sits "
                f"up to {self.ANALYSIS_BAND_HZ} Hz. Record at 8 kHz or more."
            )
        return warnings

    @staticmethod
    def _to_float(raw: NDArray[np.generic]) -> NDArray[np.float64]:
        """Scale integer or float WAV samples to floats in -1..1."""
        if raw.dtype == np.uint8:
            return (np.asarray(raw, dtype=np.float64) - 128.0) / 128.0
        if np.issubdtype(raw.dtype, np.integer):
            return np.asarray(raw, dtype=np.float64) / 2.0 ** (8 * raw.dtype.itemsize - 1)
        if np.issubdtype(raw.dtype, np.floating):
            return np.asarray(raw, dtype=np.float64)
        raise ValueError(f"unsupported WAV sample format {raw.dtype}")

    def _resample(self, x: NDArray[np.float64], rate: int) -> NDArray[np.float64]:
        """Resample to the analysis rate: polyphase for ordinary rates, FFT resampling for odd ones."""
        if rate == self._sample_rate_hz:
            return x
        divisor = math.gcd(rate, self._sample_rate_hz)
        up, down = self._sample_rate_hz // divisor, rate // divisor
        if max(up, down) > self.MAX_POLYPHASE_FACTOR:  # an odd rate such as 44 099 Hz
            target = max(1, round(x.size * self._sample_rate_hz / rate))
            return np.asarray(signal.resample(x, target), dtype=np.float64)
        resampled = signal.resample_poly(x, up, down)
        return np.asarray(resampled, dtype=np.float64)
