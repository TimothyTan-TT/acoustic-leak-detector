"""Non-leak sounds that can trigger a false alarm."""

from enum import StrEnum


class NoiseSource(StrEnum):
    """Kind of background noise heard by the sensors."""

    FAN = "fan"
    TAPPING = "tapping"
    RUNNING_WATER = "running_water"
