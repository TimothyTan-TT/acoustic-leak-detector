import math

from leak_detector.telemetry.demand_settings import DemandSettings


class DemandProfile:
    """Turns demand settings into how likely each tap is to be running at a given time of day.

    Relative use = a small overnight floor + a daytime level (06:30 to 22:30) + morning and evening
    peaks shaped like bells. At 100% usage, a tap at the top of the morning peak runs about a third
    of the time; overnight about 1% (an occasional flush), so night flow still drops to zero.
    """

    NIGHT_LEVEL = 0.03
    DAY_LEVEL = 0.30
    MORNING_WIDTH_H = 1.2
    EVENING_WIDTH_H = 1.6
    EVENING_SHARE = 0.9
    OPEN_SHARE_AT_PEAK = 0.32
    MAX_OPEN_SHARE = 0.9

    def __init__(self, settings: DemandSettings) -> None:
        self._s = settings

    @property
    def settings(self) -> DemandSettings:
        """The settings this profile was built from."""
        return self._s

    def relative_use(self, hour: float) -> float:
        """Water use at an hour of the day relative to the daily average: night floor, day level and two peaks."""
        s = self._s
        day = self._smooth_step(hour, 6.5) * (1 - self._smooth_step(hour, 22.5))
        peaks = self._bell(hour, s.morning_peak_hour, self.MORNING_WIDTH_H) + self.EVENING_SHARE * self._bell(
            hour, s.evening_peak_hour, self.EVENING_WIDTH_H
        )
        return self.NIGHT_LEVEL + self.DAY_LEVEL * day + s.peak_height * peaks

    def open_share(self, minute_of_day: int) -> float:
        """Share of the time an automatic tap runs at this minute."""
        share = self.OPEN_SHARE_AT_PEAK * self.relative_use(minute_of_day / 60) * self._s.usage_percent / 100
        return min(share, self.MAX_OPEN_SHARE)

    @staticmethod
    def _bell(hour: float, centre: float, width: float) -> float:
        """Gaussian bump around ``centre``, wrapping round midnight."""
        distance = min(abs(hour - centre), 24 - abs(hour - centre))  # the day wraps round
        return math.exp(-0.5 * (distance / width) ** 2)

    @staticmethod
    def _smooth_step(hour: float, edge: float) -> float:
        """Logistic step from 0 to 1 around ``edge``."""
        return 1 / (1 + math.exp(-(hour - edge) * 3))
