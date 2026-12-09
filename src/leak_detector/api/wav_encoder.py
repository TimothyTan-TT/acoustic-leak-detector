import io
import wave
from collections.abc import Sequence

import numpy as np


class WavEncoder:
    """Writes audio samples in -1..1 as a 16-bit PCM WAV file that any browser can play."""

    @staticmethod
    def encode(channels: Sequence[Sequence[float]], sample_rate_hz: int) -> bytes:
        """One or more equally long channels (left first) as WAV bytes; samples beyond -1..1 are clipped."""
        if not channels or len({len(channel) for channel in channels}) != 1:
            raise ValueError("Give at least one channel, all of the same length")
        frames = np.clip(np.asarray(channels, dtype=np.float64).T, -1.0, 1.0)  # interleaved: one row per frame
        pcm = np.round(frames * 32767).astype("<i2")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(len(channels))
            wav.setsampwidth(2)
            wav.setframerate(sample_rate_hz)
            wav.writeframes(pcm.tobytes())
        return buffer.getvalue()
