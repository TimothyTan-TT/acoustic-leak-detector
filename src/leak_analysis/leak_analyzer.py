"""Entry point that turns a sensor event into an analysis result."""

import logging
import os
import threading
import uuid
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.sensor_event import SensorEvent
from leak_analysis.domain.sensor_fault import SensorFault
from leak_analysis.domain.sensor_reading import SensorReading
from leak_analysis.domain.severity import Severity
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.localisation.leak_localiser import LeakLocaliser
from leak_analysis.model.class_prediction import ClassPrediction
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.model.model_info import ModelInfo
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.model.training_report import TrainingReport
from leak_analysis.recordings.audio_clip import AudioClip
from leak_analysis.recordings.clip_segmenter import ClipSegmenter
from leak_analysis.recordings.recording_store import RecordingStore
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
        *,
        feature_builder: EventFeatureBuilder | None = None,
        fault_detector: SensorFaultDetector | None = None,
        localiser: LeakLocaliser | None = None,
        model_path: Path | None = None,
    ) -> None:
        self._classifier = classifier
        self._model_path = model_path
        self._lock = threading.Lock()
        self._segmenter = ClipSegmenter()
        self._summary_generator = summary_generator
        self._feature_builder = feature_builder or EventFeatureBuilder()
        self._fault_detector = fault_detector or SensorFaultDetector()
        self._recording_fault_detector = SensorFaultDetector.for_recordings()
        self._localiser = localiser or LeakLocaliser()

    @classmethod
    def load_default(cls, model_path: Path | None = None) -> "LeakAnalyzer":
        """Load the saved model, training and saving one first if none exists.

        A new model also learns from any labelled recordings in the default
        :class:`RecordingStore`. Summaries come from Claude when Anthropic credentials are configured
        (``ANTHROPIC_API_KEY``), and from a template otherwise.
        """
        path = model_path or Path(os.environ.get(cls.MODEL_PATH_ENV, cls.DEFAULT_MODEL_PATH))
        classifier = cls._load_compatible(path)
        if classifier is None:
            logger.info("No up-to-date model at %s; training a new one", path)
            classifier, _ = ModelTrainer(recordings=RecordingStore.default().load_all()).train()
            classifier.save(path)
        template = TemplateSummaryGenerator()
        generator: SummaryGenerator = (
            ClaudeSummaryGenerator(fallback=template) if os.environ.get("ANTHROPIC_API_KEY") else template
        )
        return cls(classifier, generator, model_path=path)

    @staticmethod
    def _load_compatible(path: Path) -> LeakClassifier | None:
        """Load a saved model, or None if the file is missing or unreadable (it is then retrained)."""
        if not path.exists():
            return None
        try:
            return LeakClassifier.load(path)
        except Exception as error:  # any unreadable model file is retrained, not fatal
            logger.warning("Ignoring saved model %s: %r", path, error)
            return None

    def model_info(self) -> ModelInfo | None:
        """Facts about the classifier, for display on the dashboard."""
        return self._current().info

    def retrain(
        self, recordings: Sequence[tuple[LabelledRecording, AudioClip]], n_events: int = 2000
    ) -> TrainingReport:
        """Retrain on simulated events plus ``recordings``, then switch to the new model.

        The new model is saved where this analyser's model was loaded from.
        Analyses keep using the old model until training finishes.
        """
        classifier, report = ModelTrainer(n_events=n_events, recordings=recordings).train()
        if self._model_path is not None:
            classifier.save(self._model_path)
        with self._lock:
            self._classifier = classifier
        return report

    def analyze_recording(
        self,
        clip: AudioClip,
        sensor_id: str = "recording",
        pipe_id: str = "recording",
        event_id: str | None = None,
        include_summary: bool = False,
    ) -> AnalysisResult:
        """Analyse one uploaded recording, treated as a single sensor.

        The recording is cut into 1 s slices like the training clips and the
        slices' class probabilities are averaged. With only one sensor there is
        no secondary sensor and no position estimate.
        """
        event_id = event_id or f"rec-{uuid.uuid4().hex[:12]}"
        all_slices = [
            SensorReading(
                sensor_id=sensor_id, position_m=0.0, sample_rate_hz=clip.sample_rate_hz, samples=part.tolist()
            )
            for part in self._segmenter.split(clip.samples, clip.sample_rate_hz)
        ]
        # Judge each 1 s slice on its own: a few clipped or silent moments should not void the whole file.
        faults = [self._recording_fault_detector.detect(part) for part in all_slices]
        slices = [part for part, fault in zip(all_slices, faults, strict=True) if fault is None]
        if not slices:
            first = next((fault for fault in faults if fault is not None), None)
            result = self._no_verdict(event_id, pipe_id, [first] if first is not None else [])
        else:
            features = np.vstack([self._feature_builder.build([part]) for part in slices])
            prediction = self._current().predict_average(features)
            result = self._verdict(
                event_id,
                pipe_id,
                prediction=prediction,
                primary_id=sensor_id,
                secondary_id=None,
                position=None,
                faults=[],
            )
        return self.summarize(result) if include_summary else result

    def analyze(self, event: SensorEvent, include_summary: bool = True) -> AnalysisResult:
        """Analyse one event. Set ``include_summary`` to False to skip the summary."""
        faults = self._fault_detector.detect_all(event.readings)
        faulty_ids = {fault.sensor_id for fault in faults}
        healthy = [r for r in event.readings if r.sensor_id not in faulty_ids]
        if not healthy:
            result = self._no_verdict(event.event_id, event.pipe_id, faults)
        else:
            prediction = self._current().predict(self._feature_builder.build(healthy))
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
            result = self._verdict(
                event.event_id,
                event.pipe_id,
                prediction=prediction,
                primary_id=primary.sensor_id,
                secondary_id=secondary.sensor_id if secondary else None,
                position=position,
                faults=faults,
            )
        return self.summarize(result) if include_summary else result

    def summarize(self, result: AnalysisResult) -> AnalysisResult:
        """Return ``result`` with its summary filled in."""
        summary = self._summary_generator.summarize(result)
        return result.model_copy(update={"summary": summary.text, "summary_source": summary.source})

    def _current(self) -> LeakClassifier:
        """The classifier in use, read under the lock because retraining can swap it."""
        with self._lock:
            return self._classifier

    @staticmethod
    def _no_verdict(event_id: str, pipe_id: str, faults: list[SensorFault]) -> AnalysisResult:
        """A result with no classification, for an event where every sensor is faulty."""
        return AnalysisResult(
            event_id=event_id,
            pipe_id=pipe_id,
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

    def _verdict(
        self,
        event_id: str,
        pipe_id: str,
        *,
        prediction: ClassPrediction,
        primary_id: str,
        secondary_id: str | None,
        position: float | None,
        faults: list[SensorFault],
    ) -> AnalysisResult:
        """Assemble the result from the classifier's prediction, the localised position and any faults."""
        located = prediction.label is not LeakKind.NO_LEAK
        return AnalysisResult(
            event_id=event_id,
            pipe_id=pipe_id,
            label=prediction.label,
            is_leak=prediction.label.is_leak,
            is_false_alarm=not prediction.label.is_leak,
            confidence=prediction.confidence,
            class_probabilities=prediction.probabilities,
            intensity=prediction.intensity,
            severity=self._severity(prediction.label, prediction.intensity),
            primary_sensor_id=primary_id if located else None,
            secondary_sensor_id=secondary_id if located else None,
            estimated_leak_position_m=position if prediction.label.is_leak else None,
            sensor_faults=faults,
        )

    @staticmethod
    def _severity(label: LeakKind, intensity: float) -> Severity:
        """Map a leak's intensity to low / medium / high severity; non-leaks have none."""
        if not label.is_leak:
            return Severity.NONE
        if intensity < 0.35:
            return Severity.LOW
        if intensity < 0.7:
            return Severity.MEDIUM
        return Severity.HIGH
