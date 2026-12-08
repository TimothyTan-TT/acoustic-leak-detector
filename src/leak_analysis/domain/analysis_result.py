"""The analyser's verdict on one sensor event."""

from pydantic import BaseModel, ConfigDict, Field

from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.sensor_fault import SensorFault
from leak_analysis.domain.severity import Severity
from leak_analysis.domain.summary_source import SummarySource


class AnalysisResult(BaseModel):
    """Everything the dashboard needs to show for one event.

    ``label`` is ``None`` when every sensor in the event is faulty, so no
    acoustic verdict is possible. ``primary_sensor_id`` is the sensor closest
    to the source (red bulb) and ``secondary_sensor_id`` the next closest
    (yellow bulb).
    """

    model_config = ConfigDict(frozen=True)

    event_id: str
    pipe_id: str
    label: LeakKind | None
    is_leak: bool
    is_false_alarm: bool
    confidence: float = Field(ge=0.0, le=1.0)
    class_probabilities: dict[LeakKind, float]
    intensity: float = Field(ge=0.0, le=1.0)
    severity: Severity
    primary_sensor_id: str | None
    secondary_sensor_id: str | None
    estimated_leak_position_m: float | None
    sensor_faults: list[SensorFault]
    summary: str = ""
    summary_source: SummarySource = SummarySource.TEMPLATE
