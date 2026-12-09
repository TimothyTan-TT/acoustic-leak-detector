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
    assert client.get("/static/guide.js").status_code == 200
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


def test_layout_edit_and_generate(client: TestClient) -> None:
    layout = client.get("/api/layout").json()
    layout["sensors"].append({"sensor_id": "S1", "label": "Garden tap", "x": 900, "y": 560})
    layout["pipes"].append(
        {"pipe_id": "PS1", "label": "Garden line", "start_sensor_id": "PUMP", "end_sensor_id": "S1", "length_m": 30}
    )
    assert client.put("/api/layout", json=layout).status_code == 200
    assert len(client.get("/api/network").json()["sensors"]) == 18
    outcome = client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "PS1"}).json()
    assert outcome["listening_sensor_ids"] == ["PUMP", "S1"]

    layout["pipes"].append(dict(layout["pipes"][-1], pipe_id="PS2"))
    assert client.put("/api/layout", json=layout).status_code == 422

    generated = client.post("/api/layout/generate", json={"floors": 6, "risers": 1, "pumps": 1}).json()
    assert len(generated["sensors"]) == 25
    wings = client.post("/api/layout/generate", json={"floors": 6}).json()
    assert len(wings["sensors"]) == 1 + 2 + 2 + 6 * 2 * 3  # header, pumps, riser bases, 3 per wing per floor
    assert client.post("/api/layout/generate", json={"floors": 0}).status_code == 422


def test_active_leaks_and_repair(client: TestClient) -> None:
    outcome = client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "P-L1-W", "intensity": 0.5}).json()
    assert outcome["work_order"] == "WO-101"
    leaks = client.get("/api/leaks").json()
    assert [leak["leak_id"] for leak in leaks["active"]] == [outcome["event_id"]]
    assert leaks["leak_flow_lpm"] == 7.8
    client.post("/api/simulations", json={"event_type": "fan"})
    assert len(client.get("/api/leaks").json()["active"]) == 1
    assert client.delete(f"/api/leaks/{outcome['event_id']}").json()["active"] == []
    assert client.delete("/api/leaks/missing").status_code == 404
    client.post("/api/simulations", json={"event_type": "leak"})
    assert client.delete("/api/leaks").json()["active"] == []


def test_telemetry_and_leak_history(client: TestClient) -> None:
    feed = client.get("/api/telemetry").json()
    assert feed["readings"]
    assert {"leak_band_db", "leak_probability", "battery_pct", "signal_dbm", "last_heard_s", "health"} <= set(
        feed["readings"][0]
    )
    assert len(feed["flow"]) == 180
    client.post("/api/simulations", json={"event_type": "leak", "pipe_id": "P-L1-W"})
    assert client.get("/api/leaks").json()["leak_counts"] == {"P-L1-W": 1}


def test_conditions_and_coverage(client: TestClient) -> None:
    body = {"event_type": "fan", "material": "upvc", "background": ["pump", "aircon"]}
    outcome = client.post("/api/simulations", json=body).json()
    assert outcome["scenario"]["material"] == "upvc"
    assert outcome["scenario"]["background"] == ["pump", "aircon"]
    assert client.post("/api/simulations", json={"material": "lead"}).status_code == 422
    client.put("/api/sensors/L1-W/status", json={"status": "offline"})
    pipes = {p["pipe_id"]: p["covered"] for p in client.get("/api/network").json()["pipes"]}
    assert pipes["P-L1-W"] is False
    assert pipes["P-L1-E1"] is True
