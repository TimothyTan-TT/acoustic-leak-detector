from enum import StrEnum


class EventType(StrEnum):
    """What the simulator injects into the pipe network."""

    LEAK = "leak"
    FAN = "fan"
    TAPPING = "tapping"
    RUNNING_WATER = "running_water"
    SENSOR_FAULT = "sensor_fault"
    THUNDERSTORM = "thunderstorm"
    LIGHTNING = "lightning"
    EARTHQUAKE = "earthquake"
    PUMP_FAILURE = "pump_failure"

    @property
    def is_noise(self) -> bool:
        """True for background sounds that should be judged a false alarm."""
        return self in (EventType.FAN, EventType.TAPPING, EventType.RUNNING_WATER) or self.is_extreme

    @property
    def is_extreme(self) -> bool:
        """Loud weather or ground shaking that every sensor in the building hears at once."""
        return self in (EventType.THUNDERSTORM, EventType.LIGHTNING, EventType.EARTHQUAKE)
