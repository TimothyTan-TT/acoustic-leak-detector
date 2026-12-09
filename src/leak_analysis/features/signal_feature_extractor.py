"""MFCC and spectral features for a single sensor recording."""

import numpy as np
from numpy.typing import NDArray
from scipy import fft, signal, stats

from leak_analysis.features.mel_filterbank import MelFilterbank

FloatArray = NDArray[np.float64]


class SignalFeatureExtractor:
    """Turns one waveform into a fixed-length feature vector.

    Features: mean and standard deviation of 13 MFCCs, spectral centroid,
    bandwidth, roll-off and flatness, zero-crossing rate, log RMS, crest
    factor, kurtosis, envelope modulation depth, envelope peak modulation
    frequency and the energy share of four frequency bands.
    """

    N_MFCC = 13
    BANDS_HZ: tuple[tuple[float, float], ...] = (
        (0.0, 250.0),
        (250.0, 1000.0),
        (1000.0, 2500.0),
        (2500.0, 4000.0),
    )

    def __init__(self, sample_rate_hz: int = 8000, n_fft: int = 512, hop: int = 256) -> None:
        self._sample_rate_hz = sample_rate_hz
        self._n_fft = n_fft
        self._hop = hop
        self._filterbank = MelFilterbank(sample_rate_hz, n_fft)
        self._freqs = np.fft.rfftfreq(n_fft, d=1.0 / sample_rate_hz)

    @property
    def sample_rate_hz(self) -> int:
        """Sample rate this extractor expects."""
        return self._sample_rate_hz

    @property
    def feature_names(self) -> list[str]:
        """Names of the features, in output order."""
        names = [f"mfcc{i}_mean" for i in range(self.N_MFCC)]
        names += [f"mfcc{i}_std" for i in range(self.N_MFCC)]
        names += [
            "spectral_centroid_hz",
            "spectral_bandwidth_hz",
            "spectral_rolloff_hz",
            "spectral_flatness",
            "zero_crossing_rate",
            "log_rms",
            "crest_factor",
            "kurtosis",
            "envelope_modulation_depth",
            "envelope_modulation_hz",
        ]
        names += [f"band_{int(lo)}_{int(hi)}_share" for lo, hi in self.BANDS_HZ]
        return names

    def extract(self, samples: FloatArray, sample_rate_hz: int) -> FloatArray:
        """Return the feature vector for one recording."""
        if sample_rate_hz != self._sample_rate_hz:
            raise ValueError(f"expected {self._sample_rate_hz} Hz audio, got {sample_rate_hz} Hz")
        if samples.size < self._n_fft:
            raise ValueError(f"need at least {self._n_fft} samples")
        x = samples - float(np.mean(samples))
        power = self._power_spectrogram(x)
        features = np.concatenate([self._mfcc_stats(power), self._spectral(power), self._temporal(x, power)])
        return np.asarray(np.nan_to_num(features, nan=0.0, posinf=0.0, neginf=0.0), dtype=np.float64)

    def _power_spectrogram(self, x: FloatArray) -> FloatArray:
        """Short-time Fourier power spectrogram (frequency bins x frames) with a Hann window."""
        _, _, stft = signal.stft(
            x,
            fs=self._sample_rate_hz,
            window="hann",
            nperseg=self._n_fft,
            noverlap=self._n_fft - self._hop,
            boundary=None,
            padded=False,
        )
        return np.asarray(np.abs(stft) ** 2, dtype=np.float64)

    def _mfcc_stats(self, power: FloatArray) -> FloatArray:
        """Mean and standard deviation over time of each MFCC coefficient."""
        log_mel = np.log(self._filterbank.apply(power) + 1e-10)
        mfcc = fft.dct(log_mel, type=2, axis=0, norm="ortho")[: self.N_MFCC]
        return np.concatenate([mfcc.mean(axis=1), mfcc.std(axis=1)])

    def _spectral(self, power: FloatArray) -> FloatArray:
        """Spectral centroid, bandwidth, 85% roll-off and flatness of the time-averaged spectrum."""
        spectrum = power.mean(axis=1) + 1e-20
        total = float(spectrum.sum())
        centroid = float((self._freqs * spectrum).sum() / total)
        bandwidth = float(np.sqrt(((self._freqs - centroid) ** 2 * spectrum).sum() / total))
        cumulative = np.cumsum(spectrum) / total
        rolloff = float(self._freqs[int(np.searchsorted(cumulative, 0.85))])
        flatness = float(np.exp(np.mean(np.log(spectrum))) / np.mean(spectrum))
        return np.array([centroid, bandwidth, rolloff, flatness])

    def _temporal(self, x: FloatArray, power: FloatArray) -> FloatArray:
        """Time-domain and envelope features: loudness, zero crossings, crest, kurtosis, modulation, band shares."""
        rms = float(np.sqrt(np.mean(x**2)))
        zcr = float(np.mean(np.abs(np.diff(np.signbit(x).astype(np.int8)))))
        crest = float(np.max(np.abs(x)) / (rms + 1e-12))
        kurt = float(stats.kurtosis(x)) if rms > 0 else 0.0
        frame_energy = power.sum(axis=0)
        envelope = np.sqrt(frame_energy)
        depth = float(np.std(envelope) / (np.mean(envelope) + 1e-12))
        mod_hz = self._modulation_frequency(envelope)
        spectrum = power.mean(axis=1)
        total = float(spectrum.sum()) + 1e-20
        shares = [float(spectrum[(self._freqs >= lo) & (self._freqs < hi)].sum() / total) for lo, hi in self.BANDS_HZ]
        return np.array([zcr, np.log10(rms + 1e-9), crest, kurt, depth, mod_hz, *shares])

    def _modulation_frequency(self, envelope: FloatArray) -> float:
        """Strongest rate (Hz) at which the loudness rises and falls, e.g. a fan's beat; 0 for tiny clips."""
        if envelope.size < 4:
            return 0.0
        centred = envelope - envelope.mean()
        magnitude = np.abs(np.fft.rfft(centred))
        frame_rate = self._sample_rate_hz / self._hop
        freqs = np.fft.rfftfreq(envelope.size, d=1.0 / frame_rate)
        magnitude[0] = 0.0
        return float(freqs[int(np.argmax(magnitude))])
