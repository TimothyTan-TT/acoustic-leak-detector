from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_spec import SensorSpec


class BuildingLayout(BaseModel):
    """An editable description of a building's sensors and pipes.

    ``x``/``y`` are drawing coordinates only; acoustics use each pipe's ``length_m``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(default="Custom building", min_length=1, max_length=80)
    sensors: list[SensorSpec] = Field(min_length=2, max_length=200)
    pipes: list[PipeSpec] = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def _check_topology(self) -> Self:
        sensor_ids = [s.sensor_id for s in self.sensors]
        if len(set(sensor_ids)) != len(sensor_ids):
            raise ValueError("Sensor ids must be unique")
        pipe_ids = [p.pipe_id for p in self.pipes]
        if len(set(pipe_ids)) != len(pipe_ids):
            raise ValueError("Pipe ids must be unique")
        known = set(sensor_ids)
        pairs: set[frozenset[str]] = set()
        for pipe in self.pipes:
            ends = (pipe.start_sensor_id, pipe.end_sensor_id)
            missing = [end for end in ends if end not in known]
            if missing:
                raise ValueError(f"Pipe {pipe.pipe_id} references unknown sensor {missing[0]}")
            if ends[0] == ends[1]:
                raise ValueError(f"Pipe {pipe.pipe_id} must join two different sensors")
            pair = frozenset(ends)
            if pair in pairs:
                raise ValueError(f"Two pipes join {ends[0]} and {ends[1]}")
            pairs.add(pair)
        return self
