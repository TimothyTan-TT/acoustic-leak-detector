"""Hardware faults a sensor can report."""

from enum import StrEnum


class FaultKind(StrEnum):
    """Kind of sensor fault, which must never be reported as a leak."""

    FLAT_LINE = "flat_line"
    DETACHED = "detached"
    SPIKES = "spikes"
