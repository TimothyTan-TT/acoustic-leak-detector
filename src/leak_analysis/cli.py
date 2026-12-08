"""Command line entry point: ``leak-analysis-train``."""

import argparse
import os
from pathlib import Path

from leak_analysis.leak_analyzer import LeakAnalyzer
from leak_analysis.model.model_trainer import ModelTrainer


def main(argv: list[str] | None = None) -> int:
    """Train a model on simulated data, print its report and save it."""
    parser = argparse.ArgumentParser(description="Train the acoustic leak classifier.")
    parser.add_argument("--events", type=int, default=2000, help="simulated events to generate")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(os.environ.get(LeakAnalyzer.MODEL_PATH_ENV, LeakAnalyzer.DEFAULT_MODEL_PATH)),
    )
    parser.add_argument("--min-accuracy", type=float, default=0.0, help="exit with an error below this accuracy")
    args = parser.parse_args(argv)
    model, report = ModelTrainer(n_events=args.events, seed=args.seed).train()
    print(report.to_text())
    model.save(args.output)
    print(f"\nSaved model to {args.output}")
    if report.info.validation_accuracy < args.min_accuracy:
        print(f"Validation accuracy is below the required {args.min_accuracy:.2f}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
