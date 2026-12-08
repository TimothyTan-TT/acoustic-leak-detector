from pydantic import BaseModel

from leak_detector.domain.sensor_kind import SensorKind
from leak_detector.domain.sensor_status import SensorStatus


class SensorView(BaseModel):
    sensor_id: str
    label: str
    x: float
    y: float
    status: SensorStatus
    kind: SensorKind = SensorKind.SENSOR
    standby: bool = False
    failed: bool = False
