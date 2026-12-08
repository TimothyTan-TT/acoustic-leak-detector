import pytest
from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.service.monitoring_service import MonitoringService


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def test_dashboard_and_health(client: TestClient) -> None:
    assert "Acoustic Leak Detector" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_network(client: TestClient) -> None:
    body = client.get("/api/network").json()
    assert len(body["sensors"]) == 17
    assert len(body["pipes"]) == 16


def test_simulate_then_summarise(client: TestClient) -> None:
    response = client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "P-RISER-2", "intensity": 0.4})
    assert response.status_code == 200
    outcome = response.json()
    assert outcome["analysis"]["is_leak"] is True
    summary = client.post(f"/api/events/{outcome['event_id']}/summary")
    assert summary.json()["summary"] == "All good."
    assert client.get("/api/events").json()[0]["event_id"] == outcome["event_id"]


@pytest.mark.parametrize(
    "payload",
    [
        {"pipe_id": "nope"},
        {"intensity": 2},
        {"unexpected": 1},
        {"pipe_id": "P-L1-W", "faulty_sensor_id": "PUMP", "fault_kind": "spikes"},
    ],
)
def test_bad_simulation_requests(client: TestClient, payload: dict[str, object]) -> None:
    assert client.post("/api/simulations", json=payload).status_code == 422


def test_sensor_status(client: TestClient) -> None:
    body = client.put("/api/sensors/L1-W/status", json={"status": "offline"}).json()
    statuses = {s["sensor_id"]: s["status"] for s in body["sensors"]}
    assert statuses["L1-W"] == "offline"
    assert client.put("/api/sensors/nope/status", json={"status": "ok"}).status_code == 404


def test_unknown_event_summary(client: TestClient) -> None:
    assert client.post("/api/events/missing/summary").status_code == 404


def test_model(client: TestClient) -> None:
    assert client.get("/api/model").json()["model_type"] == "fake"
