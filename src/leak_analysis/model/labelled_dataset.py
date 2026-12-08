"""Feature matrix with class and intensity labels."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class LabelledDataset:
    """Training examples: features, class labels and leak intensities."""

    features: NDArray[np.float64]
    labels: NDArray[np.str_]
    intensities: NDArray[np.float64]

    def __post_init__(self) -> None:
        n = self.features.shape[0]
        if self.labels.shape[0] != n or self.intensities.shape[0] != n:
            raise ValueError("features, labels and intensities must have the same length")

    def __len__(self) -> int:
        return int(self.features.shape[0])
