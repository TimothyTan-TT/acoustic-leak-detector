import numpy as np
import pytest

from leak_analysis.features.signal_feature_extractor import SignalFeatureExtractor


def test_vector_matches_names() -> None:
    extractor = SignalFeatureExtractor()
    features = extractor.extract(np.random.default_rng(0).normal(size=8000), 8000)
    assert features.shape == (len(extractor.feature_names),)
    assert np.all(np.isfinite(features))


def test_tone_centroid_near_its_frequency() -> None:
    extractor = SignalFeatureExtractor()
    t = np.arange(8000) / 8000
    features = extractor.extract(np.sin(2 * np.pi * 1000 * t), 8000)
    centroid = features[extractor.feature_names.index("spectral_centroid_hz")]
    assert 900 < centroid < 1100


def test_rejects_wrong_sample_rate() -> None:
    with pytest.raises(ValueError, match="expected 8000 Hz"):
        SignalFeatureExtractor().extract(np.zeros(8000), 16000)
