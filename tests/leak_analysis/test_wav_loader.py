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


@pytest.mark.parametrize("rate", [1, 999, 384_001, 10_000_019])
def test_rejects_sample_rates_outside_the_supported_range(rate: int) -> None:
    # A huge or odd rate would make the resampling filter enormous (seconds of CPU, gigabytes of memory).
    with pytest.raises(ValueError, match="sample rate"):
        WavLoader().load(encode(np.zeros(max(rate // 5, 10), dtype=np.int16), rate))


def test_odd_sample_rate_is_resampled_quickly() -> None:
    clip = WavLoader().load(encode(_tone(44_099).astype(np.float32), 44_099))
    assert clip.sample_rate_hz == 8000
    assert clip.duration_s == pytest.approx(1.0, abs=0.01)
    assert float(np.max(np.abs(clip.samples))) == pytest.approx(0.5, abs=0.05)


@pytest.mark.parametrize("offset", [4, 12, 16, 20, 22, 24, 32, 34])
def test_damaged_headers_raise_value_error(offset: int) -> None:
    data = bytearray(encode(_tone(8000).astype(np.float32), 8000))
    data[offset : offset + 2] = b"\x00\x00"
    with pytest.raises(ValueError, match=r"WAV|sample rate"):
        WavLoader().load(bytes(data))


def test_clean_16_bit_file_has_no_warnings() -> None:
    assert WavLoader().load(encode(np.round(_tone(8000) * 32767).astype(np.int16), 8000)).warnings == ()


@pytest.mark.parametrize(
    ("samples", "rate", "expected"),
    [
        (np.round(_tone(8000) * 127 + 128).astype(np.uint8), 8000, "8-bit"),
        ((_tone(8000) * 3).astype(np.float32), 8000, "not normalised"),
        (np.round(_tone(4000, hz=500) * 32767).astype(np.int16), 4000, "nothing above 2000 Hz"),
        (np.round(_tone(8000, seconds=31) * 32767).astype(np.int16), 8000, "first 30 s of 31 s"),
    ],
)
def test_warns_about_files_that_distort_what_the_model_hears(samples: np.ndarray, rate: int, expected: str) -> None:
    warnings = WavLoader().load(encode(samples, rate)).warnings
    assert any(expected in warning for warning in warnings), warnings
