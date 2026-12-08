import dataclasses
from pathlib import Path

import numpy as np
import pytest

from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.building_noise import BuildingNoise
from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.domain.severity import Severity
from leak_analysis.domain.summary_source import SummarySource
from leak_analysis.leak_analyzer import LeakAnalyzer
from leak_analysis.model import model_trainer
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.recordings.recording_store import RecordingStore
from leak_analysis.recordings.wav_loader import WavLoader
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer
from leak_analysis.summary.template_summary_generator import TemplateSummaryGenerator
from tests.leak_analysis.wav_bytes import encode, simulated_wav


@pytest.fixture
def analyzer(trained_classifier: LeakClassifier) -> LeakAnalyzer:
    return LeakAnalyzer(trained_classifier, TemplateSummaryGenerator())


def _analyse(
    analyzer: LeakAnalyzer, spec: ScenarioSpec, sensors: list[SensorPlacement], seed: int = 21
) -> AnalysisResult:
    event = WaveformSynthesizer(seed=seed).synthesize(spec, sensors, "evt", "pipe-1")
    return analyzer.analyze(event)


def test_large_leak_near_a(analyzer: LeakAnalyzer, sensors: list[SensorPlacement]) -> None:
    result = _analyse(analyzer, ScenarioSpec.leak(0.9, 6.0), sensors)
    assert result.label is LeakKind.LARGE_LEAK
    assert result.is_leak
    assert not result.is_false_alarm
    assert (result.primary_sensor_id, result.secondary_sensor_id) == ("A", "B")
    assert result.estimated_leak_position_m == pytest.approx(6.0, abs=1.5)
    assert result.severity in (Severity.MEDIUM, Severity.HIGH)
    assert "leak" in result.summary.lower()
    assert result.summary_source is SummarySource.TEMPLATE


def test_small_leak(analyzer: LeakAnalyzer, sensors: list[SensorPlacement]) -> None:
    result = _analyse(analyzer, ScenarioSpec.leak(0.3, 25.0), sensors)
    assert result.label is LeakKind.SMALL_LEAK
    assert result.primary_sensor_id == "B"


@pytest.mark.parametrize("noise", list(NoiseSource))
def test_background_noise_is_false_alarm(
    analyzer: LeakAnalyzer, sensors: list[SensorPlacement], noise: NoiseSource
) -> None:
    spec = ScenarioSpec(kind=LeakKind.BACKGROUND_NOISE, intensity=0.6, source_position_m=10.0, noise_source=noise)
    result = _analyse(analyzer, spec, sensors)
    assert result.label is LeakKind.BACKGROUND_NOISE
    assert result.is_false_alarm
    assert not result.is_leak
    assert result.severity is Severity.NONE
    assert result.estimated_leak_position_m is None


def test_no_leak(analyzer: LeakAnalyzer, sensors: list[SensorPlacement]) -> None:
    result = _analyse(analyzer, ScenarioSpec(kind=LeakKind.NO_LEAK), sensors)
    assert result.label is LeakKind.NO_LEAK
    assert result.primary_sensor_id is None


def test_faulty_sensor_flagged_not_leak(analyzer: LeakAnalyzer, sensors: list[SensorPlacement]) -> None:
    spec = ScenarioSpec(kind=LeakKind.NO_LEAK, faulty_sensor_id="A", fault_kind=FaultKind.SPIKES)
    result = _analyse(analyzer, spec, sensors)
    assert result.label is LeakKind.NO_LEAK
    assert [f.fault_kind for f in result.sensor_faults] == [FaultKind.SPIKES]
    assert "fault" in result.summary


def test_all_sensors_faulty(analyzer: LeakAnalyzer) -> None:
    only = [SensorPlacement(sensor_id="A", position_m=0.0)]
    spec = ScenarioSpec(kind=LeakKind.NO_LEAK, faulty_sensor_id="A", fault_kind=FaultKind.FLAT_LINE)
    result = _analyse(analyzer, spec, only)
    assert result.label is None
    assert result.confidence == 0.0


def test_result_serialises_to_json(analyzer: LeakAnalyzer, sensors: list[SensorPlacement]) -> None:
    data = _analyse(analyzer, ScenarioSpec.leak(0.6, 15.0), sensors).model_dump(mode="json")
    assert set(data["class_probabilities"]) == {k.value for k in LeakKind}


def test_load_default_trains_and_caches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = model_trainer.ModelTrainer.__init__

    def small(self, n_events=200, n_estimators=20, seed=1, **kwargs):  # type: ignore[no-untyped-def]
        original(self, n_events=200, n_estimators=20, seed=1, **kwargs)

    monkeypatch.setattr(model_trainer.ModelTrainer, "__init__", small)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = tmp_path / "m.joblib"
    analyzer = LeakAnalyzer.load_default(path)
    assert path.exists()
    assert analyzer.model_info() is not None
    assert LeakAnalyzer.load_default(path).model_info() == analyzer.model_info()


