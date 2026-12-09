"""Run the dashboard: ``python -m leak_detector`` or ``leak-detector``."""

import argparse
import logging

import uvicorn

from leak_detector.app_builder import AppBuilder


def main() -> None:
    """Command-line entry point: parse --host/--port/--seed and serve the dashboard with uvicorn."""
    parser = argparse.ArgumentParser(description="Acoustic leak detector demo dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--seed", type=int, default=None, help="Seed the random event generator")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = AppBuilder(seed=args.seed).build()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
