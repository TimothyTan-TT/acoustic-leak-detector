from pydantic import BaseModel, ConfigDict, Field

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.simulation.background_noise import BackgroundNoise
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind
from leak_detector.simulation.pipe_material import PipeMaterial


class ScenarioPlan(BaseModel):
    """A fully resolved simulated event: the ground truth the analysis is scored against."""

    model_config = ConfigDict(frozen=True)

    event_type: EventType
    location: PipeLocation
    intensity: float = Field(ge=0.0, le=1.0)
    faulty_sensor_id: str | None = None
    fault_kind: FaultKind | None = None
    material: PipeMaterial = PipeMaterial.COPPER
    background: tuple[BackgroundNoise, ...] = ()
