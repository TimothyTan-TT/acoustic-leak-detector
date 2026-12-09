from pydantic import BaseModel

from leak_detector.domain.sensor_kind import SensorKind
from leak_detector.domain.sensor_status import SensorStatus


class SensorView(BaseModel):
    """A sensor or pump as the API shows it, with its live status and pump state."""

    sensor_id: str
    label: str
    x: float
    y: float
    status: SensorStatus
    kind: SensorKind = SensorKind.SENSOR
    standby: bool = False
    failed: bool = False
    flat_battery: bool = False
    """The battery is at 0%: the sensor hears nothing and sends nothing."""
