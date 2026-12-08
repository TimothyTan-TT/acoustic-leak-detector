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
    water_lost_l: float = 0.0
    """Water lost since the totals were last reset."""
    minutes_running: float = 0.0
    """Building minutes since the leak started."""
