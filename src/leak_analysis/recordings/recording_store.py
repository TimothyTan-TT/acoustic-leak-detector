"""Keeps labelled recordings on disk as WAV plus JSON metadata."""

import logging
import os
import threading
import uuid
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.recordings.audio_clip import AudioClip

logger = logging.getLogger(__name__)


class RecordingStore:
    """Saves, lists, loads and deletes labelled recordings in one directory.

    Each recording is ``<id>.wav`` (16-bit mono at the analysis rate) and
    ``<id>.json`` (its :class:`LabelledRecording`).
    """

    DIR_ENV = "LEAK_ANALYSIS_RECORDINGS_DIR"
    DEFAULT_DIR = Path.home() / ".local" / "share" / "leak_analysis" / "recordings"

    def __init__(self, root: Path) -> None:
        self._root = root
        self._lock = threading.Lock()

    @classmethod
    def default(cls) -> "RecordingStore":
        """Store in ``LEAK_ANALYSIS_RECORDINGS_DIR`` or the default folder."""
        return cls(Path(os.environ.get(cls.DIR_ENV, cls.DEFAULT_DIR)))

    @property
    def root(self) -> Path:
        """Folder holding the recordings."""
        return self._root

    def save(
        self,
        clip: AudioClip,
        label: LeakKind,
        *,
        intensity: float | None = None,
        noise_source: NoiseSource | None = None,
        sensor_id: str | None = None,
        pipe_id: str | None = None,
        original_filename: str = "",
        notes: str = "",
    ) -> LabelledRecording:
        """Store a clip with its label and return the saved metadata."""
        record = LabelledRecording(
            recording_id=uuid.uuid4().hex,
            label=label,
            intensity=LabelledRecording.default_intensity(label) if intensity is None else intensity,
            noise_source=noise_source,
            sensor_id=sensor_id,
            pipe_id=pipe_id,
            original_filename=original_filename,
            notes=notes,
            sample_rate_hz=clip.sample_rate_hz,
            duration_s=clip.duration_s,
        )
        pcm = np.round(np.clip(clip.samples, -1.0, 1.0) * 32767).astype(np.int16)
        with self._lock:
            self._root.mkdir(parents=True, exist_ok=True)
            wavfile.write(self._wav_path(record.recording_id), clip.sample_rate_hz, pcm)
            # Write the metadata beside its final name and swap it in, so readers never see half a file.
            partial = self._root / f"{record.recording_id}.json.partial"
            partial.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            partial.replace(self._json_path(record.recording_id))
        return record

    def list_recordings(self) -> list[LabelledRecording]:
        """All stored recordings, oldest first."""
        if not self._root.exists():
            return []
        records: list[LabelledRecording] = []
        for path in self._root.glob("*.json"):
            if not self._wav_path(path.stem).exists():
                continue
            try:
                records.append(LabelledRecording.model_validate_json(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as error:
                logger.warning("Skipping unreadable recording metadata %s: %s", path.name, error)
        return sorted(records, key=lambda record: record.created_at)

    def load_clip(self, recording_id: str) -> AudioClip:
        """Return the stored audio for a recording."""
        path = self._wav_path(self._checked(recording_id))
        if not path.exists():
            raise KeyError(recording_id)
        rate, pcm = wavfile.read(path)
        return AudioClip(
            samples=pcm.astype(np.float64) / 32768.0,
            sample_rate_hz=int(rate),
            original_sample_rate_hz=int(rate),
            original_channels=1,
        )

    def load_all(self) -> list[tuple[LabelledRecording, AudioClip]]:
        """Every stored recording with its audio."""
        loaded: list[tuple[LabelledRecording, AudioClip]] = []
        for record in self.list_recordings():
            try:
                loaded.append((record, self.load_clip(record.recording_id)))
            except (KeyError, OSError, ValueError) as error:
                # Deleted while we were reading, or a damaged WAV: train without it.
                logger.warning("Skipping recording %s: %r", record.recording_id, error)
        return loaded

    def delete(self, recording_id: str) -> bool:
        """Remove a recording; return whether it existed."""
        recording_id = self._checked(recording_id)
        with self._lock:
            existed = self._wav_path(recording_id).exists()
            self._wav_path(recording_id).unlink(missing_ok=True)
            self._json_path(recording_id).unlink(missing_ok=True)
        return existed

    @staticmethod
    def _checked(recording_id: str) -> str:
        """Return the id if it is 32 hex characters, else raise KeyError, so ids can't reach outside the folder."""
        if len(recording_id) != 32 or any(c not in "0123456789abcdef" for c in recording_id):
            raise KeyError(recording_id)
        return recording_id

    def _wav_path(self, recording_id: str) -> Path:
        """Path of a recording's audio file."""
        return self._root / f"{recording_id}.wav"

    def _json_path(self, recording_id: str) -> Path:
        """Path of a recording's label file."""
        return self._root / f"{recording_id}.json"
