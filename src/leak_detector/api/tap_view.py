from pydantic import BaseModel

from leak_detector.domain.tap_state import TapState


class TapView(BaseModel):
    """A tap as the API shows it: where it is and whether it is forced on, off or automatic."""

    tap_id: str
    label: str
    pipe_id: str
    position_fraction: float
    state: TapState
