# Acoustic Leak Detector (demo)

Software side of the AI acoustic water leak detector hackathon concept. There is no
hardware: a simulator plays the part of clamp-on pipe sensors in a small building.

- **Dashboard** (`src/leak_detector`): FastAPI web app. Sensors are drawn as bulbs
  joined by pipes. When a sound is detected, the closest sensor blinks red and the
  second blinks yellow; then the AI verdict appears (leak, false alarm or sensor
  fault), with confidence, intensity, severity, waveforms and a plain-language summary.
- **Simulator**: random events (leaks of varying intensity at random pipe positions,
  fan/tapping/running-water false alarms, sensor faults) or a configured event
  (type, pipe, position, intensity, optional sensor fault). Click a bulb to take a
  sensor offline; the next event on that pipe is then heard by the next sensor along.
- **Building editor**: click *Edit building* to move, add and delete sensors and pipes,
  rename them and set pipe lengths, generate a riser-and-branches block (floors, storey
  height, branch lengths), or copy/paste the layout as JSON. Saved layouts persist to
  `LEAK_DETECTOR_LAYOUT_PATH` (default `~/.config/leak_detector/layout.json`).
- **AI analysis** (`src/leak_analysis`): waveform synthesis, a sound classifier
  trained on synthetic clips, cross-correlation localisation, intensity and severity,
  and a summary written by Claude when `ANTHROPIC_API_KEY` is set (template otherwise).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
leak-analysis-train          # optional: trains the model up front (otherwise on first start)
leak-detector                # http://127.0.0.1:8000
```

Set `ANTHROPIC_API_KEY` for Claude-written summaries. Or with Docker:

```bash
docker build -t leak-detector . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY leak-detector
```

## Develop

```bash
ruff check src tests && ruff format --check src tests
mypy src tests
pytest --cov
```

Conventions: one class per file, typed throughout (`mypy --strict`), pydantic models
at the API boundary, the dashboard talks to the analysis engine only through the
`AnalysisGateway` protocol (tests use a fake).

## CI/CD

`.github/workflows/ci.yml` runs on every push and pull request:
lint + format check, strict type check, tests with coverage (Python 3.12 and 3.13,
fails under 80%), then builds the Docker image and smoke-tests it. Pushes to `main`
also publish the image to GitHub Container Registry.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/network` | Sensors, pipes and sensor status |
| PUT | `/api/sensors/{id}/status` | `{"status": "ok" \| "offline"}` |
| POST | `/api/simulations` | Run an event; empty body = random |
| POST | `/api/events/{id}/summary` | AI summary for an event |
| GET | `/api/events` | Recent events |
| GET | `/api/model` | Classifier type and validation accuracy |
| GET / PUT | `/api/layout` | Read or replace the building layout (validated) |
| POST | `/api/layout/generate` | Generate a block from floors and pipe lengths |

## Assumptions (guesses to revisit)

- Demo building: 4 floors, riser with 12 m storeys, 15 m west branch, 18 m + 22 m east branch.
- A new pipe drawn in the editor defaults to 1 m per 20 drawing units; set the real length.
- Each event is heard by the two online sensors that bracket the pipe it happens on.
- The classifier is trained on the simulator's own synthetic sounds, so demo accuracy
  is optimistic; it needs real recordings before it means anything in the field.
