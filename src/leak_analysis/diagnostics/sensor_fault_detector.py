"""Rule-based checks that catch broken sensors before classification."""

import numpy as np

from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.sensor_fault import SensorFault
from leak_analysis.domain.sensor_reading import SensorReading


class SensorFaultDetector:
    """Flags readings that come from a faulty sensor rather than the pipe.

    Thresholds assume samples normalised to -1..1 and an ambient noise floor
    of roughly 0.003 RMS on a healthy, attached sensor (the simulator's floor).
    """

    def __init__(
        self,
        flat_line_peak_to_peak: float = 1e-6,
        detached_rms: float = 0.0012,
        clip_level: float = 0.98,
        min_clipped_samples: int = 3,
    ) -> None:
        self._flat_line_peak_to_peak = flat_line_peak_to_peak
        self._detached_rms = detached_rms
        self._clip_level = clip_level
        self._min_clipped_samples = min_clipped_samples

    @classmethod
    def for_recordings(cls) -> "SensorFaultDetector":
        """Looser checks for uploaded recordings, which keep their own gain.

        A file normalised to full scale touches 1.0 now and then, and a phone recording can sit far
        below the simulator's noise floor, so only near-silence and heavy clipping (1% of a slice) count.
        """
        return cls(detached_rms=1e-5, min_clipped_samples=80)

    def detect(self, reading: SensorReading) -> SensorFault | None:
        """Return the fault on this reading, or ``None`` if it looks healthy."""
        x = np.asarray(reading.samples, dtype=np.float64)
        peak_to_peak = float(np.ptp(x))
        if peak_to_peak < self._flat_line_peak_to_peak:
            return SensorFault(
                sensor_id=reading.sensor_id,
                fault_kind=FaultKind.FLAT_LINE,
                detail=f"signal is constant (peak-to-peak {peak_to_peak:.2e})",
            )
        clipped = int(np.count_nonzero(np.abs(x) >= self._clip_level))
        if clipped >= self._min_clipped_samples:
            return SensorFault(
                sensor_id=reading.sensor_id,
                fault_kind=FaultKind.SPIKES,
                detail=f"{clipped} samples hit full scale",
            )
        rms = float(np.sqrt(np.mean((x - x.mean()) ** 2)))
        if rms < self._detached_rms:
            return SensorFault(
                sensor_id=reading.sensor_id,
                fault_kind=FaultKind.DETACHED,
                detail=f"signal level {rms:.4f} RMS is below the pipe noise floor",
            )
        return None

    def detect_all(self, readings: list[SensorReading]) -> list[SensorFault]:
        """Return the faults found across several readings."""
        return [fault for reading in readings if (fault := self.detect(reading)) is not None]
