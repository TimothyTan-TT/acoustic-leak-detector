from enum import StrEnum


class MaintenanceKind(StrEnum):
    """What was done to a pipe. Every kind except an inspection counts as maintenance work."""

    INSPECTION = "inspection"
    LEAK_REPAIR = "leak_repair"
    REPAIR = "repair"
    REPLACEMENT = "replacement"
    FLUSHING = "flushing"
    OTHER = "other"

    @property
    def is_work(self) -> bool:
        """True for hands-on maintenance, False for an inspection (which only looks)."""
        return self is not MaintenanceKind.INSPECTION
