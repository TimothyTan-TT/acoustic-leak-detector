from pydantic import BaseModel, ConfigDict

from leak_detector.domain.sensor_status import SensorStatus


class SensorStatusUpdate(BaseModel):
    """Operator request to take a sensor offline, bring it back, or clear a fault."""

    model_config = ConfigDict(extra="forbid")

    status: SensorStatus
