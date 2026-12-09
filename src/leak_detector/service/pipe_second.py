from dataclasses import dataclass

from leak_detector.service.pipe_sound_state import PipeSoundState
from leak_detector.simulation.scenario_plan import ScenarioPlan


@dataclass(frozen=True, slots=True)
class PipeSecond:
    """What one pipe was doing during one second: its steady state, and the events that happened on it then."""

    start_s: int
    """The second, as Unix time."""
    state: PipeSoundState | None
    """None before anything was recorded (the server had just started) or when the pipe didn't exist yet."""
    events: tuple[ScenarioPlan, ...] = ()

    @property
    def plans(self) -> tuple[ScenarioPlan, ...]:
        """Every sound source on the pipe this second: its running leaks, then the events."""
        return (*(self.state.leaks if self.state else ()), *self.events)
