"""Trains and validates the leak classifier on simulated data."""

from datetime import UTC, datetime

import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, mean_absolute_error
from sklearn.model_selection import train_test_split

from leak_analysis.diagnostics.sensor_fault_detector import SensorFaultDetector
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.features.event_feature_builder import EventFeatureBuilder
from leak_analysis.model.labelled_dataset import LabelledDataset
from leak_analysis.model.leak_classifier import LeakClassifier
from leak_analysis.model.model_info import ModelInfo
from leak_analysis.model.training_data_generator import TrainingDataGenerator
from leak_analysis.model.training_report import TrainingReport
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


class ModelTrainer:
    """Generates simulated data, trains a model and measures it on held-out data."""

    def __init__(self, n_events: int = 2000, n_estimators: int = 200, seed: int = 42) -> None:
        if n_events < 40:
            raise ValueError("need at least 40 events to train and validate")
        self._n_events = n_events
        self._n_estimators = n_estimators
        self._seed = seed

    def train(self) -> tuple[LeakClassifier, TrainingReport]:
        """Return a trained classifier and its validation report."""
        generator = TrainingDataGenerator(
            synthesizer=WaveformSynthesizer(seed=self._seed),
            feature_builder=EventFeatureBuilder(),
            fault_detector=SensorFaultDetector(),
            seed=self._seed,
        )
        dataset = generator.generate(self._n_events)
        train_idx, test_idx = train_test_split(
            np.arange(len(dataset)),
            test_size=0.25,
            random_state=self._seed,
            stratify=dataset.labels,
        )
        model = LeakClassifier(n_estimators=self._n_estimators, seed=self._seed)
        model.fit(self._subset(dataset, train_idx))
        report = self._evaluate(model, self._subset(dataset, test_idx), len(train_idx))
        model.info = report.info
        return model, report

    @staticmethod
    def _subset(dataset: LabelledDataset, idx: np.ndarray) -> LabelledDataset:
        return LabelledDataset(
            features=dataset.features[idx],
            labels=dataset.labels[idx],
            intensities=dataset.intensities[idx],
        )

    def _evaluate(self, model: LeakClassifier, test: LabelledDataset, n_train: int) -> TrainingReport:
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
        )
        return TrainingReport(
            info=info,
            class_names=names,
            confusion_matrix=matrix.astype(int).tolist(),
            per_class_recall=recall,
        )
