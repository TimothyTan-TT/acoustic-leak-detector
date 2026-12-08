from dataclasses import dataclass

from leak_detector.domain.sensor_kind import SensorKind


@dataclass(frozen=True, slots=True)
class Sensor:
    """A clamp-on acoustic sensor at a fixed point of the pipe network.

    ``x`` and ``y`` are schematic coordinates used only for drawing.
    """

    sensor_id: str
    label: str
    x: float
    y: float
    kind: SensorKind = SensorKind.SENSOR
