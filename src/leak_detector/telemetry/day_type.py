from enum import StrEnum


class DayType(StrEnum):
    """Whether the building clock is on a working day or a weekend; each has its own water-use pattern."""

    WEEKDAY = "weekday"
    WEEKEND = "weekend"
