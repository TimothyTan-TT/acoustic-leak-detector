from pathlib import Path

import numpy as np
import pytest

from leak_analysis.model.leak_classifier import LeakClassifier


def test_untrained_model_refuses_to_predict() -> None:
    with pytest.raises(RuntimeError):
        LeakClassifier().predict(np.zeros(43))


def test_save_and_load_round_trip(trained_classifier: LeakClassifier, tmp_path: Path) -> None:
    path = tmp_path / "model.joblib"
    trained_classifier.save(path)
    loaded = LeakClassifier.load(path)
    features = np.random.default_rng(0).normal(size=trained_classifier.info.n_features)  # type: ignore[union-attr]
    # Parallel tree evaluation can change float rounding, so compare approximately.
    before, after = trained_classifier.predict(features), loaded.predict(features)
    assert after.label is before.label
    assert after.probabilities == pytest.approx(before.probabilities)
    assert after.intensity == pytest.approx(before.intensity)
    assert loaded.info == trained_classifier.info


def test_validation_accuracy_recorded(trained_classifier: LeakClassifier) -> None:
    assert trained_classifier.info is not None
    assert trained_classifier.info.validation_accuracy > 0.85
