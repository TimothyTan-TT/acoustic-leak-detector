from pydantic import BaseModel, ConfigDict

from leak_detector.domain.tap_state import TapState


class TapStateUpdate(BaseModel):
    """Operator request to turn a tap on or off, or hand it back to the live feed (auto)."""

    model_config = ConfigDict(extra="forbid")

    state: TapState
