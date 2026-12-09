from dataclasses import dataclass

from leak_detector.domain.pipe import Pipe
from leak_detector.simulation.scenario_plan import ScenarioPlan


@dataclass(frozen=True, slots=True)
class PipeSoundState:
    """What makes a pipe sound the way it does for as long as nothing changes: the pipe itself, which of its two end
    sensors are listening, and the leaks running on it (as leak plans, ready to synthesise).
    """

    pipe: Pipe
    start_listening: bool
    end_listening: bool
    leaks: tuple[ScenarioPlan, ...] = ()
