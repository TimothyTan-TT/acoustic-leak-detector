from typing import Literal

from pydantic import BaseModel, ConfigDict

from leak_detector.domain.sensor_status import SensorStatus

SensorHealth = Literal["good", "low battery", "weak signal", "offline", "fault", "flat battery"]


class SensorReading(BaseModel):
    """Latest simulated reading and health of one sensor, as the live feed shows it."""

    model_config = ConfigDict(frozen=True)

    sensor_id: str
    label: str
    status: SensorStatus
    leak_band_db: float | None
    """Sound level in the 500 Hz to 2 kHz leak band. None when the sensor is not listening."""
    baseline_db: float
    leak_probability: float | None
    battery_pct: float
    signal_dbm: float
    last_heard_s: float
    health: SensorHealth
    health_manual: bool = False
    """True when the operator set this sensor's battery or signal by hand."""
