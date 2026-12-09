import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime

from leak_analysis import AnalysisResult, LeakAnalyzer
from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.recordings.audio_clip import AudioClip
from leak_analysis.recordings.recording_store import RecordingStore
from leak_analysis.recordings.wav_loader import WavLoader
from leak_detector.analysis.acoustic_analysis import AcousticAnalysis
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.loudness_alarm import LoudnessAlarm
from leak_detector.analysis.octave_spectrum import OctaveSpectrum
from leak_detector.analysis.sensor_fault_report import SensorFaultReport
from leak_detector.recordings.recording_analysis import RecordingAnalysis
from leak_detector.recordings.recording_label import RecordingLabel
from leak_detector.recordings.retrain_state import RetrainState
from leak_detector.recordings.retrain_status import RetrainStatus

BackgroundRunner = Callable[[Callable[[], None]], None]


class RecordingGateway:
    """Analyses uploaded WAV files, keeps labelled ones and retrains the AI on them.

    Retraining runs in the background; the analyser keeps using its current
    model until the new one is ready, then every analysis (simulated events
    included) switches to it.
    """

    CACHE_SIZE = 50
    WAVEFORM_WINDOW_S = 0.25
    WAVEFORM_POINTS = 500

    def __init__(
        self,
        analyzer: LeakAnalyzer,
        store: RecordingStore,
        *,
        loader: WavLoader | None = None,
        n_training_events: int = 2000,
        run_in_background: BackgroundRunner | None = None,
    ) -> None:
        self._analyzer = analyzer
        self._store = store
        self._loader = loader or WavLoader()
        self._n_training_events = n_training_events
        self._run = run_in_background or self._start_thread
        self._spectrum = OctaveSpectrum()
        self._alarm = LoudnessAlarm()
        self._results: OrderedDict[str, AnalysisResult] = OrderedDict()
        self._status = RetrainStatus(state=RetrainState.IDLE)
        self._lock = threading.Lock()

    def analyse(self, data: bytes, sensor_id: str = "recording", pipe_id: str = "unknown") -> RecordingAnalysis:
        """Analyse a WAV file; raises ``ValueError`` if it cannot be read."""
        clip = self._loader.load(data)
        result = self._analyzer.analyze_recording(clip, sensor_id=sensor_id, pipe_id=pipe_id)
        with self._lock:
            self._results[result.event_id] = result
            while len(self._results) > self.CACHE_SIZE:
                self._results.popitem(last=False)
        return RecordingAnalysis(
            event_id=result.event_id,
            sensor_id=sensor_id,
            pipe_id=pipe_id,
            duration_s=round(clip.duration_s, 2),
            original_sample_rate_hz=clip.original_sample_rate_hz,
            original_channels=clip.original_channels,
            warnings=list(clip.warnings),
            analysis=self._view(result, clip, sensor_id),
        )

    def summarise(self, event_id: str) -> EventSummary:
        """Write the AI summary for an analysed recording."""
        with self._lock:
            result = self._results.get(event_id)
        if result is None:
            raise KeyError(event_id)
        summarised = self._analyzer.summarize(result)
        return EventSummary(event_id=event_id, summary=summarised.summary, source=str(summarised.summary_source))

    def save(self, data: bytes, label: RecordingLabel) -> LabelledRecording:
        """Store a labelled recording for the next retraining run.

        Raises ``ValueError`` if every second of it looks like a sensor fault (silent or clipped): training
        skips those slices, so such a file would be stored but teach the AI nothing.
        """
        clip = self._loader.load(data)
        if self._analyzer.analyze_recording(clip).label is None:
            raise ValueError("every part of this recording is silent or clipped, so it cannot teach the AI anything")
        return self._store.save(
            clip,
            label.label,
            intensity=label.intensity,
            noise_source=label.noise_source,
            sensor_id=label.sensor_id,
            pipe_id=label.pipe_id,
            original_filename=label.filename,
            notes=label.notes,
        )

    def recordings(self) -> list[LabelledRecording]:
        """Every stored labelled recording, oldest first."""
        return self._store.list_recordings()

    def delete(self, recording_id: str) -> bool:
        """Remove a stored recording; return whether it existed."""
        try:
            return self._store.delete(recording_id)
        except KeyError:
            return False

    def status(self) -> RetrainStatus:
        """The latest retraining run."""
        with self._lock:
            return self._status

    def start_retraining(self) -> RetrainStatus:
        """Start retraining in the background; raises ``RuntimeError`` if one is running."""
        with self._lock:
            if self._status.state is RetrainState.RUNNING:
                raise RuntimeError("Retraining is already running")
            n_recordings = len(self._store.list_recordings())
            self._status = RetrainStatus(
                state=RetrainState.RUNNING,
                started_at=datetime.now(UTC),
                n_recordings=n_recordings,
                message=f"Training on simulated sound plus {n_recordings} recording(s)",
            )
            started = self._status
        self._run(self._retrain)
        return started

    def _retrain(self) -> None:
        """Background task: retrain on simulated sound plus every saved recording and record success or failure."""
        started = self.status()
        try:
            report = self._analyzer.retrain(self._store.load_all(), n_events=self._n_training_events)
        except Exception as error:
            final = started.model_copy(
                update={
                    "state": RetrainState.FAILED,
                    "finished_at": datetime.now(UTC),
                    "message": f"Retraining failed: {error}",
                }
            )
        else:
            final = started.model_copy(
                update={
                    "state": RetrainState.SUCCEEDED,
                    "finished_at": datetime.now(UTC),
                    "n_recordings": report.info.n_real_recordings,
                    "validation_accuracy": report.info.validation_accuracy,
                    "real_validation_accuracy": report.info.real_validation_accuracy,
                    "message": "The new model is in use",
                }
            )
        with self._lock:
            self._status = final

    @staticmethod
    def _start_thread(task: Callable[[], None]) -> None:
        """Run a task on a daemon thread (replaced in tests to run synchronously)."""
        threading.Thread(target=task, name="leak-retrain", daemon=True).start()

    def _view(self, result: AnalysisResult, clip: AudioClip, sensor_id: str) -> AcousticAnalysis:
        """Turn an analysis of a recording into the dashboard's AcousticAnalysis, with waveform and spectrum."""
        samples = clip.samples.tolist()
        window = samples[: int(clip.sample_rate_hz * self.WAVEFORM_WINDOW_S)]
        step = max(1, len(window) // self.WAVEFORM_POINTS)
        level = self._alarm.level_dbfs(samples)
        return AcousticAnalysis(
            label=None if result.label is None else str(result.label),
            is_leak=result.is_leak,
            is_false_alarm=result.is_false_alarm,
            confidence=result.confidence,
            class_probabilities={str(kind): p for kind, p in result.class_probabilities.items()},
            intensity=result.intensity,
            severity=str(result.severity),
            primary_sensor_id=result.primary_sensor_id,
            secondary_sensor_id=None,
            estimated_location=None,
            sensor_faults=[
                SensorFaultReport(sensor_id=f.sensor_id, fault_kind=str(f.fault_kind), detail=f.detail)
                for f in result.sensor_faults
            ],
            sample_rate_hz=clip.sample_rate_hz,
            waveforms={sensor_id: [round(v, 4) for v in window[::step]]},
            spectra={sensor_id: self._spectrum.levels(samples, clip.sample_rate_hz)},
            loudness_alarm=self._alarm.trips(level),
            loudest_level_dbfs=level,
        )
