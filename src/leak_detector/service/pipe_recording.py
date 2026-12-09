from pydantic import BaseModel, ConfigDict

from leak_detector.service.recording_second import RecordingSecond


class PipeRecording(BaseModel):
    """What a pipe's two end sensors recorded over its last seconds: what happened each second.

    The sound itself is fetched separately as a WAV with the same ``until_s``, so both describe the same window.
    """

    model_config = ConfigDict(frozen=True)

    pipe_id: str
    sensor_ids: tuple[str, str]
    """The pipe's start and end sensors: the left and right channel of the sound."""
    until_s: int
    """The end of the window, as Unix time; the window is the ``len(seconds)`` seconds before it."""
    seconds: list[RecordingSecond]
