"""Integration tests: the dashboard adapter driving the real analysis engine."""

import pytest

from leak_analysis import LeakAnalyzer
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.summary.template_summary_generator import TemplateSummaryGenerator
from leak_detector.analysis.leak_analysis_gateway import LeakAnalysisGateway
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.simulation.background_noise import BackgroundNoise
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind
from leak_detector.simulation.scenario_plan import ScenarioPlan


@pytest.fixture(scope="module")
def gateway() -> LeakAnalysisGateway:
    model, _ = ModelTrainer(n_events=600, n_estimators=60, seed=7).train()
    analyzer = LeakAnalyzer(model, TemplateSummaryGenerator())
    return LeakAnalysisGateway(analyzer, LeakAnalysisGateway.synthesizers_for(3))


def plan(event_type: EventType, offset_m: float = 4.0, intensity: float = 0.8, **fault: object) -> ScenarioPlan:
    return ScenarioPlan.model_validate(
        {
            "event_type": event_type,
            "location": PipeLocation(pipe_id="P-L2-E2", offset_m=offset_m),
            "intensity": intensity,
            **fault,
        }
    )


def test_leak_is_found_near_the_right_sensor(gateway: LeakAnalysisGateway, network: PipeNetwork) -> None:
    scenario = plan(EventType.LEAK)
    run = network.run_for(scenario.location)
    assert run is not None
    analysis = gateway.analyse("evt-1", scenario, run)
    assert analysis.is_leak
    assert (analysis.primary_sensor_id, analysis.secondary_sensor_id) == ("L2-E1", "L2-E2")
    assert analysis.estimated_location is not None
    assert analysis.estimated_location.pipe_id == "P-L2-E2"
    assert analysis.estimated_location.offset_m == pytest.approx(4.0, abs=2.0)
    assert set(analysis.waveforms) == {"L2-E1", "L2-E2"}
    summary = gateway.summarise("evt-1")
    assert summary.source == "template"
    assert summary.summary


def test_listening_gives_full_rate_sound_louder_at_the_nearer_sensor(
    gateway: LeakAnalysisGateway, network: PipeNetwork
) -> None:
    scenario = plan(EventType.LEAK, offset_m=1.0, intensity=0.6)  # 1 m from L2-E1
    run = network.run_for(scenario.location)
    assert run is not None
    sound = gateway.listen(scenario, run, duration_s=2.5)  # longer than one synthesised clip
    assert sound.sensor_ids == ("L2-E1", "L2-E2")
    assert sound.sample_rate_hz == 8000
    assert len(sound.channels[0]) == len(sound.channels[1]) == 20000
    near, far = (sum(v * v for v in channel) for channel in sound.channels)
    assert near > far
    assert all(-1.0 <= v <= 1.0 for v in sound.channels[0])


def test_recording_a_second_is_repeatable_and_louder_with_a_leak(
    gateway: LeakAnalysisGateway, network: PipeNetwork
) -> None:
    scenario = plan(EventType.LEAK, offset_m=1.0, intensity=0.6)
    run = network.run_for(scenario.location)
    assert run is not None
    quiet = gateway.record(run, PipeMaterial.COPPER, [], seed=42)
    assert gateway.record(run, PipeMaterial.COPPER, [], seed=42) == quiet
    assert gateway.record(run, PipeMaterial.COPPER, [], seed=43) != quiet
    leaking = gateway.record(run, PipeMaterial.COPPER, [scenario], seed=42)
    assert gateway.record(run, PipeMaterial.COPPER, [scenario], seed=42) == leaking
    assert len(leaking.channels[0]) == len(quiet.channels[0]) == 8000
    energy = [sum(v * v for v in sound.channels[0]) for sound in (quiet, leaking)]
    assert energy[1] > 10 * energy[0]
    fan = plan(EventType.FAN, offset_m=3.0, intensity=0.7)
    both = gateway.record(run, PipeMaterial.COPPER, [scenario, fan], seed=42)
    assert both != leaking
    assert all(-1.0 <= v <= 1.0 for v in both.channels[1])


def test_fan_is_a_false_alarm(gateway: LeakAnalysisGateway, network: PipeNetwork) -> None:
    scenario = plan(EventType.FAN, intensity=0.6)
    run = network.run_for(scenario.location)
    assert run is not None
    analysis = gateway.analyse("evt-2", scenario, run)
    assert analysis.is_false_alarm
    assert not analysis.is_leak


def test_sensor_fault_is_reported(gateway: LeakAnalysisGateway, network: PipeNetwork) -> None:
    scenario = plan(EventType.SENSOR_FAULT, intensity=0.0, faulty_sensor_id="L2-E2", fault_kind=FaultKind.FLAT_LINE)
    run = network.run_for(scenario.location)
    assert run is not None
    analysis = gateway.analyse("evt-3", scenario, run)
    assert [f.sensor_id for f in analysis.sensor_faults] == ["L2-E2"]
    assert not analysis.is_leak


def test_unknown_event_cannot_be_summarised(gateway: LeakAnalysisGateway) -> None:
    with pytest.raises(KeyError):
        gateway.summarise("missing")


def test_model_is_described(gateway: LeakAnalysisGateway) -> None:
    assert gateway.describe_model().model_type


def test_material_and_background_noise(gateway: LeakAnalysisGateway, network: PipeNetwork) -> None:
    quiet = plan(EventType.SENSOR_FAULT, intensity=0.0, faulty_sensor_id="L2-E2", fault_kind=FaultKind.DETACHED)
    noisy = quiet.model_copy(update={"background": (BackgroundNoise.PUMP, BackgroundNoise.TRAFFIC)})
    run = network.run_for(quiet.location)
    assert run is not None
    calm = gateway.analyse("evt-6", quiet, run)
    loud = gateway.analyse("evt-7", noisy, run)
    assert not calm.loudness_alarm
    assert loud.loudness_alarm
    assert loud.loudest_level_dbfs > calm.loudest_level_dbfs
    # The detached sensor hears nothing, building noise included, so it is still flagged.
    assert [f.sensor_id for f in loud.sensor_faults] == ["L2-E2"]
    assert set(loud.spectra) == {"L2-E1", "L2-E2"}
    assert len(loud.spectra["L2-E1"]) == 6


def test_plastic_pipe_is_quieter_far_away(gateway: LeakAnalysisGateway, network: PipeNetwork) -> None:
    copper = plan(EventType.LEAK, offset_m=1.0, intensity=0.9)
    plastic = copper.model_copy(update={"material": PipeMaterial.UPVC})
    run = network.run_for(copper.location)
    assert run is not None
    far = "L2-E2"
    a = gateway.analyse("evt-8", copper, run).spectra[far]
    b = gateway.analyse("evt-9", plastic, run).spectra[far]
    assert max(b[2:5]) < max(a[2:5])


def test_every_material_needs_a_synthesizer() -> None:
    with pytest.raises(ValueError, match="every pipe material"):
        LeakAnalysisGateway(LeakAnalyzer.__new__(LeakAnalyzer), {})
