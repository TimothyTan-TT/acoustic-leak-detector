import pytest
from pydantic import ValidationError

from leak_analysis.domain.building_noise import BuildingNoise
from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec


@pytest.mark.parametrize(("intensity", "kind"), [(0.2, LeakKind.SMALL_LEAK), (0.8, LeakKind.LARGE_LEAK)])
def test_leak_picks_kind_from_intensity(intensity: float, kind: LeakKind) -> None:
    assert ScenarioSpec.leak(intensity, 5.0).kind is kind


def test_rejects_mismatched_leak_intensity() -> None:
    with pytest.raises(ValidationError):
        ScenarioSpec(kind=LeakKind.LARGE_LEAK, intensity=0.2, source_position_m=1.0)


def test_background_noise_needs_source() -> None:
    with pytest.raises(ValidationError):
        ScenarioSpec(kind=LeakKind.BACKGROUND_NOISE, intensity=0.5, source_position_m=1.0)
    spec = ScenarioSpec(
        kind=LeakKind.BACKGROUND_NOISE,
        intensity=0.5,
        source_position_m=1.0,
        noise_source=NoiseSource.FAN,
    )
    assert spec.noise_source is NoiseSource.FAN


def test_fault_fields_go_together() -> None:
    with pytest.raises(ValidationError):
        ScenarioSpec(kind=LeakKind.NO_LEAK, faulty_sensor_id="A")
    spec = ScenarioSpec(kind=LeakKind.NO_LEAK, faulty_sensor_id="A", fault_kind=FaultKind.SPIKES)
    assert spec.fault_kind is FaultKind.SPIKES


def test_building_noise_defaults_to_none_and_is_validated() -> None:
    assert ScenarioSpec(kind=LeakKind.NO_LEAK).building_noise == ()
    spec = ScenarioSpec.leak(0.3, 2.0, building_noise=(BuildingNoise.AIRCON,))
    assert spec.building_noise == (BuildingNoise.AIRCON,)
    with pytest.raises(ValidationError):
        ScenarioSpec(kind=LeakKind.NO_LEAK, building_noise_level=5.0)
