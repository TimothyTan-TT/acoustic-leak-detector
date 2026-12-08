from pydantic import BaseModel


class PipeView(BaseModel):
    pipe_id: str
    label: str
    start_sensor_id: str
    end_sensor_id: str
    length_m: float
    covered: bool = True
