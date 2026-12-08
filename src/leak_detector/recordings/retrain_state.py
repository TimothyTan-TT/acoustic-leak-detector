from enum import StrEnum


class RetrainState(StrEnum):
    """Where a retraining run is."""

    IDLE = "idle"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
