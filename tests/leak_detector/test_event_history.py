from datetime import UTC, datetime

from leak_detector.analysis.event_summary import EventSummary
from leak_detector.domain.pipe_location import PipeLocation
from leak_detector.service.event_history import EventHistory
from leak_detector.service.simulation_outcome import SimulationOutcome
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.scenario_plan import ScenarioPlan


def _outcome(event_id: str) -> SimulationOutcome:
    plan = ScenarioPlan(event_type=EventType.LEAK, location=PipeLocation(pipe_id="P1", offset_m=1.0), intensity=0.5)
    return SimulationOutcome(
        event_id=event_id,
        created_at=datetime.now(UTC),
        scenario=plan,
        listening_sensor_ids=[],
        analysis=None,
        location_error_m=None,
    )


def test_newest_first_and_oldest_evicted_with_its_summary() -> None:
    history = EventHistory(size=2)
    for event_id in ("a", "b"):
        history.remember(_outcome(event_id))
    history.keep_summary(EventSummary(event_id="a", summary="s", source="template"))
    history.remember(_outcome("c"))
    assert [o.event_id for o in history.newest_first()] == ["c", "b"]
    assert history.outcome("a") is None
    assert history.summary("a") is None


def test_summary_is_cached() -> None:
    history = EventHistory(size=5)
    history.remember(_outcome("a"))
    summary = EventSummary(event_id="a", summary="s", source="template")
    history.keep_summary(summary)
    assert history.summary("a") == summary
