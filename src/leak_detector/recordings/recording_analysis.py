from pydantic import BaseModel, ConfigDict

from leak_detector.analysis.acoustic_analysis import AcousticAnalysis


class RecordingAnalysis(BaseModel):
    """The AI verdict on an uploaded recording, plus facts about the file."""

    model_config = ConfigDict(frozen=True)

    event_id: str
    sensor_id: str
    pipe_id: str
    duration_s: float
    original_sample_rate_hz: int
    original_channels: int
    warnings: list[str] = []
    """Plain-language reasons to trust this verdict less (file format, length)."""
    analysis: AcousticAnalysis
