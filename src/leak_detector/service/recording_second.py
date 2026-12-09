from pydantic import BaseModel, ConfigDict

from leak_detector.service.pipe_second import PipeSecond
from leak_detector.simulation.event_type import EventType


class RecordingSecond(BaseModel):
    """One second of a pipe's recording, as the dashboard shows it under the waveform."""

    model_config = ConfigDict(frozen=True)

    start_s: int
    """The second, as Unix time."""
    recorded: bool
    """False before the server started recording this pipe; the sound is silent then."""
    leaks: int
    """Leaks running on the pipe (with water) during the second."""
    events: list[EventType]
    """Events heard on the pipe during the second."""
    start_listening: bool
    end_listening: bool

    @classmethod
    def of(cls, second: PipeSecond) -> "RecordingSecond":
        """The view of one logged second."""
        state = second.state
        return cls(
            start_s=second.start_s,
            recorded=state is not None,
            leaks=len(state.leaks) if state else 0,
            events=[plan.event_type for plan in second.events],
            start_listening=state.start_listening if state else False,
            end_listening=state.end_listening if state else False,
        )
