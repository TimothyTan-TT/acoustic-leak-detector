from pydantic import BaseModel

from leak_detector.domain.tap_state import TapState


class TapView(BaseModel):
    tap_id: str
    label: str
    pipe_id: str
    position_fraction: float
    state: TapState
