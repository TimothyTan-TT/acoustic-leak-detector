from leak_detector.telemetry.flow_sample import FlowSample
from leak_detector.telemetry.night_flow_report import NightFlowReport


class NightFlowCheck:
    """Flags a probable leak when supply flow never drops near zero between 2 and 4 AM.

    At night nearly every tap is shut, so a building's minimum flow should touch zero now and
    then. If the supply meter shows water moving the whole time, it is going somewhere unmetered.
    Utilities use the same idea (minimum night flow) on district meters.
    """

    START_MINUTE = 2 * 60
    END_MINUTE = 4 * 60
    THRESHOLD_LPM = 0.4
    WINDOW = "02:00 to 04:00"

    def __init__(self) -> None:
        self._running_min: float | None = None
        self._last: NightFlowReport | None = None

    def observe(self, sample: FlowSample) -> None:
        """Feed one minute of flow; tracks the lowest supply flow inside the 2-4 AM window."""
        if self.START_MINUTE <= sample.minute_of_day < self.END_MINUTE:
            current = self._running_min
            self._running_min = sample.supply_lpm if current is None else min(current, sample.supply_lpm)
        elif self._running_min is not None:
            self._last = self._finished(self._running_min)
            self._running_min = None

    def report(self) -> NightFlowReport:
        """Tonight's check in progress, else last night's result, else waiting."""
        if self._running_min is not None:
            return self._make(
                "in_progress",
                self._running_min,
                f"Checking now. Lowest supply flow so far tonight: {self._running_min:.1f} L/min.",
            )
        if self._last is not None:
            return self._last
        return self._make("waiting", None, f"Waiting for the {self.WINDOW} window.")

    def _finished(self, minimum: float) -> NightFlowReport:
        """Verdict on a finished night: probable leak if flow never dropped below the threshold."""
        if minimum > self.THRESHOLD_LPM:
            return self._make(
                "leak_suspected",
                minimum,
                f"Probable leak: supply flow never dropped below {minimum:.1f} L/min overnight "
                f"(about {minimum * 60:.0f} L an hour going somewhere unmetered).",
            )
        return self._make("clear", minimum, f"Clear: overnight flow dropped to {minimum:.1f} L/min, as expected.")

    def _make(self, state: str, minimum: float | None, message: str) -> NightFlowReport:
        """Build a report in one of the states waiting, in_progress, clear or leak_suspected."""
        return NightFlowReport.model_validate(
            {
                "state": state,
                "window": self.WINDOW,
                "threshold_lpm": self.THRESHOLD_LPM,
                "minimum_lpm": None if minimum is None else round(minimum, 1),
                "message": message,
            }
        )
