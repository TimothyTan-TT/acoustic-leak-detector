"""Non-leak sounds that can trigger a false alarm."""

from enum import StrEnum


class NoiseSource(StrEnum):
    """Kind of background noise heard by the sensors."""

    FAN = "fan"
    TAPPING = "tapping"
    RUNNING_WATER = "running_water"
    THUNDERSTORM = "thunderstorm"
    LIGHTNING = "lightning"
    EARTHQUAKE = "earthquake"

    @property
    def is_structure_borne(self) -> bool:
        """Weather and ground shaking reach the whole building at once, through the structure rather than
        along the pipe, so every sensor hears them at almost the same moment and level."""
        return self in (NoiseSource.THUNDERSTORM, NoiseSource.LIGHTNING, NoiseSource.EARTHQUAKE)
