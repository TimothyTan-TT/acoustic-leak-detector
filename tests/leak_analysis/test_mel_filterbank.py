import numpy as np
import pytest

from leak_analysis.features.mel_filterbank import MelFilterbank


def test_shape_and_non_negative() -> None:
    bank = MelFilterbank(8000, 512, n_mels=20)
    out = bank.apply(np.ones((257, 4)))
    assert out.shape == (20, 4)
    assert np.all(out >= 0)


def test_rejects_range_above_nyquist() -> None:
    with pytest.raises(ValueError, match="Nyquist"):
        MelFilterbank(8000, 512, max_hz=5000)
