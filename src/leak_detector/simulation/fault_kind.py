from enum import StrEnum


class FaultKind(StrEnum):
    """Sensor hardware faults the simulator can inject."""

    FLAT_LINE = "flat_line"
    DETACHED = "detached"
    SPIKES = "spikes"
