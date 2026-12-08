"""Cuts a recording into fixed-length slices, matching the training clips."""

import numpy as np
from numpy.typing import NDArray


class ClipSegmenter:
    """Splits samples into consecutive slices of ``segment_s`` seconds.

    A trailing piece shorter than half a slice is dropped; a recording shorter
    than one slice becomes a single slice.
    """

    def __init__(self, segment_s: float = 1.0, max_segments: int = 30) -> None:
        if segment_s <= 0 or max_segments <= 0:
            raise ValueError("segment length and count must be positive")
        self._segment_s = segment_s
        self._max_segments = max_segments

    def split(self, samples: NDArray[np.float64], sample_rate_hz: int) -> list[NDArray[np.float64]]:
        """Return the slices, at most ``max_segments`` of them."""
        size = round(self._segment_s * sample_rate_hz)
        if samples.size <= size:
            return [samples]
        segments = [samples[start : start + size] for start in range(0, samples.size, size)]
        if segments[-1].size < size / 2:
            segments.pop()
        return segments[: self._max_segments]
