"""Random forest classifier and intensity regressor for leak events."""

from pathlib import Path
from typing import Any

import joblib
import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor

from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.model.class_prediction import ClassPrediction
from leak_analysis.model.labelled_dataset import LabelledDataset
from leak_analysis.model.model_info import ModelInfo


class LeakClassifier:
    """Predicts the event class and, for leaks, how intense the leak is."""

    # Bump whenever the training data or features change, so stale saved models are retrained.
    FORMAT_VERSION = 3  # 3: thunderstorm, lightning and earthquake noise in training

    def __init__(self, n_estimators: int = 200, seed: int = 0) -> None:
        self._classifier = RandomForestClassifier(
            n_estimators=n_estimators, random_state=seed, n_jobs=-1, class_weight="balanced"
        )
        self._regressor = RandomForestRegressor(n_estimators=n_estimators, random_state=seed, n_jobs=-1)
        self._info: ModelInfo | None = None
        self._fitted = False

    @property
    def info(self) -> ModelInfo | None:
        """Training facts, once the model has been trained by ``ModelTrainer``."""
        return self._info

    @info.setter
    def info(self, value: ModelInfo) -> None:
        """Attach training metadata (accuracy, sizes) after fitting."""
        self._info = value

    @property
    def is_fitted(self) -> bool:
        """Whether the model has been trained."""
        return self._fitted

    def fit(self, dataset: LabelledDataset) -> None:
        """Train both the classifier and the intensity regressor."""
        self._classifier.fit(dataset.features, dataset.labels, sample_weight=dataset.weights)
        leaks = np.isin(dataset.labels, [LeakKind.SMALL_LEAK.value, LeakKind.LARGE_LEAK.value])
        if not leaks.any():
            raise ValueError("training data contains no leaks")
        self._regressor.fit(dataset.features[leaks], dataset.intensities[leaks], sample_weight=dataset.weights[leaks])
        self._fitted = True

    def predict(self, features: NDArray[np.float64]) -> ClassPrediction:
        """Classify one event's feature vector."""
        return self.predict_average(features.reshape(1, -1))

    def predict_average(self, features: NDArray[np.float64]) -> ClassPrediction:
        """Classify several slices of one recording by averaging their probabilities."""
        self._require_fitted()
        rows = np.atleast_2d(features)
        probabilities = self._classifier.predict_proba(rows).mean(axis=0)
        by_class = dict.fromkeys(LeakKind, 0.0)
        for name, p in zip(self._classifier.classes_, probabilities, strict=True):
            by_class[LeakKind(str(name))] = float(p)
        label = max(by_class, key=lambda kind: by_class[kind])
        intensity = float(np.clip(self._regressor.predict(rows).mean(), 0.0, 1.0)) if label.is_leak else 0.0
        return ClassPrediction(label=label, probabilities=by_class, intensity=intensity)

    def predict_labels(self, features: NDArray[np.float64]) -> NDArray[np.str_]:
        """Classify many feature vectors at once."""
        self._require_fitted()
        return np.asarray(self._classifier.predict(features))

    def predict_intensities(self, features: NDArray[np.float64]) -> NDArray[np.float64]:
        """Predict leak intensity for many feature vectors at once."""
        self._require_fitted()
        return np.asarray(self._regressor.predict(features), dtype=np.float64)

    def save(self, path: Path) -> None:
        """Write the trained model to ``path``."""
        self._require_fitted()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "format_version": self.FORMAT_VERSION,
            "classifier": self._classifier,
            "regressor": self._regressor,
            "info": self._info.model_dump(mode="json") if self._info else None,
        }
        # Write beside the target and swap it in, so a crash mid-write never leaves a broken model file.
        partial = path.with_name(f"{path.name}.partial")
        joblib.dump(payload, partial)
        partial.replace(path)

    @classmethod
    def load(cls, path: Path) -> "LeakClassifier":
        """Load a model written by :meth:`save`.

        Only load files this package wrote: joblib files can run code on load.
        """
        payload = joblib.load(path)
        if not isinstance(payload, dict) or payload.get("format_version") != cls.FORMAT_VERSION:
            raise ValueError(f"{path} is not a compatible leak model")
        model = cls()
        model._classifier = payload["classifier"]
        model._regressor = payload["regressor"]
        if payload.get("info") is not None:
            model._info = ModelInfo.model_validate(payload["info"])
        model._fitted = True
        return model

    def _require_fitted(self) -> None:
        """Raise RuntimeError if the model is used before it has been trained."""
        if not self._fitted:
            raise RuntimeError("the model has not been trained")
