from pydantic import BaseModel

from leak_detector.api.pipe_view import PipeView
from leak_detector.api.sensor_view import SensorView
from leak_detector.api.tap_view import TapView
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork


class NetworkView(BaseModel):
    """Snapshot of the building network for drawing the dashboard."""

    sensors: list[SensorView]
    pipes: list[PipeView]
    taps: list[TapView] = []

    @classmethod
    def of(cls, network: PipeNetwork) -> "NetworkView":
        """Snapshot a network's sensors, pipes and taps with their live status for the API."""
        return cls(
            sensors=[
                SensorView(
                    sensor_id=s.sensor_id,
                    label=s.label,
                    x=s.x,
                    y=s.y,
                    status=network.status(s.sensor_id),
                    kind=s.kind,
                    standby=network.is_standby(s.sensor_id),
                    failed=network.is_failed(s.sensor_id),
                    flat_battery=network.has_flat_battery(s.sensor_id),
                )
                for s in network.sensors
            ],
            pipes=[
                PipeView(
                    pipe_id=p.pipe_id,
                    label=p.label,
                    start_sensor_id=p.start_sensor_id,
                    end_sensor_id=p.end_sensor_id,
                    length_m=p.length_m,
                    material=p.material,
                    covered=network.run_for(PipeLocation(pipe_id=p.pipe_id, offset_m=p.length_m / 2)) is not None,
                )
                for p in network.pipes
            ],
            taps=[
                TapView(
                    tap_id=t.tap_id,
                    label=t.label,
                    pipe_id=t.pipe_id,
                    position_fraction=t.position_fraction,
                    state=network.tap_state(t.tap_id),
                )
                for t in network.taps
            ],
        )
