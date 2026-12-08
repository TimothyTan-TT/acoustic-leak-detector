import numpy as np
import pytest

from leak_analysis.recordings.wav_loader import WavLoader
from tests.leak_analysis.wav_bytes import encode


def _tone(rate: int, seconds: float = 1.0, hz: float = 1000.0) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    return 0.5 * np.sin(2 * np.pi * hz * t)


def test_resamples_stereo_int16_to_mono_8k() -> None:
    tone = _tone(44100)
    stereo = np.round(np.column_stack([tone, tone]) * 32767).astype(np.int16)
    clip = WavLoader().load(encode(stereo, 44100))
    assert clip.sample_rate_hz == 8000
    assert clip.original_sample_rate_hz == 44100
    assert clip.original_channels == 2
    assert clip.duration_s == pytest.approx(1.0, abs=0.01)
    assert float(np.max(np.abs(clip.samples))) == pytest.approx(0.5, abs=0.02)


@pytest.mark.parametrize(
    "samples",
    [
        np.round(_tone(8000) * 127 + 128).astype(np.uint8),
        np.round(_tone(8000) * 2**31).astype(np.int32),
        _tone(8000).astype(np.float32),
    ],
)
def test_scales_each_sample_format(samples: np.ndarray) -> None:
    clip = WavLoader().load(encode(samples, 8000))
    assert float(np.max(np.abs(clip.samples))) == pytest.approx(0.5, abs=0.02)


def test_trims_to_maximum_length() -> None:
    clip = WavLoader(max_seconds=2.0).load(encode(_tone(8000, seconds=5.0).astype(np.float32), 8000))
    assert clip.duration_s == pytest.approx(2.0)


def test_rejects_garbage_and_too_short() -> None:
    with pytest.raises(ValueError, match="not a readable WAV"):
        WavLoader().load(b"definitely not audio")
    with pytest.raises(ValueError, match="shorter than"):
        WavLoader().load(encode(_tone(8000, seconds=0.05).astype(np.float32), 8000))
