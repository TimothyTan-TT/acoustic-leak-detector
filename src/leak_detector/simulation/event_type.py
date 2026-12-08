from enum import StrEnum


class EventType(StrEnum):
    """What the simulator injects into the pipe network."""

    LEAK = "leak"
    FAN = "fan"
    TAPPING = "tapping"
    RUNNING_WATER = "running_water"
    SENSOR_FAULT = "sensor_fault"

    @property
    def is_noise(self) -> bool:
        """True for background sounds that should be judged a false alarm."""
        return self in (EventType.FAN, EventType.TAPPING, EventType.RUNNING_WATER)
