from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Sensor:
    """A clamp-on acoustic sensor at a fixed point of the pipe network.

    ``x`` and ``y`` are schematic coordinates used only for drawing.
    """

    sensor_id: str
    label: str
    x: float
    y: float
