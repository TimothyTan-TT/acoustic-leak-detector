from enum import StrEnum


class DemandPreset(StrEnum):
    """Ready-made daily water-use patterns. CUSTOM means the operator set the values by hand."""

    WEEKDAY = "weekday"
    WEEKEND = "weekend"
    QUIET = "quiet"
    CUSTOM = "custom"
