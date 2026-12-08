import numpy as np

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.model.training_data_generator import TrainingDataGenerator


def test_balanced_labelled_dataset() -> None:
    builder = EventFeatureBuilder()
    data = TrainingDataGenerator(builder, SensorFaultDetector(), seed=3).generate(40)
    assert data.features.shape[1] == len(builder.feature_names)
    labels, counts = np.unique(data.labels, return_counts=True)
    assert set(labels) == {kind.value for kind in LeakKind}
    assert counts.min() >= 8
    leaks = np.isin(data.labels, ["small_leak", "large_leak"])
    assert np.all(data.intensities[~leaks] == 0.0)
    assert np.all(data.intensities[leaks] > 0.0)
