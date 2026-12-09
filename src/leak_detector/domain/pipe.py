from dataclasses import dataclass

from leak_detector.domain.pipe_material import PipeMaterial


@dataclass(frozen=True, slots=True)
class Pipe:
    """A pipe segment joining two sensors.

    Positions along the segment are measured in metres from ``start_sensor_id``.
    """

    pipe_id: str
    label: str
    start_sensor_id: str
    end_sensor_id: str
    length_m: float
    material: PipeMaterial = PipeMaterial.COPPER

    def __post_init__(self) -> None:
        """Reject pipes with no length or with both ends on the same sensor."""
        if self.length_m <= 0:
            raise ValueError(f"Pipe {self.pipe_id} must have a positive length")
        if self.start_sensor_id == self.end_sensor_id:
            raise ValueError(f"Pipe {self.pipe_id} must join two different sensors")

    def other_end(self, sensor_id: str) -> str:
        """Return the sensor at the opposite end of the segment."""
        if sensor_id == self.start_sensor_id:
            return self.end_sensor_id
        if sensor_id == self.end_sensor_id:
            return self.start_sensor_id
        raise ValueError(f"Sensor {sensor_id} is not on pipe {self.pipe_id}")

    def offset_from(self, sensor_id: str, offset_from_start_m: float) -> float:
        """Convert an offset measured from the start into one measured from ``sensor_id``."""
        if sensor_id == self.start_sensor_id:
            return offset_from_start_m
        if sensor_id == self.end_sensor_id:
            return self.length_m - offset_from_start_m
        raise ValueError(f"Sensor {sensor_id} is not on pipe {self.pipe_id}")
