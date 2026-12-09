"""Listening to an active leak: the service, the WAV route and the encoder."""

import io
import wave

import pytest
from fastapi.testclient import TestClient

from leak_detector.analysis.pipe_sound import PipeSound
from leak_detector.api.app_factory import AppFactory
from leak_detector.api.wav_encoder import WavEncoder
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.service.leak_ledger import LeakLedger
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.simulation_request import SimulationRequest
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway


def start_leak(service: MonitoringService, intensity: float = 0.6, position: float = 0.2) -> str:
    request = SimulationRequest(
        event_type=EventType.LEAK, pipe_id="P-L2-E2", intensity=intensity, position_fraction=position
    )
    return service.simulate(request).event_id


def test_a_leak_sounds_from_both_sensors_bracketing_it(
    service: MonitoringService, gateway: FakeAnalysisGateway
) -> None:
    leak_id = start_leak(service)
    sound = service.leak_sound(leak_id)
    assert sound.sensor_ids == ("L2-E1", "L2-E2")
    assert sound.sample_rate_hz == 8000
    assert sound.duration_s == MonitoringService.LISTEN_SECONDS
    plan = gateway.listen_calls[-1]
    assert plan.event_type is EventType.LEAK
    assert plan.location.pipe_id == "P-L2-E2"
    assert plan.intensity == pytest.approx(0.6, abs=0.01)  # recovered from the leak's flow
    assert plan.material is service.network.pipe("P-L2-E2").material


def test_no_sound_for_an_unknown_or_repaired_leak(service: MonitoringService) -> None:
    with pytest.raises(KeyError):
        service.leak_sound("nope")
    leak_id = start_leak(service)
    service.repair_leak(leak_id)
    with pytest.raises(KeyError):
        service.leak_sound(leak_id)


def test_no_sound_when_no_two_sensors_hear_the_leak(service: MonitoringService) -> None:
    leak_id = start_leak(service)
    service.set_sensor_status("L2-E2", SensorStatus.OFFLINE)  # the end of the branch: nothing beyond it listens
    with pytest.raises(ValueError, match="No two working sensors"):
        service.leak_sound(leak_id)


def test_no_sound_when_the_pipe_has_no_water(service: MonitoringService) -> None:
    leak_id = start_leak(service)
    service.network.fail_pump("PUMP")
    with pytest.raises(ValueError, match="no water"):
        service.leak_sound(leak_id)


def test_intensity_for_undoes_flow_for() -> None:
    for intensity in (0.0, 0.25, 0.6, 1.0):
        assert LeakLedger.intensity_for(LeakLedger.flow_for(intensity)) == pytest.approx(intensity, abs=0.01)
    assert LeakLedger.intensity_for(100.0) == 1.0
    assert LeakLedger.intensity_for(0.0) == 0.0


def test_the_sound_route_returns_a_stereo_wav(service: MonitoringService) -> None:
    client = TestClient(AppFactory(service).create())
    leak_id = start_leak(service, position=0.2)  # nearer L2-E1
    response = client.get(f"/api/leaks/{leak_id}/sound")
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-channel-sensors"] == "L2-E1,L2-E2"
    assert response.headers["cache-control"] == "no-store"
    with wave.open(io.BytesIO(response.content)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (2, 2, 8000)
        assert wav.getnframes() == 8000 * MonitoringService.LISTEN_SECONDS
        frames = wav.readframes(400)
    samples = memoryview(frames).cast("h")
    left, right = max(abs(v) for v in samples[0::2]), max(abs(v) for v in samples[1::2])
    assert left > right  # the nearer sensor hears it louder


def test_sound_route_errors(service: MonitoringService) -> None:
    client = TestClient(AppFactory(service).create())
    missing = client.get("/api/leaks/nope/sound")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Unknown active leak nope"
    leak_id = start_leak(service)
    service.set_sensor_status("L2-E2", SensorStatus.OFFLINE)
    unheard = client.get(f"/api/leaks/{leak_id}/sound")
    assert unheard.status_code == 422
    assert "No two working sensors" in unheard.json()["detail"]


def test_wav_encoder_clips_and_interleaves() -> None:
    data = WavEncoder.encode([[0.0, 1.0, 2.0], [-0.5, -1.0, -3.0]], 8000)
    with wave.open(io.BytesIO(data)) as wav:
        assert (wav.getnchannels(), wav.getnframes()) == (2, 3)
        samples = list(memoryview(wav.readframes(3)).cast("h"))
    assert samples == [0, -16384, 32767, -32767, 32767, -32767]
    with pytest.raises(ValueError, match="same length"):
        WavEncoder.encode([[0.0], [0.0, 0.1]], 8000)
    with pytest.raises(ValueError, match="at least one channel"):
        WavEncoder.encode([], 8000)


def test_leak_sound_checks_its_shape() -> None:
    with pytest.raises(ValueError, match="same number of samples"):
        PipeSound(sample_rate_hz=8000, sensor_ids=("A", "B"), channels=([0.0], [0.0, 0.1]))
    with pytest.raises(ValueError, match="sample rate"):
        PipeSound(sample_rate_hz=0, sensor_ids=("A", "B"), channels=([0.0], [0.0]))
