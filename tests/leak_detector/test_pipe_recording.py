"""Every pipe's last ten seconds: the sound log, the renderer, the service and the routes."""

import io
import random
import wave

import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.service.pipe_sound_log import PipeSoundLog
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_planner import ScenarioPlanner
from leak_detector.simulation.simulation_request import SimulationRequest
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway

START = 1_000.0


class Clock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def recorder(network: PipeNetwork, gateway: FakeAnalysisGateway, clock: Clock) -> MonitoringService:
    telemetry = TelemetrySimulator(random.Random(7))
    return MonitoringService(
        network, ScenarioPlanner(random.Random(7)), gateway, telemetry=telemetry, sound_log=PipeSoundLog(clock)
    )


def leak(service: MonitoringService, pipe_id: str = "P-L2-E2") -> str:
    request = SimulationRequest(event_type=EventType.LEAK, pipe_id=pipe_id, intensity=0.5, position_fraction=0.3)
    return service.simulate(request).event_id


def test_a_quiet_pipe_is_recorded_from_the_start(recorder: MonitoringService, clock: Clock) -> None:
    clock.now = START + 12.4
    recording = recorder.pipe_recording("P-L2-E2")
    assert recording.until_s == 1012
    assert recording.sensor_ids == ("L2-E1", "L2-E2")
    assert [s.start_s for s in recording.seconds] == list(range(1002, 1012))
    assert all(s.recorded and s.leaks == 0 and not s.events for s in recording.seconds)
    assert all(s.start_listening and s.end_listening for s in recording.seconds)


def test_seconds_before_recording_began_are_marked(recorder: MonitoringService, clock: Clock) -> None:
    clock.now = START + 5
    seconds = recorder.pipe_recording("P-L2-E2").seconds
    assert [s.recorded for s in seconds] == [False] * 5 + [True] * 5


def test_a_leak_is_an_event_then_keeps_sounding_until_repaired(recorder: MonitoringService, clock: Clock) -> None:
    clock.now = START + 3.5
    leak_id = leak(recorder)
    clock.now = START + 6.2
    recorder.repair_leak(leak_id)
    clock.now = START + 10
    seconds = {s.start_s: s for s in recorder.pipe_recording("P-L2-E2").seconds}
    assert seconds[1003].events == [EventType.LEAK]
    assert seconds[1003].leaks == 0  # the leak's first second is the event itself
    assert [seconds[t].leaks for t in range(1004, 1010)] == [1, 1, 1, 0, 0, 0]
    assert not any(s.events or s.leaks for s in recorder.pipe_recording("P-RISER-2").seconds)


def test_building_wide_events_are_heard_on_every_pipe(recorder: MonitoringService, clock: Clock) -> None:
    clock.now = START + 2.5
    recorder.simulate(SimulationRequest(event_type=EventType.THUNDERSTORM, pipe_id="P-L2-E2", intensity=0.8))
    clock.now = START + 10
    other = {s.start_s: s.events for s in recorder.pipe_recording("P-RISER-2").seconds}
    assert other[1002] == [EventType.THUNDERSTORM]


def test_an_offline_sensor_records_nothing(
    recorder: MonitoringService, clock: Clock, gateway: FakeAnalysisGateway
) -> None:
    clock.now = START + 4
    recorder.set_sensor_status("L2-E1", SensorStatus.OFFLINE)
    clock.now = START + 10
    seconds = recorder.pipe_recording("P-L2-E2").seconds
    assert [s.start_listening for s in seconds] == [True] * 4 + [False] * 6
    assert all(s.end_listening for s in seconds)
    sound = recorder.pipe_recording_sound("P-L2-E2")
    assert sound.duration_s == 10
    left, right = sound.channels
    assert any(left[: 4 * 8000])
    assert not any(left[4 * 8000 :])  # silent from the moment it went offline
    assert all(any(right[i * 8000 : (i + 1) * 8000]) for i in range(10))


def test_the_sound_follows_the_log_and_replays_identically(
    recorder: MonitoringService, clock: Clock, gateway: FakeAnalysisGateway
) -> None:
    clock.now = START + 5.5
    leak(recorder)
    clock.now = START + 10
    first = recorder.pipe_recording_sound("P-L2-E2", until_s=1010)
    calls = gateway.record_calls[-10:]
    assert [len(plans) for _, plans, _ in calls] == [0] * 5 + [1] * 5  # the event second, then the running leak
    assert calls[5][1][0].event_type is EventType.LEAK
    clock.now = START + 20
    again = recorder.pipe_recording_sound("P-L2-E2", until_s=1010)
    assert again == first
    assert [seed for _, _, seed in gateway.record_calls[-10:]] == [seed for _, _, seed in calls]


def test_recording_window_limits(recorder: MonitoringService, clock: Clock) -> None:
    clock.now = START + 100
    with pytest.raises(KeyError):
        recorder.pipe_recording("NOPE")
    with pytest.raises(ValueError, match="future"):
        recorder.pipe_recording("P-L2-E2", until_s=1101)
    with pytest.raises(ValueError, match="Only the last 60 seconds"):
        recorder.pipe_recording("P-L2-E2", until_s=1049)
    assert recorder.pipe_recording("P-L2-E2", until_s=1050).seconds[0].start_s == 1040


def test_old_snapshots_are_pruned_but_the_state_in_force_is_kept(recorder: MonitoringService, clock: Clock) -> None:
    clock.now = START + 1.5
    leak(recorder)
    clock.now = START + 500
    recorder.leaks()  # any request notes the state; nothing changed, so nothing new is stored
    seconds = recorder.pipe_recording("P-L2-E2").seconds
    assert all(s.recorded and s.leaks == 1 for s in seconds)


def test_recording_routes(recorder: MonitoringService, clock: Clock) -> None:
    client = TestClient(AppFactory(recorder).create())
    clock.now = START + 15
    body = client.get("/api/pipes/P-L2-E2/recording").json()
    assert body["until_s"] == 1015
    assert body["sensor_ids"] == ["L2-E1", "L2-E2"]
    assert len(body["seconds"]) == 10
    response = client.get(f"/api/pipes/P-L2-E2/recording.wav?until_s={body['until_s']}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-channel-sensors"] == "L2-E1,L2-E2"
    with wave.open(io.BytesIO(response.content)) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (2, 8000, 80000)
    assert client.get("/api/pipes/NOPE/recording").status_code == 404
    assert client.get("/api/pipes/NOPE/recording.wav").status_code == 404
    assert client.get("/api/pipes/P-L2-E2/recording.wav?until_s=2000").status_code == 422
