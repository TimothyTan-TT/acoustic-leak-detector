# Acoustic Leak Detector (demo)

Software side of the AI acoustic water leak detector hackathon concept. There is no
hardware: a simulator plays the part of clamp-on pipe sensors in a small building

- **Dashboard** (`src/leak_detector`): FastAPI web app. Sensors are drawn as bulbs
  joined by pipes. When a sound is detected, the closest sensor blinks red and the
  second blinks yellow; then the AI verdict appears (leak, false alarm or sensor
  fault), with confidence, intensity, severity, waveforms and a plain-language summary.
- **Simulator**: random events (leaks of varying intensity at random pipe positions,
  fan/tapping/running-water false alarms, sensor faults) or a configured event
  (type, pipe, position, intensity, optional sensor fault). Click a bulb to take a
  sensor offline; the next event on that pipe is then heard by the next sensor along.
- **Conditions and water loss** (merged from a teammate's simulator): click a pipe to
  place an event, choose copper or uPVC pipe, add pump/traffic/aircon noise, compare the
  AI with a simple loudness alarm, view octave-band spectra, and watch active leaks lose
  water (litres and cost at an assumed S$1.50/m³) until you repair them. Pipes without
  two working sensors show as coverage gaps.
- **Tabs**: *Building map*, *Water use*, *Sensors* and *Events & AI*. The building clock and
  every active leak, with how long it has been running, stay in the top bar on all tabs.
  Each red leak dot also shows its running time; click it to repair, and the AI estimate
  (dashed outline), the dotted ring at the simulated source and the blinking sensors clear with it.
- **Tap leaks and extreme noise**: about a third of random leaks happen at a tap (or pick a
  tap under *Configure*, or just click a tap on the map); the leak is drawn on the tap. Every
  tap is labelled with its unit (`#02-05` = level 2, unit 5), as in the Tap list and reports. *Thunderstorm*, *Lightning* and
  *Earthquake* events are loud, reach every sensor at once through the structure, and should
  be judged false alarms; a strong earthquake (intensity 0.6+) also cracks one or two pipes.
- **Risers and pumps**: the default building is a 4-storey block with two risers (wings A and B)
  fed from a pump header, and a duty/standby pump pair, as is usual in Singapore blocks. Click a
  pump to swap which one runs; water flow and floor pressures follow the duty pump. Pumps piped
  to the same header form a *pump set* that runs one duty pump; a building can have several sets
  (zones), each with its own duty and standby.
- **Alerts and pump failures**: the top bar shows sensor faults, offline sensors, low battery
  (below 20%) and weak signal (below -85 dBm) on every tab, with a count on the *Sensors* tab.
  A *Pump failure* event (in random and auto events, about 1 in 25, or under *Configure*) breaks
  the running pump: the standby pump takes over and an alert fires; if no working pump is left
  the building has no water (0 bar, no flow). With several pump sets (zones), any running pump can fail; a zone
  whose pumps have all failed gets no water (its taps run dry) while the others carry on. Click a failed pump (✕) to
  repair it.
- **Controls**: click the building clock to set any time of day (flow history and the night-flow
  check restart from there). *Reset totals* zeroes water lost, cost and the leak heatmap while
  leaks keep running; *Clear log* empties the event log. On the *Sensors* tab, set any
  sensor's battery, signal and state (listening, offline, fault) by hand, or put it back to automatic.
  *Replace battery* (on the Sensors tab, on each low-battery row, and next to the top-bar *Low
  battery* alert) puts in a fresh battery at 100%.
- **Live view**: animated water flows along the pipes from the pump, faster and brighter
  on the path feeding each active leak. A leak history heatmap shades pipes by how many
  leaks they have had. A simulated live feed (`/api/telemetry`) streams every second:
  supply vs metered flow over the last three building hours (the gap is water lost),
  per-sensor leak-band level and leak probability, and sensor health (battery, signal,
  last heard, faults). The feed is made up by `TelemetrySimulator`; there is no hardware.
- **Night-flow check**: the feed runs a building clock (opens at 21:00; 1 s = 1 building
  minute) with near-zero demand overnight. Between 2 and 4 AM, if supply flow never drops
  below 0.4 L/min, the check reports a probable leak, the same minimum-night-flow idea
  utilities use on district meters.
- **Taps**: tap outlets are part of the building layout (`taps`: id, label, pipe and position
  along it). Click a tap to turn it on or off; taps you have not touched open and close to
  match metered use, and *Taps back to automatic* hands them all back. In the editor, *Add
  tap* puts one on a pipe, drag a tap to move it, and Delete removes it. Layouts saved
  before taps existed get two taps on each branch pipe.
- **Water use**: every tap runs on its own, minute by minute, following a daily demand profile:
  near zero overnight, a morning rush (showers) and a bigger evening one, steady daytime use.
  Each household uses a little more or less than average and draws a different flow each time
  (3 to 9 L/min). The *Water use* card picks a pattern (weekday, weekend, quiet) or sets usage
  level, peak times and peak height by hand, and previews the expected use for each hour.
- **Pipe materials**: each pipe is copper or uPVC (layout field `material`, default copper;
  the generated block uses copper risers and uPVC branches). The map colours pipes by
  material, the editor sets it per pipe, and simulations use the pipe's own material
  unless you override it under *Pipe material*.
- **Building editor**: click *Edit building* to move, add and delete sensors and pipes,
  rename them and set pipe lengths, generate a riser-and-branches block (floors, storey
  height, branch lengths, risers 1-3, pumps 1-3), or copy/paste the layout as JSON. *Floor tools*
  copy a whole floor (sensors, pipes, taps) any number of times, renumbering ids and units and
  joining the risers, and *Add riser* adds a wing with its base node, branches and units, a set gap (editable) to the right of the last
  wing or to the left of the first (the building shifts right to make room). A new riser is fed from the existing pump
  header; tick *Own pumps* to give it a separate zone with its own header and duty/standby pair.
  *Add pump* places a header with a duty/standby pair (or, if a header exists, adds a standby pump to it); select a
  pump to set it on standby (each pump set always runs exactly one pump). Dragging a sensor leaves the taps on its
  pipes where they are, and a sensor can't be dropped on top of another. Floor and riser tools refuse a change that
  would pass the building limits (200 sensors, 400 pipes, 800 taps, 4000 px drawing) and leave the draft as it was.
  Save warns once if part of the building isn't piped to any pump. *Snap* (on by default) lines dragged
  sensors up with other sensors, else a 10 px grid, and moves taps in 5% steps; hold Alt to place freely. Quick adds: *+ Floor on top* /
  *− Top floor*; the sensor tool dropped on a pipe splits it (taps stay put), and on an empty
  spot pipes the new sensor to the nearest one; new sensors and taps are named after their
  floor and unit; a selected pipe can *Spread evenly* N taps, and *Add taps to branches
  without any* fills every empty branch. Saved layouts persist to
  `LEAK_DETECTOR_LAYOUT_PATH` (default `~/.config/leak_detector/layout.json`).
- **Recordings**: upload a WAV file (any sample rate, mono or stereo, up to 20 MB and
  30 s used) to get the same AI verdict, spectrum, waveform and summary as a simulated
  event. Or label it (small or large leak with an intensity, background noise, or no
  leak) and press *Retrain AI*: the model retrains in the background on simulated sound
  plus every saved recording and is swapped in when done. Each 1 s slice of a real
  recording weighs 5x a simulated event, and simulated events count half as much once
  50 recordings are saved. With 8 or more recordings, a quarter are held back to report
  accuracy on real sound. Recordings are kept in `LEAK_ANALYSIS_RECORDINGS_DIR`
  (default `~/.local/share/leak_analysis/recordings`) and `leak-analysis-train` uses
  them too (`--simulated-only` to skip). Python app only; the browser demo hides it.
- **AI analysis** (`src/leak_analysis`): waveform synthesis, a sound classifier
  trained on synthetic clips (including pump, traffic and aircon noise, and pipes from
  copper to uPVC), cross-correlation localisation, intensity and severity,
  and a summary written by Claude when `ANTHROPIC_API_KEY` is set (template otherwise).

## Run it

Needs Python 3.12 or newer (`python --version`).

The repository is private, so sign in to GitHub before cloning: run `gh auth login`
(GitHub CLI) or use GitHub Desktop, then:

```bash
git clone https://github.com/TimothyTan-TT/acoustic-leak-detector.git
cd acoustic-leak-detector
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
leak-analysis-train          # optional: trains the model up front (otherwise on first start)
leak-detector                # open http://127.0.0.1:8000
```

Windows (Command Prompt or PowerShell). This calls the venv's programs directly, so there
is no activation step and no need to change PowerShell's execution policy:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\leak-analysis-train
.venv\Scripts\leak-detector
```

Then open http://127.0.0.1:8000. If `py` is not found, use `python -m venv .venv` (check
`python --version` shows 3.12 or newer).

Avoid keeping the project in a OneDrive (or Dropbox) folder: syncing can lock files in
`.venv` and cause permission errors. Pause syncing or move the folder, for example to
`C:\dev\acoustic-leak-detector`.

Using Anaconda or Miniconda instead of a venv: skip the venv lines and install into a
conda env (a venv created from inside an active conda env is a common source of errors):

```bat
conda create -n leak-detector python=3.12 -y
conda activate leak-detector
pip install -e ".[dev]"
leak-detector
```

Troubleshooting:

- `source` is not a Windows command; use the Windows steps above.
- `Permission denied ... .venv\Scripts\python.exe`: a `.venv` from an earlier attempt is
  still in use (an open terminal, VS Code or antivirus). Close those, delete the `.venv`
  folder (`rmdir /s /q .venv` in cmd), run `conda deactivate` if a conda env is active, and
  create the venv again. Or use the conda steps above.
- `leak-detector` not found: run it as `.venv\Scripts\leak-detector` (Windows) or activate
  the environment first; `.venv\Scripts\python -m leak_detector` also works.

Set `ANTHROPIC_API_KEY` for Claude-written summaries (`set ANTHROPIC_API_KEY=...` in cmd,
`$env:ANTHROPIC_API_KEY="..."` in PowerShell, `export ANTHROPIC_API_KEY=...` elsewhere).
Or with Docker:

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
| GET / DELETE | `/api/leaks`, `/api/leaks/{id}` | Active leaks, water lost and leak counts per pipe; repair one or all |
| PUT | `/api/pumps/{id}/duty` | Run this pump and put the other pumps in its set on standby |
| POST | `/api/pumps/{id}/repair` | Repair a failed pump (back on standby, or running if none is) |
| PUT | `/api/taps/{id}/state` | `{"state": "auto" \| "on" \| "off"}` |
| GET / PUT | `/api/demand` | Water-use pattern: preset, usage %, peak times, peak height |
| POST | `/api/leaks/reset` | Reset water lost, cost and leak counts (active leaks keep running) |
| GET / PUT | `/api/clock` | Building time as `minute_of_day`; setting it restarts the flow history |
| PUT | `/api/sensors/{id}/health` | Set a sensor's `battery_pct` / `signal_dbm` by hand (`null` = automatic) |
| POST | `/api/sensors/{id}/battery` | Replace the battery: back to 100%, a hand-set battery level is dropped |
| POST | `/api/sensors/{id}/signal` | Fix the signal: back to a strong -60 dBm that drifts again, a hand-set signal is dropped |
| DELETE | `/api/sensors/health` | Put every sensor's battery and signal back to automatic |
| GET | `/api/telemetry` | Simulated live feed: sensor readings and health, supply vs metered flow |
| GET / PUT | `/api/layout` | Read or replace the building layout (validated) |
| POST | `/api/layout/generate` | Generate a block from floors and pipe lengths (a draft: save it with `PUT /api/layout`) |
| POST | `/api/recordings/analyse?sensor_id=&pipe_id=` | Analyse a WAV file sent as the raw body (`Content-Type: audio/wav`) |
| POST | `/api/recordings/analyses/{id}/summary` | AI summary for an analysed recording |
| GET / POST | `/api/recordings` | List labelled recordings; save one (`?label=&intensity=&noise_source=&filename=`, WAV body) |
| DELETE | `/api/recordings/{id}` | Delete a labelled recording |
| GET / POST | `/api/recordings/retrain` | Retraining status; start retraining in the background |

## Assumptions (guesses to revisit)

- Demo building: 4 floors, riser with 12 m storeys, 15 m west branch, 18 m + 22 m east branch.
- Leak flow is 0.5 to 15 L/min scaled by intensity; the demo clock runs one building minute per second.
- Any number of leaks can run at once. A leak in a zone with no water supply (its pumps have all failed) loses nothing until the supply returns.
- A sensor whose battery reaches 0% has no signal and hears nothing, like an offline sensor, until its battery is replaced.
- uPVC damps sound three times faster than copper; building noise levels are rough guesses.
- A new pipe drawn in the editor defaults to 1 m per 20 drawing units; set the real length.
- Each event is heard by the two online sensors that bracket the pipe it happens on.
- The classifier is trained on the simulator's own synthetic sounds, so demo accuracy
  is optimistic; it needs real recordings before it means anything in the field.
- Uploaded recordings are treated as one sensor at the recording's own gain. Very quiet
  recordings can be flagged as a detached sensor and clipped ones as spikes. A phone
  held against a pipe is not a clamp-on sensor, so real verdicts need labelled real
  recordings before they can be trusted.
- The model hears absolute level (loudness is one of its features), so recorder gain
  matters: in a check on simulated files, accuracy fell from about 90% to 54% when the
  same files were 20 dB louder. Intensity is mostly loudness, so it is only meaningful
  for a calibrated sensor. Labelled recordings from the same sensor and gain fix both.
- The analysis flags files that distort what the model hears: 8-bit files (their
  rounding noise sounds like a small leak's hiss), float files beyond -1..1, sample
  rates under 8 kHz, and files longer than 30 s. A recording that is silent or clipped
  throughout cannot be saved for training, since training would skip all of it.
