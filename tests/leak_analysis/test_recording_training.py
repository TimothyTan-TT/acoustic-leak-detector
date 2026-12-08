from pathlib import Path

import numpy as np
import pytest

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.model.recording_dataset_builder import RecordingDatasetBuilder
from leak_analysis.recordings.audio_clip import AudioClip
from leak_analysis.recordings.recording_store import RecordingStore
from leak_analysis.recordings.wav_loader import WavLoader
from tests.leak_analysis.wav_bytes import simulated_wav

SPECS = {
    LeakKind.NO_LEAK: ScenarioSpec(kind=LeakKind.NO_LEAK),
    LeakKind.SMALL_LEAK: ScenarioSpec.leak(0.3, 4.0),
    LeakKind.LARGE_LEAK: ScenarioSpec.leak(0.8, 4.0),
    LeakKind.BACKGROUND_NOISE: ScenarioSpec(
        kind=LeakKind.BACKGROUND_NOISE, intensity=0.6, source_position_m=4.0, noise_source=NoiseSource.TAPPING
    ),
}


def _recordings(tmp_path: Path, per_class: int) -> list[tuple[LabelledRecording, AudioClip]]:
    store = RecordingStore(tmp_path / "store")
    for i in range(per_class):
        for kind, spec in SPECS.items():
            store.save(WavLoader().load(simulated_wav(spec, seed=100 + i)), kind)
    return store.load_all()


def test_builder_slices_and_weights(tmp_path: Path) -> None:
    recordings = _recordings(tmp_path, 1)
    data = RecordingDatasetBuilder(EventFeatureBuilder(), SensorFaultDetector()).build(recordings, weight=5.0)
    assert len(data) == 12  # 4 recordings x 3 one-second slices
    assert np.all(data.weights == 5.0)
    assert len(set(data.groups)) == 4


def test_builder_with_no_recordings() -> None:
    data = RecordingDatasetBuilder(EventFeatureBuilder(), SensorFaultDetector()).build([], weight=5.0)
    assert len(data) == 0


def test_few_recordings_are_used_but_not_validated(tmp_path: Path) -> None:
    _, report = ModelTrainer(n_events=120, n_estimators=20, recordings=_recordings(tmp_path, 1)).train()
    assert report.info.n_real_recordings == 4
    assert report.info.real_validation_accuracy is None
    assert "not measured" in report.to_text()


def test_enough_recordings_are_validated(tmp_path: Path) -> None:
    _, report = ModelTrainer(n_events=120, n_estimators=20, recordings=_recordings(tmp_path, 2)).train()
    assert report.info.n_real_recordings == 8
    assert report.info.real_validation_accuracy is not None


def test_rejects_non_positive_weight() -> None:
    with pytest.raises(ValueError, match="real_weight"):
        ModelTrainer(real_weight=0)
