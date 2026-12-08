from enum import StrEnum


class SensorStatus(StrEnum):
    """Operational state of an acoustic sensor as shown on the dashboard."""

    OK = "ok"
    OFFLINE = "offline"
    FAULT = "fault"
