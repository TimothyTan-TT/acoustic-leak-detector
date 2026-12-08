"""A fault found on one sensor."""

from pydantic import BaseModel, ConfigDict

from leak_analysis.domain.fault_kind import FaultKind


class SensorFault(BaseModel):
    """A sensor whose signal was excluded from the analysis."""

    model_config = ConfigDict(frozen=True)

    sensor_id: str
    fault_kind: FaultKind
    detail: str
