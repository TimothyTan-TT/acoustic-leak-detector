from pydantic import BaseModel, ConfigDict

from leak_detector.telemetry.flow_sample import FlowSample
from leak_detector.telemetry.night_flow_report import NightFlowReport
from leak_detector.telemetry.sensor_reading import SensorReading


class TelemetryView(BaseModel):
    """Live feed for the dashboard: per-sensor readings and the recent flow history."""

    model_config = ConfigDict(frozen=True)

    readings: list[SensorReading]
    flow: list[FlowSample]
    demo_minutes_per_second: float
    clock_minute_of_day: int
    night_flow: NightFlowReport
    tap_lpm: float
    """Flow through one tap the operator turned on."""
