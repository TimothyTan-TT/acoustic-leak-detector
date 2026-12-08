from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tap:
    """A tap outlet on a pipe. Water drawn here flows through every pipe between it and the supply."""

    tap_id: str
    label: str
    pipe_id: str
    position_fraction: float
