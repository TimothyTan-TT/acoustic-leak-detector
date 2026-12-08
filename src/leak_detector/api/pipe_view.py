from pydantic import BaseModel

from leak_detector.domain.pipe_material import PipeMaterial


class PipeView(BaseModel):
    pipe_id: str
    label: str
    start_sensor_id: str
    end_sensor_id: str
    length_m: float
    material: PipeMaterial
    covered: bool = True
