from datetime import datetime

from pydantic import BaseModel, ConfigDict

from leak_detector.domain.pipe_location import PipeLocation


class ActiveLeak(BaseModel):
    """A simulated leak that keeps losing water until someone repairs it."""

    model_config = ConfigDict(frozen=True)

    leak_id: str
    location: PipeLocation
    flow_lpm: float
    started_at: datetime
    work_order: str | None
    tap_id: str | None = None
    """The tap that is leaking, for a leak at a tap rather than along the pipe."""
    cause: str | None = None
    """What started it when it was not simulated on its own, e.g. an earthquake."""
    water_lost_l: float = 0.0
    """Water lost since the totals were last reset."""
    minutes_running: float = 0.0
    """Building minutes since the leak started."""
    flowing: bool = True
    """False while its pipe has no water supply (every pump feeding it has failed): it loses nothing then."""
