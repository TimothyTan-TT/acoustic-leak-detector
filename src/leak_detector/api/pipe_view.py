from pydantic import BaseModel

from leak_detector.domain.pipe_material import PipeMaterial


class PipeView(BaseModel):
    """A pipe as the API shows it; ``covered`` is False when fewer than two working sensors can hear it."""

    pipe_id: str
    label: str
    start_sensor_id: str
    end_sensor_id: str
    length_m: float
    material: PipeMaterial
    covered: bool = True
