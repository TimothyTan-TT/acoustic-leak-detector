from pydantic import BaseModel, ConfigDict


class SensorFaultReport(BaseModel):
    """A sensor whose signal looks broken rather than like a pipe sound."""

    model_config = ConfigDict(frozen=True)

    sensor_id: str
    fault_kind: str
    detail: str
