from enum import StrEnum


class TapState(StrEnum):
    """Whether the live feed opens a tap (auto) or the operator has turned it on or off."""

    AUTO = "auto"
    ON = "on"
    OFF = "off"
