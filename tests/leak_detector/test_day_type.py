from fastapi.testclient import TestClient

from leak_detector.api.app_factory import AppFactory
from leak_detector.service.monitoring_service import MonitoringService


def _client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def test_weekend_on_the_clock_switches_the_weekday_pattern(service: MonitoringService) -> None:
    client = _client(service)
    weekday_morning = client.get("/api/telemetry").json()["demand_by_hour"][7]
    clock = client.put("/api/clock", json={"minute_of_day": 9 * 60, "day_type": "weekend"}).json()
    assert clock == {"minute_of_day": 9 * 60, "day_type": "weekend"}
    telemetry = client.get("/api/telemetry").json()
    assert telemetry["day_type"] == "weekend"
    assert telemetry["demand"]["preset"] == "weekend"
    assert telemetry["demand_by_hour"][7] < weekday_morning  # the weekend lie-in
    assert client.get("/api/clock").json()["day_type"] == "weekend"


def test_setting_only_the_time_keeps_the_day(service: MonitoringService) -> None:
    client = _client(service)
    client.put("/api/clock", json={"minute_of_day": 60, "day_type": "weekend"})
    assert client.put("/api/clock", json={"minute_of_day": 120}).json()["day_type"] == "weekend"
    assert client.get("/api/demand").json()["preset"] == "weekend"


def test_quiet_and_custom_patterns_survive_a_change_of_day(service: MonitoringService) -> None:
    client = _client(service)
    client.put("/api/demand", json={"preset": "custom", "usage_percent": 150})
    client.put("/api/clock", json={"minute_of_day": 60, "day_type": "weekend"})
    demand = client.get("/api/demand").json()
    assert (demand["preset"], demand["usage_percent"]) == ("custom", 150)
    assert client.get("/api/clock").json()["day_type"] == "weekend"


def test_weekday_or_weekend_pattern_moves_the_clock_day(service: MonitoringService) -> None:
    client = _client(service)
    client.put("/api/demand", json={"preset": "weekend"})
    assert client.get("/api/clock").json()["day_type"] == "weekend"
    client.put("/api/demand", json={"preset": "quiet"})
    assert client.get("/api/clock").json()["day_type"] == "weekend"
    client.put("/api/demand", json={"preset": "weekday"})
    assert client.get("/api/clock").json()["day_type"] == "weekday"


def test_unknown_day_is_refused(service: MonitoringService) -> None:
    assert _client(service).put("/api/clock", json={"minute_of_day": 0, "day_type": "holiday"}).status_code == 422
