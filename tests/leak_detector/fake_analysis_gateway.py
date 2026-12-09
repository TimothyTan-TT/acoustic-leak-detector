import math
from collections.abc import Sequence

from leak_detector.analysis.acoustic_analysis import AcousticAnalysis
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.analysis.pipe_sound import PipeSound
from leak_detector.analysis.sensor_fault_report import SensorFaultReport
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_plan import ScenarioPlan


class FakeAnalysisGateway:
    """Test double that 'analyses' perfectly: it echoes the ground truth."""

    def __init__(self) -> None:
        self.summary_calls = 0
        self.listen_calls: list[ScenarioPlan] = []
        self.record_calls: list[tuple[str, tuple[ScenarioPlan, ...], int]] = []

    def analyse(self, event_id: str, plan: ScenarioPlan, run: PipeRun) -> AcousticAnalysis:
        position = run.position_of(plan.location)
        near_start = position <= run.length_m / 2
        primary, secondary = (
            (run.start_sensor_id, run.end_sensor_id) if near_start else (run.end_sensor_id, run.start_sensor_id)
        )
        faults = []
        if plan.faulty_sensor_id is not None and plan.fault_kind is not None:
            faults.append(SensorFaultReport(sensor_id=plan.faulty_sensor_id, fault_kind=plan.fault_kind, detail="fake"))
        is_leak = plan.event_type is EventType.LEAK
        return AcousticAnalysis(
            label="large_leak" if is_leak else "background_noise",
            is_leak=is_leak,
            is_false_alarm=plan.event_type.is_noise,
            confidence=0.9,
            class_probabilities={"large_leak": 0.9 if is_leak else 0.1, "background_noise": 0.1 if is_leak else 0.9},
            intensity=plan.intensity,
            severity="high" if is_leak else "none",
            primary_sensor_id=primary,
            secondary_sensor_id=secondary,
            estimated_location=run.location_at(position + 0.5),
            sensor_faults=faults,
            sample_rate_hz=8000,
            waveforms={primary: [0.0, 0.1, -0.1], secondary: [0.0, 0.05, -0.05]},
            spectra={primary: [-60.0] * 6, secondary: [-62.0] * 6},
            loudness_alarm=is_leak or bool(plan.background),
            loudest_level_dbfs=-30.0 if is_leak else -45.0,
        )

    def listen(self, plan: ScenarioPlan, run: PipeRun, duration_s: float) -> PipeSound:
        # A tone, louder at the sensor nearer the leak and louder for a bigger leak.
        self.listen_calls.append(plan)
        n = round(duration_s * 8000)
        near_start = run.position_of(plan.location) <= run.length_m / 2
        loud, quiet = 0.1 + 0.4 * plan.intensity, 0.05 + 0.2 * plan.intensity
        start_level, end_level = (loud, quiet) if near_start else (quiet, loud)
        tone = [math.sin(2 * math.pi * 1000 * i / 8000) for i in range(n)]
        return PipeSound(
            sample_rate_hz=8000,
            sensor_ids=(run.start_sensor_id, run.end_sensor_id),
            channels=([start_level * v for v in tone], [end_level * v for v in tone]),
        )

    def record(self, run: PipeRun, material: PipeMaterial, plans: Sequence[ScenarioPlan], seed: int) -> PipeSound:
        # One second: a faint hum when quiet, louder with every sound source; the seed sets the phase.
        self.record_calls.append((run.pipes[0].pipe_id, tuple(plans), seed))
        level = 0.01 + 0.2 * len(plans)
        wave = [level * math.sin(2 * math.pi * 500 * i / 8000 + seed % 7) for i in range(8000)]
        return PipeSound(
            sample_rate_hz=8000, sensor_ids=(run.start_sensor_id, run.end_sensor_id), channels=(wave, wave)
        )

    def summarise(self, event_id: str) -> EventSummary:
        self.summary_calls += 1
        return EventSummary(event_id=event_id, summary="All good.", source="template")

    def describe_model(self) -> ModelDescription:
        return ModelDescription(
            model_type="fake", validation_accuracy=1.0, n_training_samples=0, class_names=["large_leak"]
        )
