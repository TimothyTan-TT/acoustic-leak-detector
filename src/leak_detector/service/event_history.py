from collections import OrderedDict

from leak_detector.analysis.event_summary import EventSummary
from leak_detector.service.simulation_outcome import SimulationOutcome


class EventHistory:
    """The most recent simulated events, newest last, with the AI summaries written for them.

    Bounded: once more than ``size`` events are held, the oldest event and its cached summary
    are dropped. Not thread-safe; the owner serialises access.
    """

    def __init__(self, size: int) -> None:
        self._size = size
        self._outcomes: OrderedDict[str, SimulationOutcome] = OrderedDict()
        self._summaries: dict[str, EventSummary] = {}

    def remember(self, outcome: SimulationOutcome) -> None:
        """Add an event, evicting the oldest ones (and their summaries) past the size limit."""
        self._outcomes[outcome.event_id] = outcome
        while len(self._outcomes) > self._size:
            evicted, _ = self._outcomes.popitem(last=False)
            self._summaries.pop(evicted, None)

    def outcome(self, event_id: str) -> SimulationOutcome | None:
        """The remembered event with this id, or None if it is unknown or was evicted."""
        return self._outcomes.get(event_id)

    def newest_first(self) -> list[SimulationOutcome]:
        """Every remembered event, most recent first."""
        return list(reversed(self._outcomes.values()))

    def summary(self, event_id: str) -> EventSummary | None:
        """The cached summary for an event, or None if none has been written yet."""
        return self._summaries.get(event_id)

    def keep_summary(self, summary: EventSummary) -> None:
        """Cache a summary so a repeat request does not call the language model again."""
        self._summaries[summary.event_id] = summary
