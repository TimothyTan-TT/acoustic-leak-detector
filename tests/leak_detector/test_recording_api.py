"""API tests for uploaded recordings, driving the real analysis engine."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leak_analysis import LeakAnalyzer, LeakKind, NoiseSource, ScenarioSpec
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.recordings.recording_store import RecordingStore
from leak_analysis.summary.template_summary_generator import TemplateSummaryGenerator
from leak_detector.api.app_factory import AppFactory
from leak_detector.api.recording_router_factory import RecordingRouterFactory
from leak_detector.recordings.recording_gateway import RecordingGateway
from leak_detector.service.monitoring_service import MonitoringService
from tests.leak_analysis.wav_bytes import simulated_wav

WAV = {"Content-Type": "audio/wav"}


@pytest.fixture(scope="module")
def classifier() -> LeakClassifier:
    model, _ = ModelTrainer(n_events=600, n_estimators=60, seed=7).train()
    return model


@pytest.fixture
def background() -> list[Callable[[], None]]:
    return []


@pytest.fixture
def recordings(classifier: LeakClassifier, tmp_path: Path, background: list[Callable[[], None]]) -> RecordingGateway:
    analyzer = LeakAnalyzer(classifier, TemplateSummaryGenerator(), model_path=tmp_path / "model.joblib")
    return RecordingGateway(
        analyzer, RecordingStore(tmp_path / "recs"), n_training_events=80, run_in_background=background.append
    )


@pytest.fixture
def client(service: MonitoringService, recordings: RecordingGateway) -> TestClient:
    return TestClient(AppFactory(service, recordings).create())


def test_analyse_leak_recording_then_summarise(client: TestClient) -> None:
    wav = simulated_wav(ScenarioSpec.leak(0.9, 2.0), seed=4)
    response = client.post("/api/recordings/analyse?sensor_id=S-L2&pipe_id=P-RISER-2", content=wav, headers=WAV)
    assert response.status_code == 200
    body = response.json()
    assert body["analysis"]["label"] == "large_leak"
    assert body["analysis"]["primary_sensor_id"] == "S-L2"
    assert body["duration_s"] == pytest.approx(3.0)
    assert len(body["analysis"]["spectra"]["S-L2"]) == 6
    summary = client.post(f"/api/recordings/analyses/{body['event_id']}/summary")
    assert "leak" in summary.json()["summary"].lower()


def test_bad_uploads_are_rejected(client: TestClient) -> None:
    assert client.post("/api/recordings/analyse", content=b"nope", headers=WAV).status_code == 422
    assert client.post("/api/recordings/analyse", content=b"", headers=WAV).status_code == 422
    assert client.post("/api/recordings/analyses/missing/summary").status_code == 404


def test_upload_too_large(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RecordingRouterFactory, "MAX_UPLOAD_BYTES", 10)
    wav = simulated_wav(ScenarioSpec(kind=LeakKind.NO_LEAK))
    assert client.post("/api/recordings/analyse", content=wav, headers=WAV).status_code == 413


def test_label_list_and_delete(client: TestClient) -> None:
    wav = simulated_wav(
        ScenarioSpec(kind=LeakKind.BACKGROUND_NOISE, intensity=0.5, source_position_m=1.0, noise_source=NoiseSource.FAN)
    )
    saved = client.post(
        "/api/recordings?label=background_noise&noise_source=fan&filename=plant.wav", content=wav, headers=WAV
    )
    assert saved.status_code == 201
    record = saved.json()
    assert record["original_filename"] == "plant.wav"
    assert [r["recording_id"] for r in client.get("/api/recordings").json()] == [record["recording_id"]]
    assert client.delete(f"/api/recordings/{record['recording_id']}").status_code == 204
    assert client.delete(f"/api/recordings/{record['recording_id']}").status_code == 404
    assert client.get("/api/recordings").json() == []


def test_label_must_match_intensity(client: TestClient) -> None:
    wav = simulated_wav(ScenarioSpec.leak(0.3, 2.0))
    response = client.post("/api/recordings?label=large_leak&intensity=0.2", content=wav, headers=WAV)
    assert response.status_code == 422
    assert response.json()["detail"] == "a large leak needs intensity > 0.5"  # the reason, not a dump of the record


def test_damaged_wav_is_rejected_not_a_server_error(client: TestClient) -> None:
    wav = bytearray(simulated_wav(ScenarioSpec.leak(0.3, 2.0)))
    wav[22:24] = b"\x00\x00"  # zero channels: scipy divides by zero reading it
    response = client.post("/api/recordings/analyse", content=bytes(wav), headers=WAV)
    assert response.status_code == 422


def test_retrain_runs_once_at_a_time(client: TestClient, background: list[Callable[[], None]]) -> None:
    wav = simulated_wav(ScenarioSpec.leak(0.3, 2.0))
    client.post("/api/recordings?label=small_leak&intensity=0.3", content=wav, headers=WAV)
    assert client.get("/api/recordings/retrain").json()["state"] == "idle"
    started = client.post("/api/recordings/retrain")
    assert started.status_code == 202
    assert started.json()["state"] == "running"
    assert client.post("/api/recordings/retrain").status_code == 409
    background.pop()()
    done = client.get("/api/recordings/retrain").json()
    assert done["state"] == "succeeded"
    assert done["n_recordings"] == 1
    assert done["validation_accuracy"] is not None


def test_failed_retrain_is_reported(
    client: TestClient, background: list[Callable[[], None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_: object, **__: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(LeakAnalyzer, "retrain", explode)
    client.post("/api/recordings/retrain")
    background.pop()()
    status = client.get("/api/recordings/retrain").json()
    assert status["state"] == "failed"
    assert "disk full" in status["message"]


def test_recordings_api_absent_without_gateway(service: MonitoringService) -> None:
    assert TestClient(AppFactory(service).create()).get("/api/recordings").status_code == 404
