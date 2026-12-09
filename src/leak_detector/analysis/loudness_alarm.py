import math


class LoudnessAlarm:
    """The naive detector the AI is compared with: alarm whenever a sensor is loud.

    It has no notion of what the sound is, so pumps, traffic and taps trip it too.
    """

    THRESHOLD_DBFS = -38.0

    def level_dbfs(self, samples: list[float]) -> float:
        """RMS level of the samples in dB relative to full scale (-120 for silence)."""
        if not samples:
            return -120.0
        rms = math.sqrt(sum(v * v for v in samples) / len(samples))
        return round(20 * math.log10(rms + 1e-12), 1)

    def trips(self, level_dbfs: float) -> bool:
        """True when a level is loud enough for this naive alarm to fire."""
        return level_dbfs >= self.THRESHOLD_DBFS
