"""Trains and validates the leak classifier on simulated and real recordings."""

from collections.abc import Sequence
from datetime import UTC, datetime

import numpy as np
from numpy.typing import NDArray
from sklearn.metrics import accuracy_score, confusion_matrix, mean_absolute_error
from sklearn.model_selection import GroupShuffleSplit, train_test_split

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.model.labelled_dataset import LabelledDataset
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.model.model_info import ModelInfo
from leak_analysis.model.recording_dataset_builder import RecordingDatasetBuilder
from leak_analysis.model.training_data_generator import TrainingDataGenerator
from leak_analysis.model.training_report import TrainingReport
from leak_analysis.recordings.audio_clip import AudioClip


class ModelTrainer:
    """Trains on simulated events plus any labelled real recordings.

    Each slice of a real recording weighs ``real_weight`` times a simulated
    event. Simulated events also fade as real recordings accumulate: their
    weight halves once there are ``SIMULATED_HALF_WEIGHT_AT`` recordings.
    With at least ``MIN_RECORDINGS_TO_VALIDATE`` recordings, a quarter of them
    are held back to measure accuracy on real sound; the final model is then
    retrained with all of them.
    """

    SIMULATED_HALF_WEIGHT_AT = 50
    MIN_RECORDINGS_TO_VALIDATE = 8

    def __init__(
        self,
        n_events: int = 2000,
        n_estimators: int = 200,
        seed: int = 42,
        recordings: Sequence[tuple[LabelledRecording, AudioClip]] = (),
        real_weight: float = 5.0,
    ) -> None:
        if n_events < 40:
            raise ValueError("need at least 40 events to train and validate")
        if real_weight <= 0:
            raise ValueError("real_weight must be positive")
        self._n_events = n_events
        self._n_estimators = n_estimators
        self._seed = seed
        self._recordings = list(recordings)
        self._real_weight = real_weight

    def train(self) -> tuple[LeakClassifier, TrainingReport]:
        """Return a trained classifier and its validation report."""
        feature_builder = EventFeatureBuilder()
        fault_detector = SensorFaultDetector()
        simulated = TrainingDataGenerator(feature_builder, fault_detector, seed=self._seed).generate(self._n_events)
        n_real = len(self._recordings)
        simulated = LabelledDataset(
            features=simulated.features,
            labels=simulated.labels,
            intensities=simulated.intensities,
            weights=np.full(len(simulated), self.SIMULATED_HALF_WEIGHT_AT / (self.SIMULATED_HALF_WEIGHT_AT + n_real)),
        )
        real = RecordingDatasetBuilder(feature_builder, SensorFaultDetector.for_recordings()).build(
            self._recordings, self._real_weight
        )
        sim_train_idx, sim_test_idx = train_test_split(
            np.arange(len(simulated)), test_size=0.25, random_state=self._seed, stratify=simulated.labels
        )
        sim_train, sim_test = simulated.subset(sim_train_idx), simulated.subset(sim_test_idx)
        real_train, real_test = self._split_real(real)

        model = self._fit(sim_train.concat(real_train))
        real_accuracy = self._real_accuracy(model, real_test) if len(real_test) else None
        if len(real_test):
            model = self._fit(sim_train.concat(real))
        report = self._evaluate(model, sim_test, len(sim_train) + len(real), n_real, real_accuracy)
        model.info = report.info
        return model, report

    def _fit(self, dataset: LabelledDataset) -> LeakClassifier:
        """Train a fresh classifier with this trainer's settings."""
        model = LeakClassifier(n_estimators=self._n_estimators, seed=self._seed)
        model.fit(dataset)
        return model

    def _split_real(self, real: LabelledDataset) -> tuple[LabelledDataset, LabelledDataset]:
        """Hold back a quarter of the real recordings (whole files, never slices) for testing, once there are enough."""
        empty = real.subset(np.arange(0))
        if len(np.unique(real.groups)) < self.MIN_RECORDINGS_TO_VALIDATE:
            return real, empty
        splitter = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=self._seed)
        train_idx, test_idx = next(splitter.split(real.features, real.labels, real.groups))
        return real.subset(train_idx), real.subset(test_idx)

    @staticmethod
    def _real_accuracy(model: LeakClassifier, test: LabelledDataset) -> float:
        """Share of held-back real recordings classified correctly, averaging each recording's slices."""
        correct = []
        for group in np.unique(test.groups):
            rows: NDArray[np.intp] = np.flatnonzero(test.groups == group)
            prediction = model.predict_average(test.features[rows])
            correct.append(prediction.label.value == test.labels[rows[0]])
        return float(np.mean(correct))

    def _evaluate(
        self,
        model: LeakClassifier,
        test: LabelledDataset,
        n_train: int,
        n_real: int,
        real_accuracy: float | None,
    ) -> TrainingReport:
        """Score the model on held-out simulated data and build the training report."""
        names = [kind.value for kind in LeakKind]
        predicted = model.predict_labels(test.features)
        matrix = confusion_matrix(test.labels, predicted, labels=names)
        leaks = np.isin(test.labels, [LeakKind.SMALL_LEAK.value, LeakKind.LARGE_LEAK.value])
        mae = float(
            mean_absolute_error(
                test.intensities[leaks],
                np.clip(model.predict_intensities(test.features[leaks]), 0, 1),
            )
        )
        recall = {name: float(matrix[i, i] / max(int(matrix[i].sum()), 1)) for i, name in enumerate(names)}
        info = ModelInfo(
            model_type="RandomForestClassifier + RandomForestRegressor",
            class_names=names,
            n_features=int(test.features.shape[1]),
            n_training_samples=n_train,
            validation_accuracy=float(accuracy_score(test.labels, predicted)),
            intensity_mae=mae,
            trained_at=datetime.now(UTC),
            seed=self._seed,
            n_real_recordings=n_real,
            real_validation_accuracy=real_accuracy,
        )
        return TrainingReport(
            info=info,
            class_names=names,
            confusion_matrix=matrix.astype(int).tolist(),
            per_class_recall=recall,
        )
