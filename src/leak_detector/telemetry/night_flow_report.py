from typing import Literal

from pydantic import BaseModel, ConfigDict

NightFlowState = Literal["waiting", "in_progress", "clear", "leak_suspected"]


class NightFlowReport(BaseModel):
    """Result of the night-flow check: does supply flow ever drop to (almost) zero while the building sleeps?"""

    model_config = ConfigDict(frozen=True)

    state: NightFlowState
    window: str
    threshold_lpm: float
    minimum_lpm: float | None
    """Lowest supply flow seen in the window so far (or in the last finished window)."""
    message: str
