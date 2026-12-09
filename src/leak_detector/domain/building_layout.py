from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.domain.tap_spec import TapSpec


class BuildingLayout(BaseModel):
    """An editable description of a building's sensors and pipes.

    ``x``/``y`` are drawing coordinates only; acoustics use each pipe's ``length_m``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(default="Custom building", min_length=1, max_length=80)
    sensors: list[SensorSpec] = Field(min_length=2, max_length=200)
    pipes: list[PipeSpec] = Field(min_length=1, max_length=400)
    taps: list[TapSpec] | None = Field(default=None, max_length=800)
    """Tap outlets. None (layouts saved before taps were editable) means default taps on branch pipes."""

    @model_validator(mode="after")
    def _check_topology(self) -> Self:
        """Reject duplicate ids, pipes to unknown sensors, duplicate or looped pipes, and taps on unknown pipes."""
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
        tap_ids = [t.tap_id for t in self.taps or []]
        if len(set(tap_ids)) != len(tap_ids):
            raise ValueError("Tap ids must be unique")
        pipe_set = set(pipe_ids)
        for tap in self.taps or []:
            if tap.pipe_id not in pipe_set:
                raise ValueError(f"Tap {tap.tap_id} is on unknown pipe {tap.pipe_id}")
        return self
