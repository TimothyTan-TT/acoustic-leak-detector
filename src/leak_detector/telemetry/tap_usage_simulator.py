import random
import zlib
from collections.abc import Sequence

from leak_detector.domain.tap_state import TapState
from leak_detector.telemetry.demand_profile import DemandProfile
from leak_detector.telemetry.tap_flow import TapFlow
from leak_detector.telemetry.tap_reading import TapReading


class TapUsageSimulator:
    """Every tap opens and closes on its own, minute by minute, following the demand profile.

    Each tap belongs to a household that uses a bit more or less than average, and draws a
    different flow each time (a basin trickle to a full shower). Uses last a few minutes. Taps the
    operator turned on run at a fixed rate; taps turned off stay shut.
    """

    MEAN_USE_MINUTES = 3.0
    FLOW_RANGE_LPM = (3.0, 9.0)
    MANUAL_LPM = 6.0

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._taps: dict[str, TapFlow] = {}

    @staticmethod
    def household_factor(tap_id: str) -> float:
        """0.7 to 1.3, fixed per tap: some homes use more water than others."""
        return 0.7 + (zlib.crc32(tap_id.encode()) % 61) / 100

    def step(
        self, taps: Sequence[tuple[str, TapState]], profile: DemandProfile, minute_of_day: int
    ) -> list[TapReading]:
        """Advance every tap by one building minute and return what each is drawing."""
        target = profile.open_share(minute_of_day)
        stop = 1 / self.MEAN_USE_MINUTES
        readings: list[TapReading] = []
        for tap_id, state in taps:
            tap = self._taps.setdefault(tap_id, TapFlow())
            if state is TapState.ON:
                tap.open, tap.flow_lpm = True, self.MANUAL_LPM
            elif state is TapState.OFF:
                tap.open, tap.flow_lpm = False, 0.0
            else:
                share = min(target * self.household_factor(tap_id), 0.95)
                start = min(share * stop / (1 - share), 1.0)  # keeps the long-run share of time open at `share`
                if tap.open and self._rng.random() < stop:
                    tap.open, tap.flow_lpm = False, 0.0
                elif not tap.open and self._rng.random() < start:
                    low, high = self.FLOW_RANGE_LPM
                    tap.open, tap.flow_lpm = True, round(self._rng.uniform(low, high), 1)
            readings.append(TapReading(tap_id=tap_id, open=tap.open, flow_lpm=tap.flow_lpm))
        known = {tap_id for tap_id, _ in taps}
        for gone in set(self._taps) - known:
            del self._taps[gone]
        return readings
