from pathlib import Path

import pytest

from leak_analysis.domain.analysis_result import AnalysisResult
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
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer
from leak_analysis.summary.template_summary_generator import TemplateSummaryGenerator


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

    def small(self, n_events=200, n_estimators=20, seed=1):  # type: ignore[no-untyped-def]
        original(self, n_events=200, n_estimators=20, seed=1)

    monkeypatch.setattr(model_trainer.ModelTrainer, "__init__", small)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = tmp_path / "m.joblib"
    analyzer = LeakAnalyzer.load_default(path)
    assert path.exists()
    assert analyzer.model_info() is not None
    assert LeakAnalyzer.load_default(path).model_info() == analyzer.model_info()
