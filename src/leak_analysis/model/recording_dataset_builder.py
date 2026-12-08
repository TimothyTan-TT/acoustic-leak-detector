"""Turns labelled real recordings into weighted training rows."""

from collections.abc import Sequence

import numpy as np

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.domain.sensor_reading import SensorReading
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.model.labelled_dataset import LabelledDataset
from leak_analysis.recordings.audio_clip import AudioClip
from leak_analysis.recordings.clip_segmenter import ClipSegmenter


class RecordingDatasetBuilder:
    """Slices each recording into 1 s clips, like the simulated ones, and labels every slice.

    Slices that look like a sensor fault (silent, clipped) are skipped. Every
    slice gets ``weight`` so real recordings count more than simulated events.
    """

    def __init__(
        self,
        feature_builder: EventFeatureBuilder,
        fault_detector: SensorFaultDetector,
        segmenter: ClipSegmenter | None = None,
    ) -> None:
        self._feature_builder = feature_builder
        self._fault_detector = fault_detector
        self._segmenter = segmenter or ClipSegmenter()

    def build(self, recordings: Sequence[tuple[LabelledRecording, AudioClip]], weight: float) -> LabelledDataset:
        """Return one row per usable slice; an empty dataset if there are none."""
        rows: list[np.ndarray] = []
        labels: list[str] = []
        intensities: list[float] = []
        groups: list[str] = []
        for record, clip in recordings:
            for segment in self._segmenter.split(clip.samples, clip.sample_rate_hz):
                reading = SensorReading(
                    sensor_id=record.recording_id,
                    position_m=0.0,
                    sample_rate_hz=clip.sample_rate_hz,
                    samples=segment.tolist(),
                )
                if len(segment) < 512 or self._fault_detector.detect(reading) is not None:
                    continue
                rows.append(self._feature_builder.build([reading]))
                labels.append(record.label.value)
                intensities.append(record.intensity)
                groups.append(record.recording_id)
        n_features = len(self._feature_builder.feature_names)
        return LabelledDataset(
            features=np.vstack(rows) if rows else np.empty((0, n_features)),
            labels=np.array(labels, dtype=str),
            intensities=np.array(intensities, dtype=np.float64),
            weights=np.full(len(rows), weight, dtype=np.float64),
            groups=np.array(groups, dtype=str),
        )
