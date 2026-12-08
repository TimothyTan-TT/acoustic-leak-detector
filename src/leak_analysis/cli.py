"""Command line entry point: ``leak-analysis-train``."""

import argparse
import os
from pathlib import Path

from leak_analysis.leak_analyzer import LeakAnalyzer
from leak_analysis.model.model_trainer import ModelTrainer
from leak_analysis.recordings.recording_store import RecordingStore


def main(argv: list[str] | None = None) -> int:
    """Train a model on simulated data plus labelled recordings, print its report and save it."""
    parser = argparse.ArgumentParser(description="Train the acoustic leak classifier.")
    parser.add_argument("--events", type=int, default=2000, help="simulated events to generate")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(os.environ.get(LeakAnalyzer.MODEL_PATH_ENV, LeakAnalyzer.DEFAULT_MODEL_PATH)),
    )
    parser.add_argument("--min-accuracy", type=float, default=0.0, help="exit with an error below this accuracy")
    parser.add_argument(
        "--recordings",
        type=Path,
        default=RecordingStore.default().root,
        help="folder of labelled recordings to learn from (skipped if missing)",
    )
    parser.add_argument("--simulated-only", action="store_true", help="ignore labelled recordings")
    args = parser.parse_args(argv)
    recordings = [] if args.simulated_only else RecordingStore(args.recordings).load_all()
    model, report = ModelTrainer(n_events=args.events, seed=args.seed, recordings=recordings).train()
    print(report.to_text())
    model.save(args.output)
    print(f"\nSaved model to {args.output}")
    if report.info.validation_accuracy < args.min_accuracy:
        print(f"Validation accuracy is below the required {args.min_accuracy:.2f}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
