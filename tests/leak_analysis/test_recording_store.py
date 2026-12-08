from pathlib import Path

import numpy as np
import pytest

from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.recordings.audio_clip import AudioClip
from leak_analysis.recordings.recording_store import RecordingStore


def _clip() -> AudioClip:
    samples = 0.1 * np.sin(np.arange(8000) / 3.0)
    return AudioClip(samples=samples, sample_rate_hz=8000, original_sample_rate_hz=48000, original_channels=2)


def test_save_list_load_delete(tmp_path: Path) -> None:
    store = RecordingStore(tmp_path / "recs")
    assert store.list_recordings() == []
    record = store.save(_clip(), LeakKind.LARGE_LEAK, sensor_id="S1", original_filename="riser.wav")
    assert record.intensity == 0.75
    assert store.list_recordings() == [record]
    loaded = store.load_clip(record.recording_id)
    assert np.allclose(loaded.samples, _clip().samples, atol=1e-4)
    assert [r for r, _ in store.load_all()] == [record]
    assert store.delete(record.recording_id)
    assert not store.delete(record.recording_id)
    assert store.list_recordings() == []


def test_rejects_unsafe_ids(tmp_path: Path) -> None:
    store = RecordingStore(tmp_path)
    with pytest.raises(KeyError):
        store.load_clip("../../secret")
    with pytest.raises(KeyError):
        store.delete("not-an-id")


def test_default_uses_environment(isolated_recordings: Path) -> None:
    assert RecordingStore.default().root == isolated_recordings


def test_damaged_metadata_and_vanished_audio_are_skipped(tmp_path: Path) -> None:
    store = RecordingStore(tmp_path / "recs")
    good = store.save(_clip(), LeakKind.NO_LEAK)
    broken = store.save(_clip(), LeakKind.SMALL_LEAK)
    (tmp_path / "recs" / f"{broken.recording_id}.json").write_text("", encoding="utf-8")
    assert store.list_recordings() == [good]
    gone = store.save(_clip(), LeakKind.LARGE_LEAK)
    (tmp_path / "recs" / f"{gone.recording_id}.wav").write_bytes(b"not a wav")
    assert [r for r, _ in store.load_all()] == [good]
    assert not list((tmp_path / "recs").glob("*.partial"))
