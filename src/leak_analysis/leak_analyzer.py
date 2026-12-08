"""Entry point that turns a sensor event into an analysis result."""

import logging
import os
from pathlib import Path

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.sensor_event import SensorEvent
from leak_analysis.domain.severity import Severity
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.localisation.leak_localiser import LeakLocaliser
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.model.model_info import ModelInfo
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.summary.claude_summary_generator import ClaudeSummaryGenerator
from leak_analysis.summary.summary_generator import SummaryGenerator
from leak_analysis.summary.template_summary_generator import TemplateSummaryGenerator

logger = logging.getLogger(__name__)


class LeakAnalyzer:
    """Runs fault checks, classification, localisation and summarisation."""

    MODEL_PATH_ENV = "LEAK_ANALYSIS_MODEL_PATH"
    DEFAULT_MODEL_PATH = Path.home() / ".cache" / "leak_analysis" / "model.joblib"

    def __init__(
        self,
        classifier: LeakClassifier,
        summary_generator: SummaryGenerator,
        feature_builder: EventFeatureBuilder | None = None,
        fault_detector: SensorFaultDetector | None = None,
        localiser: LeakLocaliser | None = None,
    ) -> None:
        self._classifier = classifier
        self._summary_generator = summary_generator
        self._feature_builder = feature_builder or EventFeatureBuilder()
        self._fault_detector = fault_detector or SensorFaultDetector()
        self._localiser = localiser or LeakLocaliser()

    @classmethod
    def load_default(cls, model_path: Path | None = None) -> "LeakAnalyzer":
        """Load the saved model, training and saving one first if none exists.

        Summaries come from Claude when Anthropic credentials are configured
        (``ANTHROPIC_API_KEY``), and from a template otherwise.
        """
        path = model_path or Path(os.environ.get(cls.MODEL_PATH_ENV, cls.DEFAULT_MODEL_PATH))
        classifier = cls._load_compatible(path)
        if classifier is None:
            logger.info("No up-to-date model at %s; training a new one", path)
            classifier, _ = ModelTrainer().train()
            classifier.save(path)
        template = TemplateSummaryGenerator()
        generator: SummaryGenerator = (
            ClaudeSummaryGenerator(fallback=template) if os.environ.get("ANTHROPIC_API_KEY") else template
        )
        return cls(classifier, generator)

    @staticmethod
    def _load_compatible(path: Path) -> LeakClassifier | None:
        if not path.exists():
            return None
        try:
            return LeakClassifier.load(path)
        except ValueError as error:
            logger.warning("Ignoring saved model: %s", error)
            return None

    def model_info(self) -> ModelInfo | None:
        """Facts about the classifier, for display on the dashboard."""
        return self._classifier.info

    def analyze(self, event: SensorEvent, include_summary: bool = True) -> AnalysisResult:
        """Analyse one event. Set ``include_summary`` to False to skip the summary."""
        faults = self._fault_detector.detect_all(event.readings)
        faulty_ids = {fault.sensor_id for fault in faults}
        healthy = [r for r in event.readings if r.sensor_id not in faulty_ids]
        if not healthy:
            result = AnalysisResult(
                event_id=event.event_id,
                pipe_id=event.pipe_id,
                label=None,
                is_leak=False,
                is_false_alarm=False,
                confidence=0.0,
                class_probabilities=dict.fromkeys(LeakKind, 0.0),
                intensity=0.0,
                severity=Severity.NONE,
                primary_sensor_id=None,
                secondary_sensor_id=None,
                estimated_leak_position_m=None,
                sensor_faults=faults,
            )
        else:
            prediction = self._classifier.predict(self._feature_builder.build(healthy))
            located = prediction.label is not LeakKind.NO_LEAK
            ranked = self._localiser.rank_by_proximity(healthy)
            primary = ranked[0]
            secondary = ranked[1] if len(ranked) > 1 else None
            position: float | None = None
            if located and secondary is not None:
                # Time delay is more reliable than loudness, which depends on how
                # well each sensor is coupled to the pipe; use it to order the pair.
                position = self._localiser.estimate_position(primary, secondary)
                if position is not None and abs(secondary.position_m - position) < abs(primary.position_m - position):
                    primary, secondary = secondary, primary
            result = AnalysisResult(
                event_id=event.event_id,
                pipe_id=event.pipe_id,
                label=prediction.label,
                is_leak=prediction.label.is_leak,
                is_false_alarm=not prediction.label.is_leak,
                confidence=prediction.confidence,
                class_probabilities=prediction.probabilities,
                intensity=prediction.intensity,
                severity=self._severity(prediction.label, prediction.intensity),
                primary_sensor_id=primary.sensor_id if located else None,
                secondary_sensor_id=secondary.sensor_id if located and secondary else None,
                estimated_leak_position_m=position if prediction.label.is_leak else None,
                sensor_faults=faults,
            )
        return self.summarize(result) if include_summary else result

    def summarize(self, result: AnalysisResult) -> AnalysisResult:
        """Return ``result`` with its summary filled in."""
        summary = self._summary_generator.summarize(result)
        return result.model_copy(update={"summary": summary.text, "summary_source": summary.source})

    @staticmethod
    def _severity(label: LeakKind, intensity: float) -> Severity:
        if not label.is_leak:
            return Severity.NONE
        if intensity < 0.35:
            return Severity.LOW
        if intensity < 0.7:
            return Severity.MEDIUM
        return Severity.HIGH
