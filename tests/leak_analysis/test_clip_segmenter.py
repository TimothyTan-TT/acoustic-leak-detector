import numpy as np
import pytest

from leak_analysis.recordings.clip_segmenter import ClipSegmenter


@pytest.mark.parametrize(("seconds", "expected"), [(0.5, 1), (1.0, 1), (2.4, 2), (2.6, 3)])
def test_slice_count(seconds: float, expected: int) -> None:
    assert len(ClipSegmenter().split(np.zeros(int(8000 * seconds)), 8000)) == expected


def test_caps_slice_count() -> None:
    assert len(ClipSegmenter(max_segments=4).split(np.zeros(80000), 8000)) == 4


def test_rejects_bad_settings() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        ClipSegmenter(segment_s=0)
