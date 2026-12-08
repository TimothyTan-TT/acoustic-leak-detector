import pytest

from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_run import PipeRun


def make_run() -> PipeRun:
    # C <-(X, 10 m, defined C->A)- A -(Y, 20 m, defined B->A)-> B
    x = Pipe("X", "x", "C", "A", 10.0)
    y = Pipe("Y", "y", "B", "A", 20.0)
    return PipeRun(start_sensor_id="C", end_sensor_id="B", pipes=(x, y), entry_sensor_ids=("C", "A"))


@pytest.mark.parametrize(
    ("location", "position"),
    [
        (PipeLocation(pipe_id="X", offset_m=4.0), 4.0),
        (PipeLocation(pipe_id="Y", offset_m=15.0), 15.0),
        (PipeLocation(pipe_id="Y", offset_m=0.0), 30.0),
    ],
)
def test_position_round_trip(location: PipeLocation, position: float) -> None:
    run = make_run()
    assert run.position_of(location) == pytest.approx(position)
    assert run.location_at(position) == location


def test_location_is_clamped_to_run() -> None:
    run = make_run()
    assert run.location_at(-5.0) == PipeLocation(pipe_id="X", offset_m=0.0)
    assert run.location_at(99.0) == PipeLocation(pipe_id="Y", offset_m=0.0)


def test_rejects_foreign_pipe_and_bad_shapes() -> None:
    with pytest.raises(ValueError, match="not part"):
        make_run().position_of(PipeLocation(pipe_id="Z", offset_m=1.0))
    with pytest.raises(ValueError, match="at least one"):
        PipeRun("A", "B", (), ())
    with pytest.raises(ValueError, match="entry sensor"):
        PipeRun("A", "B", (Pipe("X", "x", "A", "B", 1.0),), ())
