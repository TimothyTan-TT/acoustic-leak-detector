import threading
from collections import OrderedDict

from leak_analysis import (
    AnalysisResult,
    FaultKind,
    LeakAnalyzer,
    LeakKind,
    NoiseSource,
    ScenarioSpec,
    SensorEvent,
    SensorPlacement,
    WaveformSynthesizer,
)
from leak_detector.analysis.acoustic_analysis import AcousticAnalysis
from leak_detector.analysis.background_noise_mixer import BackgroundNoiseMixer
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.leak_sound import LeakSound
from leak_detector.analysis.loudness_alarm import LoudnessAlarm
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.analysis.octave_spectrum import OctaveSpectrum
from leak_detector.analysis.sensor_fault_report import SensorFaultReport
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind as DetectorFaultKind
from leak_detector.simulation.scenario_plan import ScenarioPlan


class LeakAnalysisGateway:
    """Adapter from the dashboard to the ``leak_analysis`` engine.

    Each event is played on the run's two end sensors (positions 0 and the run
    length), analysed without a summary so the dashboard can show the verdict at
    once, and kept briefly so the (slower) AI summary can be written on request.
    """

    CACHE_SIZE = 100
    WAVEFORM_WINDOW_S = 0.25
    WAVEFORM_POINTS = 500

    def __init__(
        self,
        analyzer: LeakAnalyzer,
        synthesizers: dict[PipeMaterial, WaveformSynthesizer],
        mixer: BackgroundNoiseMixer | None = None,
    ) -> None:
        if set(synthesizers) != set(PipeMaterial):
            raise ValueError("A synthesizer is needed for every pipe material")
        self._analyzer = analyzer
        self._synthesizers = synthesizers
        self._sample_rate_hz = synthesizers[PipeMaterial.COPPER].sample_rate_hz
        self._mixer = mixer or BackgroundNoiseMixer(self._sample_rate_hz)
        self._spectrum = OctaveSpectrum()
        self._alarm = LoudnessAlarm()
        self._results: OrderedDict[str, AnalysisResult] = OrderedDict()
        self._lock = threading.Lock()

    @classmethod
    def create_default(cls, seed: int | None = None) -> "LeakAnalysisGateway":
        """Load (or train on first use) the default model and a matching synthesizer."""
        return cls(LeakAnalyzer.load_default(), cls.synthesizers_for(seed))

    @staticmethod
    def synthesizers_for(seed: int | None = None) -> dict[PipeMaterial, WaveformSynthesizer]:
        """One synthesizer per pipe material, differing only in how fast sound fades."""
        return {
            material: WaveformSynthesizer(seed=seed, attenuation_per_m=material.attenuation_per_m)
            for material in PipeMaterial
        }

    def analyse(self, event_id: str, plan: ScenarioPlan, run: PipeRun) -> AcousticAnalysis:
        """Synthesise what the run's two end sensors hear for this plan, then classify and localise it.

        The result is cached so the event can be summarised later.
        """
        event = self._synthesise(event_id, plan, run)
        result = self._analyzer.analyze(event, include_summary=False)
        with self._lock:
            self._results[event_id] = result
            while len(self._results) > self.CACHE_SIZE:
                self._results.popitem(last=False)
        position = result.estimated_leak_position_m
        loudest = max(self._alarm.level_dbfs(r.samples) for r in event.readings)
        return AcousticAnalysis(
            label=None if result.label is None else str(result.label),
            is_leak=result.is_leak,
            is_false_alarm=result.is_false_alarm,
            confidence=result.confidence,
            class_probabilities={str(kind): p for kind, p in result.class_probabilities.items()},
            intensity=result.intensity,
            severity=str(result.severity),
            primary_sensor_id=result.primary_sensor_id,
            secondary_sensor_id=result.secondary_sensor_id,
            estimated_location=None if position is None else run.location_at(position),
            sensor_faults=[
                SensorFaultReport(sensor_id=f.sensor_id, fault_kind=str(f.fault_kind), detail=f.detail)
                for f in result.sensor_faults
            ],
            sample_rate_hz=self._sample_rate_hz,
            waveforms=self._waveforms(event),
            spectra={r.sensor_id: self._spectrum.levels(r.samples, r.sample_rate_hz) for r in event.readings},
            loudness_alarm=self._alarm.trips(loudest),
            loudest_level_dbfs=loudest,
        )

    def listen(self, plan: ScenarioPlan, run: PipeRun, duration_s: float) -> LeakSound:
        """What the run's two end sensors hear for this plan, at full sample rate, for ``duration_s`` seconds.

        The synthesizer makes short clips (one second by default), so several are joined end to end. Nothing is
        analysed or cached.
        """
        needed = max(1, round(duration_s * self._sample_rate_hz))
        start: list[float] = []
        end: list[float] = []
        while len(start) < needed:
            for reading in self._synthesise("listen", plan, run).readings:
                (start if reading.sensor_id == run.start_sensor_id else end).extend(reading.samples)
        return LeakSound(
            sample_rate_hz=self._sample_rate_hz,
            sensor_ids=(run.start_sensor_id, run.end_sensor_id),
            channels=(start[:needed], end[:needed]),
        )

    def summarise(self, event_id: str) -> EventSummary:
        """Plain-language summary of a cached event (Claude if configured, else a template).

        Raises KeyError when the event is no longer cached.
        """
        with self._lock:
            result = self._results.get(event_id)
        if result is None:
            raise KeyError(f"Event {event_id} is no longer cached for summarising")
        summarised = self._analyzer.summarize(result)
        return EventSummary(event_id=event_id, summary=summarised.summary, source=str(summarised.summary_source))

    def describe_model(self) -> ModelDescription:
        """Type, validation accuracy and classes of the classifier in use ("untrained" if none)."""
        info = self._analyzer.model_info()
        if info is None:
            return ModelDescription(
                model_type="untrained", validation_accuracy=None, n_training_samples=None, class_names=[]
            )
        return ModelDescription(
            model_type=info.model_type,
            validation_accuracy=info.validation_accuracy,
            n_training_samples=info.n_training_samples,
            class_names=info.class_names,
            n_real_recordings=info.n_real_recordings,
            real_validation_accuracy=info.real_validation_accuracy,
        )

    def _synthesise(self, event_id: str, plan: ScenarioPlan, run: PipeRun) -> SensorEvent:
        """What the run's two end sensors hear for this plan, with any building noise mixed in."""
        sensors = [
            SensorPlacement(sensor_id=run.start_sensor_id, position_m=0.0),
            SensorPlacement(sensor_id=run.end_sensor_id, position_m=run.length_m),
        ]
        spec = self._spec_for(plan, run.position_of(plan.location))
        event = self._synthesizers[plan.material].synthesize(
            spec, sensors, event_id=event_id, pipe_id=plan.location.pipe_id
        )
        if not plan.background:
            return event
        return event.model_copy(
            update={
                "readings": [
                    r
                    if self._is_dead(plan, r.sensor_id)
                    else r.model_copy(update={"samples": self._mixer.mix(r.samples, plan.background)})
                    for r in event.readings
                ]
            }
        )

    @staticmethod
    def _is_dead(plan: ScenarioPlan, sensor_id: str) -> bool:
        """A flat-lined or detached sensor hears nothing, building noise included."""
        return plan.faulty_sensor_id == sensor_id and plan.fault_kind in (
            DetectorFaultKind.FLAT_LINE,
            DetectorFaultKind.DETACHED,
        )

    @staticmethod
    def _spec_for(plan: ScenarioPlan, source_position_m: float) -> ScenarioSpec:
        """Translate the dashboard's plan into the analysis package's ScenarioSpec."""
        fault_kind = None if plan.fault_kind is None else FaultKind(plan.fault_kind.value)
        if plan.event_type is EventType.LEAK:
            return ScenarioSpec.leak(
                intensity=max(plan.intensity, 0.01),
                source_position_m=source_position_m,
                faulty_sensor_id=plan.faulty_sensor_id,
                fault_kind=fault_kind,
            )
        if plan.event_type.is_noise:
            return ScenarioSpec(
                kind=LeakKind.BACKGROUND_NOISE,
                intensity=plan.intensity,
                source_position_m=source_position_m,
                noise_source=NoiseSource(plan.event_type.value),
                faulty_sensor_id=plan.faulty_sensor_id,
                fault_kind=fault_kind,
            )
        return ScenarioSpec(kind=LeakKind.NO_LEAK, faulty_sensor_id=plan.faulty_sensor_id, fault_kind=fault_kind)

    def _waveforms(self, event: SensorEvent) -> dict[str, list[float]]:
        """A short, downsampled excerpt of each sensor's signal for the dashboard plot."""
        waveforms: dict[str, list[float]] = {}
        for reading in event.readings:
            window = reading.samples[: int(reading.sample_rate_hz * self.WAVEFORM_WINDOW_S)]
            step = max(1, len(window) // self.WAVEFORM_POINTS)
            waveforms[reading.sensor_id] = [round(v, 4) for v in window[::step]]
        return waveforms
