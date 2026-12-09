"""Feature matrix with class and intensity labels."""

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class LabelledDataset:
    """Training examples: features, class labels, leak intensities and sample weights.

    ``groups`` names the recording each row came from, so slices of one
    recording are never split between training and validation; simulated rows
    each get their own group. Empty ``weights`` and ``groups`` take defaults
    (weight 1, one group per row).
    """

    features: NDArray[np.float64]
    labels: NDArray[np.str_]
    intensities: NDArray[np.float64]
    weights: NDArray[np.float64] = field(default_factory=lambda: np.empty(0))
    groups: NDArray[np.str_] = field(default_factory=lambda: np.empty(0, dtype=str))

    def __post_init__(self) -> None:
        """Check every array has one row per example, filling in unit weights and one group per row when omitted."""
        n = self.features.shape[0]
        if self.labels.shape[0] != n or self.intensities.shape[0] != n:
            raise ValueError("features, labels and intensities must have the same length")
        if self.weights.size == 0:
            object.__setattr__(self, "weights", np.ones(n))
        if self.groups.size == 0:
            object.__setattr__(self, "groups", np.array([f"row-{i}" for i in range(n)]))
        if self.weights.shape[0] != n or self.groups.shape[0] != n:
            raise ValueError("weights and groups must match the number of rows")

    def __len__(self) -> int:
        """Number of examples."""
        return int(self.features.shape[0])

    def subset(self, idx: NDArray[np.intp]) -> "LabelledDataset":
        """Return the rows at ``idx``."""
        return LabelledDataset(
            features=self.features[idx],
            labels=self.labels[idx],
            intensities=self.intensities[idx],
            weights=self.weights[idx],
            groups=self.groups[idx],
        )

    def concat(self, other: "LabelledDataset") -> "LabelledDataset":
        """Return this dataset followed by ``other``."""
        if len(other) == 0:
            return self
        return LabelledDataset(
            features=np.vstack([self.features, other.features]),
            labels=np.concatenate([self.labels, other.labels]),
            intensities=np.concatenate([self.intensities, other.intensities]),
            weights=np.concatenate([self.weights, other.weights]),
            groups=np.concatenate([self.groups, other.groups]),
        )
