import zlib
from collections.abc import Sequence

from leak_detector.analysis.analysis_gateway import AnalysisGateway
from leak_detector.analysis.pipe_sound import PipeSound
from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.service.pipe_second import PipeSecond


class PipeRecordingRenderer:
    """Turns a pipe's logged seconds into the sound its two end sensors recorded, one second after another.

    A sensor that wasn't listening (offline or a flat battery) recorded nothing, so its channel is silent for that
    second; so are both channels before the pipe was being recorded.
    """

    def __init__(self, gateway: AnalysisGateway) -> None:
        self._gateway = gateway

    def render(self, pipe: Pipe, seconds: Sequence[PipeSecond]) -> PipeSound:
        """The recording of ``seconds`` on ``pipe``, as heard by its start (left) and end (right) sensor."""
        start: list[float] = []
        end: list[float] = []
        rate = 0
        for second in seconds:
            seed = self.seed(pipe.pipe_id, second.start_s)
            state = second.state
            # A layout edit may have moved the pipe's ends since: then the pipe has no recording of that second.
            if state is not None and (state.pipe.start_sensor_id, state.pipe.end_sensor_id) == (
                pipe.start_sensor_id,
                pipe.end_sensor_id,
            ):
                sound = self._gateway.record(self._run_for(state.pipe), state.pipe.material, second.plans, seed)
                listening = (state.start_listening, state.end_listening)
            else:
                sound = self._gateway.record(self._run_for(pipe), pipe.material, (), seed)
                listening = (False, False)
            rate = sound.sample_rate_hz
            silence = [0.0] * len(sound.channels[0])
            start.extend(sound.channels[0] if listening[0] else silence)
            end.extend(sound.channels[1] if listening[1] else silence)
        return PipeSound(
            sample_rate_hz=rate or 8000,
            sensor_ids=(pipe.start_sensor_id, pipe.end_sensor_id),
            channels=(start, end),
        )

    @staticmethod
    def seed(pipe_id: str, second: int) -> int:
        """A fixed seed for one second of one pipe, so replaying it gives the same sound."""
        return zlib.crc32(f"{pipe_id}@{second}".encode())

    @staticmethod
    def _run_for(pipe: Pipe) -> PipeRun:
        """The pipe on its own, between its two end sensors."""
        return PipeRun(
            start_sensor_id=pipe.start_sensor_id,
            end_sensor_id=pipe.end_sensor_id,
            pipes=(pipe,),
            entry_sensor_ids=(pipe.start_sensor_id,),
        )
