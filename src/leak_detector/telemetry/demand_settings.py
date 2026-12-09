from types import MappingProxyType
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from leak_detector.telemetry.demand_preset import DemandPreset


class DemandSettings(BaseModel):
    """How much water the building uses over a day. Values are demo guesses for a residential block."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    preset: DemandPreset = DemandPreset.WEEKDAY
    usage_percent: float = Field(default=100.0, ge=10.0, le=300.0)
    """Overall level: 100 is a typical block, 50 half the residents home, 200 a crowded one."""
    morning_peak_hour: float = Field(default=7.0, ge=4.0, le=12.0)
    evening_peak_hour: float = Field(default=20.0, ge=15.0, le=23.5)
    peak_height: float = Field(default=1.0, ge=0.0, le=2.0)
    """How pronounced the morning and evening rushes are, relative to the daytime level."""

    PRESETS: ClassVar[MappingProxyType[DemandPreset, dict[str, float]]] = MappingProxyType(
        {
            # Showers before work and school, then dinner, washing and showers in the evening.
            DemandPreset.WEEKDAY: {
                "usage_percent": 100.0,
                "morning_peak_hour": 7.0,
                "evening_peak_hour": 20.0,
                "peak_height": 1.0,
            },
            # Later, flatter morning and busier daytime.
            DemandPreset.WEEKEND: {
                "usage_percent": 110.0,
                "morning_peak_hour": 9.5,
                "evening_peak_hour": 19.5,
                "peak_height": 0.75,
            },
            # Many residents away (school holidays, festive season).
            DemandPreset.QUIET: {
                "usage_percent": 50.0,
                "morning_peak_hour": 7.5,
                "evening_peak_hour": 20.0,
                "peak_height": 0.7,
            },
        }
    )

    @classmethod
    def of_preset(cls, preset: DemandPreset) -> "DemandSettings":
        """Settings for a named pattern (weekday, weekend, quiet); a custom preset keeps the defaults."""
        if preset is DemandPreset.CUSTOM:
            return cls(preset=preset)
        return cls(preset=preset, **cls.PRESETS[preset])
