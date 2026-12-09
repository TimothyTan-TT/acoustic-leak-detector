from dataclasses import dataclass


@dataclass
class TapFlow:
    """Mutable simulated state of one tap: whether it is running and how much it draws (litres per minute)."""

    open: bool = False
    flow_lpm: float = 0.0
