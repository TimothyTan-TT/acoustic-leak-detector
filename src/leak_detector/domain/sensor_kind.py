from enum import StrEnum


class SensorKind(StrEnum):
    """What sits at a node of the pipe network. Every node carries a listening sensor."""

    SENSOR = "sensor"
    PUMP = "pump"
    """A booster pump in the pump room. Water enters the building through the pumps on duty."""
