"""A mono recording resampled for analysis."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class AudioClip:
    """Mono samples in -1..1 at ``sample_rate_hz``, plus where they came from."""

    samples: NDArray[np.float64]
    sample_rate_hz: int
    original_sample_rate_hz: int
    original_channels: int
    warnings: tuple[str, ...] = ()
    """Things about the file that make the analysis less trustworthy, in plain words."""

    @property
    def duration_s(self) -> float:
        """Length of the clip in seconds."""
        return self.samples.size / self.sample_rate_hz
