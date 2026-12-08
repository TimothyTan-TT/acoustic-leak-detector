from pydantic import BaseModel

from leak_detector.api.pipe_view import PipeView
from leak_detector.api.sensor_view import SensorView
from leak_detector.domain.pipe_network import PipeNetwork


class NetworkView(BaseModel):
    """Snapshot of the building network for drawing the dashboard."""

    sensors: list[SensorView]
    pipes: list[PipeView]

    @classmethod
    def of(cls, network: PipeNetwork) -> "NetworkView":
        return cls(
            sensors=[
                SensorView(sensor_id=s.sensor_id, label=s.label, x=s.x, y=s.y, status=network.status(s.sensor_id))
                for s in network.sensors
            ],
            pipes=[
                PipeView(
                    pipe_id=p.pipe_id,
                    label=p.label,
                    start_sensor_id=p.start_sensor_id,
                    end_sensor_id=p.end_sensor_id,
                    length_m=p.length_m,
                )
                for p in network.pipes
            ],
        )
