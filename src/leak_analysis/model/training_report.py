"""Results of training and validating a model."""

from pydantic import BaseModel, ConfigDict

from leak_analysis.model.model_info import ModelInfo


class TrainingReport(BaseModel):
    """Validation metrics for a freshly trained model."""

    model_config = ConfigDict(frozen=True)

    info: ModelInfo
    class_names: list[str]
    confusion_matrix: list[list[int]]
    per_class_recall: dict[str, float]

    def to_text(self) -> str:
        """Readable report for the command line."""
        width = max(len(name) for name in self.class_names) + 2
        lines = [
            f"Model: {self.info.model_type}",
            f"Training samples: {self.info.n_training_samples}",
            f"Validation accuracy (simulated events): {self.info.validation_accuracy:.3f}",
            f"Real recordings used: {self.info.n_real_recordings}",
            "Validation accuracy (real recordings): "
            + (
                "not measured (too few recordings)"
                if self.info.real_validation_accuracy is None
                else f"{self.info.real_validation_accuracy:.3f}"
            ),
            f"Intensity mean absolute error (leaks): {self.info.intensity_mae:.3f}",
            "",
            "Confusion matrix (rows: true, columns: predicted)",
            " " * width + "".join(name[:12].rjust(14) for name in self.class_names),
        ]
        for name, row in zip(self.class_names, self.confusion_matrix, strict=True):
            lines.append(name.ljust(width) + "".join(str(v).rjust(14) for v in row))
        lines.append("")
        lines += [f"Recall {name}: {value:.3f}" for name, value in self.per_class_recall.items()]
        return "\n".join(lines)
