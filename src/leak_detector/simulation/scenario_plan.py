from pydantic import BaseModel, ConfigDict, Field

from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.simulation.background_noise import BackgroundNoise
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind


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
    tap_id: str | None = None
    """The tap the event happens at, when it is at a tap rather than along the pipe."""
    pump_id: str | None = None
    """For a pump failure: the pump that broke."""
