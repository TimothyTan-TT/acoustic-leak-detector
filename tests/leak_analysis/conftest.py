from collections.abc import Callable
from pathlib import Path

import pytest

from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.recordings.recording_store import RecordingStore
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


@pytest.fixture(autouse=True)
def isolated_recordings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "recordings"
    monkeypatch.setenv(RecordingStore.DIR_ENV, str(folder))
    return folder


@pytest.fixture(scope="session")
def trained_classifier() -> LeakClassifier:
    model, _ = ModelTrainer(n_events=600, n_estimators=60, seed=7).train()
    return model


@pytest.fixture
def sensors() -> list[SensorPlacement]:
    return [
        SensorPlacement(sensor_id="A", position_m=0.0),
        SensorPlacement(sensor_id="B", position_m=30.0),
    ]


@pytest.fixture
def synthesizer_factory() -> Callable[[int], WaveformSynthesizer]:
    return lambda seed: WaveformSynthesizer(seed=seed)
