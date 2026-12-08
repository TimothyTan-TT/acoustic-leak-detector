"""Steady building noise heard on top of whatever happens on the pipe."""

from enum import StrEnum


class BuildingNoise(StrEnum):
    """Plant and street noise that every sensor in the building can pick up."""

    PUMP = "pump"
    TRAFFIC = "traffic"
    AIRCON = "aircon"
