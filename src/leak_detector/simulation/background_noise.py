from enum import StrEnum


class BackgroundNoise(StrEnum):
    """Building noise heard by every sensor, on top of the simulated event."""

    PUMP = "pump"
    TRAFFIC = "traffic"
    AIRCON = "aircon"
