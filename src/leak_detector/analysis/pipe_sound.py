from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PipeSound:
    """What the two sensors at the ends of a stretch of pipe hear, at full sample rate: one channel per sensor,
    start sensor first. Used for listening to a leak and for a pipe's recording of its last seconds.
    """

    sample_rate_hz: int
    sensor_ids: tuple[str, str]
    channels: tuple[list[float], list[float]]

    def __post_init__(self) -> None:
        """Reject a bad sample rate or channels of different lengths."""
        if self.sample_rate_hz <= 0:
            raise ValueError("The sample rate must be positive")
        if len(self.channels[0]) != len(self.channels[1]):
            raise ValueError("Both channels must hold the same number of samples")

    @property
    def duration_s(self) -> float:
        """Length of the sound in seconds."""
        return len(self.channels[0]) / self.sample_rate_hz
