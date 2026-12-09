from enum import StrEnum


class PipeCondition(StrEnum):
    """How a pipe looked at its last inspection, from fine to needing replacement."""

    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    CRITICAL = "critical"
