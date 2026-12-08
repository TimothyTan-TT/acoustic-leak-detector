"""Severity buckets shown on the dashboard."""

from enum import StrEnum


class Severity(StrEnum):
    """How urgently a detected leak needs attention."""

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
