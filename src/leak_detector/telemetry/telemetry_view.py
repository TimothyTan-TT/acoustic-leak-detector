from pydantic import BaseModel, ConfigDict

from leak_detector.telemetry.day_type import DayType
from leak_detector.telemetry.demand_settings import DemandSettings
from leak_detector.telemetry.flow_sample import FlowSample
from leak_detector.telemetry.night_flow_report import NightFlowReport
from leak_detector.telemetry.sensor_reading import SensorReading
from leak_detector.telemetry.tap_reading import TapReading


class TelemetryView(BaseModel):
    """Live feed for the dashboard: per-sensor readings and the recent flow history."""

    model_config = ConfigDict(frozen=True)

    readings: list[SensorReading]
    flow: list[FlowSample]
    demo_minutes_per_second: float
    clock_minute_of_day: int
    day_type: DayType
    """Whether the building clock is on a weekday or the weekend."""
    night_flow: NightFlowReport
    tap_lpm: float
    """Flow through one tap the operator turned on."""
    taps: list[TapReading]
    """What each tap on the map is drawing this building minute."""
    demand: DemandSettings
    demand_by_hour: list[float]
    """Average metered use (L/min) for each hour of the day with the current settings."""