def test_load_default_retrains_outdated_model(
    trained_classifier: LeakClassifier, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "old.joblib"
    trained_classifier.save(path)
    monkeypatch.setattr(LeakClassifier, "FORMAT_VERSION", LeakClassifier.FORMAT_VERSION + 1)
    original = model_trainer.ModelTrainer.__init__

    def small(self, n_events=80, n_estimators=10, seed=2, **kwargs):  # type: ignore[no-untyped-def]
        original(self, n_events=80, n_estimators=10, seed=2, **kwargs)

    monkeypatch.setattr(model_trainer.ModelTrainer, "__init__", small)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    analyzer = LeakAnalyzer.load_default(path)
    assert analyzer.model_info() is not None
    assert analyzer.model_info().seed == 2  # type: ignore[union-attr]
    assert LeakClassifier.load(path).info == analyzer.model_info()


@pytest.mark.parametrize("seed", range(4))
def test_running_water_under_building_noise_on_upvc_is_false_alarm(
    analyzer: LeakAnalyzer, sensors: list[SensorPlacement], seed: int
) -> None:
    spec = ScenarioSpec(
        kind=LeakKind.BACKGROUND_NOISE,
        intensity=0.8,
        source_position_m=12.0,
        noise_source=NoiseSource.RUNNING_WATER,
        building_noise=tuple(BuildingNoise),
    )
    event = WaveformSynthesizer(seed=seed, attenuation_per_m=0.09).synthesize(spec, sensors, "evt", "pipe-1")
    result = analyzer.analyze(event, include_summary=False)
    assert result.label is LeakKind.BACKGROUND_NOISE
    assert not result.is_leak


@pytest.mark.parametrize("intensity", [0.3, 0.8])
def test_leak_under_building_noise_on_upvc_still_found(
    analyzer: LeakAnalyzer, sensors: list[SensorPlacement], intensity: float
) -> None:
    spec = ScenarioSpec.leak(intensity, 8.0, building_noise=tuple(BuildingNoise))
    event = WaveformSynthesizer(seed=31, attenuation_per_m=0.09).synthesize(spec, sensors, "evt", "pipe-1")
    result = analyzer.analyze(event, include_summary=False)
    assert result.label is spec.kind
    assert result.primary_sensor_id == "A"


def test_analyse_uploaded_leak_recording(analyzer: LeakAnalyzer) -> None:
    clip = WavLoader().load(simulated_wav(ScenarioSpec.leak(0.9, 3.0), seed=12))
    result = analyzer.analyze_recording(clip, sensor_id="S7", pipe_id="riser")
    assert result.label is LeakKind.LARGE_LEAK
    assert result.primary_sensor_id == "S7"
    assert result.secondary_sensor_id is None
    assert result.estimated_leak_position_m is None
    assert result.summary == ""


def test_silent_recording_is_a_fault(analyzer: LeakAnalyzer) -> None:
    clip = WavLoader().load(encode(np.zeros(8000, dtype=np.int16), 8000))
    result = analyzer.analyze_recording(clip, include_summary=True)
    assert result.label is None
    assert result.sensor_faults[0].fault_kind is FaultKind.FLAT_LINE
    assert "fault" in result.summary


def test_full_scale_upload_is_still_judged(analyzer: LeakAnalyzer) -> None:
    clip = WavLoader().load(simulated_wav(ScenarioSpec.leak(0.9, 3.0), seed=12))
    loud = clip.samples / np.max(np.abs(clip.samples))  # normalised in an audio editor: peaks touch 1.0
    quiet = clip.samples * 10 ** (-62 / 20) / np.sqrt(np.mean(clip.samples**2))  # a quiet phone recording
    for samples in (loud, quiet):
        result = analyzer.analyze_recording(dataclasses.replace(clip, samples=samples))
        assert result.label is not None
        assert result.sensor_faults == []


def test_corrupt_model_file_is_retrained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = model_trainer.ModelTrainer.__init__

    def small(self, n_events=80, n_estimators=10, seed=4, **kwargs):  # type: ignore[no-untyped-def]
        original(self, n_events=80, n_estimators=10, seed=4, **kwargs)

    monkeypatch.setattr(model_trainer.ModelTrainer, "__init__", small)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = tmp_path / "half-written.joblib"
    path.write_bytes(b"\x80\x04truncated")
    analyzer = LeakAnalyzer.load_default(path)
    assert analyzer.model_info() is not None
    assert LeakClassifier.load(path).info == analyzer.model_info()
    assert not path.with_name(f"{path.name}.partial").exists()


def test_retrain_swaps_and_saves_model(
    trained_classifier: LeakClassifier, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = model_trainer.ModelTrainer.__init__

    def small(self, n_events=80, n_estimators=10, seed=3, **kwargs):  # type: ignore[no-untyped-def]
        original(self, n_events=80, n_estimators=10, seed=3, **kwargs)

    monkeypatch.setattr(model_trainer.ModelTrainer, "__init__", small)
    path = tmp_path / "model.joblib"
    analyzer = LeakAnalyzer(trained_classifier, TemplateSummaryGenerator(), model_path=path)
    store = RecordingStore(tmp_path / "recs")
    store.save(WavLoader().load(simulated_wav(ScenarioSpec.leak(0.4, 2.0))), LeakKind.SMALL_LEAK)
    report = analyzer.retrain(store.load_all(), n_events=80)
    assert report.info.n_real_recordings == 1
    assert analyzer.model_info() == report.info
    assert LeakClassifier.load(path).info == report.info
