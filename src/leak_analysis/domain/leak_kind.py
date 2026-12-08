"""Classes the analyser can assign to a sensor event."""

from enum import StrEnum


class LeakKind(StrEnum):
    """Acoustic situation detected on a pipe section."""

    NO_LEAK = "no_leak"
    SMALL_LEAK = "small_leak"
    LARGE_LEAK = "large_leak"
    BACKGROUND_NOISE = "background_noise"

    @property
    def is_leak(self) -> bool:
        """Whether this class represents an actual leak."""
        return self in (LeakKind.SMALL_LEAK, LeakKind.LARGE_LEAK)
