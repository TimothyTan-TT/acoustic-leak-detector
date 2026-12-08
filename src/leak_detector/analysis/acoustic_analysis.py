from pydantic import BaseModel, ConfigDict, Field

from leak_detector.analysis.sensor_fault_report import SensorFaultReport
from leak_detector.domain.pipe_location import PipeLocation


class AcousticAnalysis(BaseModel):
    """What the AI analysis concluded about one event, mapped onto the building network."""

    model_config = ConfigDict(frozen=True)

    label: str | None
    is_leak: bool
    is_false_alarm: bool
    confidence: float = Field(ge=0.0, le=1.0)
    class_probabilities: dict[str, float]
    intensity: float = Field(ge=0.0, le=1.0)
    severity: str
    primary_sensor_id: str | None
    secondary_sensor_id: str | None
    estimated_location: PipeLocation | None
    sensor_faults: list[SensorFaultReport]
    sample_rate_hz: int
    waveforms: dict[str, list[float]]
    spectra: dict[str, list[float]]
    loudness_alarm: bool
    loudest_level_dbfs: float
