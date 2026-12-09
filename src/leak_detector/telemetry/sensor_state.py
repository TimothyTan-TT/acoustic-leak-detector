from dataclasses import dataclass
from datetime import datetime


@dataclass
class SensorState:
    """Mutable simulated state of one sensor in the live feed: battery, radio signal and when it last reported."""

    battery_pct: float
    signal_dbm: float
    last_heard: datetime
