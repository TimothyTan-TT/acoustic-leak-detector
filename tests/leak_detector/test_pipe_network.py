import pytest

from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor import Sensor
from leak_detector.domain.sensor_status import SensorStatus


def test_run_is_the_segment_when_both_ends_listen(network: PipeNetwork) -> None:
    run = network.run_for(PipeLocation(pipe_id="P-L2-E2", offset_m=5.0))
    assert run is not None
    assert (run.start_sensor_id, run.end_sensor_id) == ("L2-E1", "L2-E2")
    assert run.length_m == pytest.approx(22.0)


def test_run_extends_past_offline_sensor(network: PipeNetwork) -> None:
    network.set_status("L2-E1", SensorStatus.OFFLINE)
    location = PipeLocation(pipe_id="P-L2-E2", offset_m=5.0)
    run = network.run_for(location)
    assert run is not None
    assert (run.start_sensor_id, run.end_sensor_id) == ("L2-R", "L2-E2")
    assert run.length_m == pytest.approx(40.0)
    assert run.position_of(location) == pytest.approx(18.0 + 5.0)
    assert run.location_at(23.0) == location


def test_no_run_when_a_leaf_sensor_is_offline(network: PipeNetwork) -> None:
    network.set_status("L1-W", SensorStatus.OFFLINE)
    assert network.run_for(PipeLocation(pipe_id="P-L1-W", offset_m=1.0)) is None


def test_faulty_sensors_still_listen(network: PipeNetwork) -> None:
    network.set_status("L1-W", SensorStatus.FAULT)
    assert network.is_listening("L1-W")


def test_unknown_ids_raise(network: PipeNetwork) -> None:
    with pytest.raises(KeyError):
        network.sensor("nope")
    with pytest.raises(KeyError):
        network.pipe("nope")


def test_rejects_bad_topology() -> None:
    a, b = Sensor("A", "a", 0, 0), Sensor("B", "b", 1, 0)
    with pytest.raises(ValueError, match="Duplicate sensor"):
        PipeNetwork([a, a], [])
    with pytest.raises(ValueError, match="unknown sensor"):
        PipeNetwork([a], [Pipe("P", "p", "A", "B", 1.0)])
    pipe = Pipe("P", "p", "A", "B", 1.0)
    with pytest.raises(ValueError, match="Duplicate pipe"):
        PipeNetwork([a, b], [pipe, pipe])
