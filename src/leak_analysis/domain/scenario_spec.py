"""Description of a simulated acoustic scenario."""

from typing import ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from leak_analysis.domain.building_noise import BuildingNoise
from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource


class ScenarioSpec(BaseModel):
    """What the simulator should make the sensors hear.

    ``intensity`` is the normalised strength of the source, from 0 to 1. Leaks
    with intensity up to ``SMALL_LEAK_MAX_INTENSITY`` are small and above it are
    large; use :meth:`leak` to pick the kind from the intensity.
    ``source_position_m`` is where the leak or noise source sits on the pipe run.
    ``building_noise`` adds steady plant or street noise to every sensor, scaled
    by ``building_noise_level`` (1.0 is a typical level).
    """

    model_config = ConfigDict(frozen=True)

    SMALL_LEAK_MAX_INTENSITY: ClassVar[float] = 0.5

    kind: LeakKind
    intensity: float = Field(default=0.0, ge=0.0, le=1.0)
    source_position_m: float | None = Field(default=None, ge=0.0)
    noise_source: NoiseSource | None = None
    faulty_sensor_id: str | None = None
    fault_kind: FaultKind | None = None
    building_noise: tuple[BuildingNoise, ...] = ()
    building_noise_level: float = Field(default=1.0, ge=0.0, le=3.0)

    @classmethod
    def leak(
        cls,
        intensity: float,
        source_position_m: float,
        faulty_sensor_id: str | None = None,
        fault_kind: FaultKind | None = None,
        building_noise: tuple[BuildingNoise, ...] = (),
    ) -> "ScenarioSpec":
        """Build a leak scenario whose size follows from its intensity."""
        kind = LeakKind.SMALL_LEAK if intensity <= cls.SMALL_LEAK_MAX_INTENSITY else LeakKind.LARGE_LEAK
        return cls(
            kind=kind,
            intensity=intensity,
            source_position_m=source_position_m,
            faulty_sensor_id=faulty_sensor_id,
            fault_kind=fault_kind,
            building_noise=building_noise,
        )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """Reject scenarios whose kind, intensity, source position, noise source and fault fields don't fit together."""
        if self.kind is LeakKind.SMALL_LEAK and not (0.0 < self.intensity <= self.SMALL_LEAK_MAX_INTENSITY):
            raise ValueError("small_leak needs 0 < intensity <= 0.5")
        if self.kind is LeakKind.LARGE_LEAK and self.intensity <= self.SMALL_LEAK_MAX_INTENSITY:
            raise ValueError("large_leak needs intensity > 0.5")
        if self.kind is not LeakKind.NO_LEAK and self.source_position_m is None:
            raise ValueError(f"{self.kind} needs source_position_m")
        if self.kind is LeakKind.BACKGROUND_NOISE and self.noise_source is None:
            raise ValueError("background_noise needs noise_source")
        if self.kind is not LeakKind.BACKGROUND_NOISE and self.noise_source is not None:
            raise ValueError("noise_source is only valid for background_noise")
        if (self.faulty_sensor_id is None) != (self.fault_kind is None):
            raise ValueError("faulty_sensor_id and fault_kind must be set together")
        return self
