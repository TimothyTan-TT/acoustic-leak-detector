from pydantic import BaseModel, ConfigDict, Field

from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.simulation.background_noise import BackgroundNoise
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind


class SimulationRequest(BaseModel):
    """Operator settings for a simulated event. Any field left empty is chosen at random."""

    model_config = ConfigDict(extra="forbid")

    event_type: EventType | None = None
    pipe_id: str | None = None
    tap_id: str | None = None
    """Put the event at this tap (its pipe and position). Overrides pipe_id and position_fraction."""
    position_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    faulty_sensor_id: str | None = None
    pump_id: str | None = None
    """For a pump failure: the pump that breaks. None breaks the pump that is running."""
    fault_kind: FaultKind | None = None
    material: PipeMaterial | None = None
    """Override the pipe's own material for this event. None uses the material the pipe is built from."""
    background: list[BackgroundNoise] = Field(default_factory=list, max_length=3)
