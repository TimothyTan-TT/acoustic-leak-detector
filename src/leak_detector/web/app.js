// Dashboard for the acoustic leak detector demo. Plain ES module, no build step.

const SVG_NS = "http://www.w3.org/2000/svg";
const ANALYSIS_REVEAL_MS = 1400; // pause so the operator sees detection before the AI verdict
const BULB_RADIUS = 11;

const state = {
  network: null,
  sensors: new Map(),
  pipes: new Map(),
  alert: null, // { primary, secondary, phase: "detected" | "leak" | "calm" }
  markers: null, // { estimate, truth, calm }
  activePipeIds: new Set(),
  busy: false,
  autoTimer: null,
  log: [],
};

const $ = (selector) => document.querySelector(selector);

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep status text */
    }
    throw new Error(detail);
  }
  return response.json();
}

function svg(tag, attrs = {}, parent = null) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  if (parent) parent.appendChild(el);
  return el;
}

function setNetwork(network) {
  state.network = network;
  state.sensors = new Map(network.sensors.map((s) => [s.sensor_id, s]));
  state.pipes = new Map(network.pipes.map((p) => [p.pipe_id, p]));
  draw();
}

function pointOn(location) {
  const pipe = state.pipes.get(location.pipe_id);
  const a = state.sensors.get(pipe.start_sensor_id);
  const b = state.sensors.get(pipe.end_sensor_id);
  const t = Math.min(Math.max(location.offset_m / pipe.length_m, 0), 1);
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

function bulbClass(sensor) {
  const alert = state.alert;
  if (alert && sensor.status !== "offline") {
    if (sensor.sensor_id === alert.primary) {
      if (alert.phase === "detected") return "alert-red";
      if (alert.phase === "leak") return "alert-red";
    }
    if (sensor.sensor_id === alert.secondary) {
      if (alert.phase === "detected") return "alert-yellow";
      if (alert.phase === "leak") return "alert-yellow";
    }
  }
  return sensor.status;
}

function draw() {
  const root = $("#network");
  root.replaceChildren();
  const pipesLayer = svg("g", {}, root);
  const labelLayer = svg("g", {}, root);
  const markerLayer = svg("g", {}, root);
  const bulbLayer = svg("g", {}, root);

  const floors = new Map();
  for (const sensor of state.network.sensors) {
    const match = sensor.sensor_id.match(/^L(\d+)-/);
    if (match) floors.set(match[1], sensor.y);
  }
  for (const [floor, y] of floors) {
    svg("text", { x: 20, y: y + 4, class: "floor-label" }, labelLayer).textContent = `Level ${floor}`;
  }

  for (const pipe of state.network.pipes) {
    const a = state.sensors.get(pipe.start_sensor_id);
    const b = state.sensors.get(pipe.end_sensor_id);
    const active = state.activePipeIds.has(pipe.pipe_id) ? " active" : "";
    svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: `pipe${active}` }, pipesLayer);
    const hit = svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "pipe-hit" }, pipesLayer);
    svg("title", {}, hit).textContent = `${pipe.label} · ${pipe.length_m} m (${pipe.pipe_id})`;
  }

  if (state.markers) {
    const { estimate, truth, calm } = state.markers;
    if (truth) {
      const p = pointOn(truth);
      const ring = svg("circle", { cx: p.x, cy: p.y, r: 9, class: "marker-truth" }, markerLayer);
      svg("title", {}, ring).textContent = "Simulated source (ground truth)";
    }
    if (estimate) {
      const p = pointOn(estimate);
      const size = 7;
      const diamond = svg(
        "polygon",
        {
          points: `${p.x},${p.y - size} ${p.x + size},${p.y} ${p.x},${p.y + size} ${p.x - size},${p.y}`,
          class: `marker-estimate${calm ? " calm" : ""}`,
        },
        markerLayer,
      );
      svg("title", {}, diamond).textContent = "Estimated source position (cross-correlation)";
    }
  }

  for (const sensor of state.network.sensors) {
    const bulb = svg("circle", { cx: sensor.x, cy: sensor.y, r: BULB_RADIUS, class: `bulb ${bulbClass(sensor)}` }, bulbLayer);
    svg("title", {}, bulb).textContent = `${sensor.label} (${sensor.sensor_id}) · ${sensor.status}. Click to change.`;
    bulb.addEventListener("click", () => cycleSensor(sensor));
    svg("text", { x: sensor.x, y: sensor.y - 18, "text-anchor": "middle", class: "sensor-label" }, bulbLayer).textContent =
      sensor.sensor_id;
  }
}

async function cycleSensor(sensor) {
  const next = sensor.status === "ok" ? "offline" : "ok";
  try {
    setNetwork(await api(`/api/sensors/${encodeURIComponent(sensor.sensor_id)}/status`, {
      method: "PUT",
      body: JSON.stringify({ status: next }),
    }));
  } catch (error) {
    alertInPanel(`Could not change sensor: ${error.message}`);
  }
}

function pretty(label) {
  if (!label) return "unknown";
  return label.replaceAll("_", " ");
}

function percent(value) {
  return `${Math.round(value * 100)}%`;
}

function verdictOf(outcome) {
  const analysis = outcome.analysis;
  if (!analysis) return { kind: "unheard", text: "Not detected" };
  if (analysis.is_leak) return { kind: "leak", text: `Leak: ${pretty(analysis.label)}` };
  const quiet = analysis.label === null || analysis.label === "no_leak";
  if (analysis.sensor_faults.length > 0 && quiet) return { kind: "fault", text: "Sensor fault" };
  if (analysis.is_false_alarm) return { kind: "false-alarm", text: `False alarm: ${pretty(analysis.label)}` };
  return { kind: "false-alarm", text: "No leak" };
}

function expectedKind(eventType) {
  if (eventType === "leak") return "leak";
  if (eventType === "sensor_fault") return "fault";
  return "false-alarm";
}

function sensorName(id) {
  const sensor = state.sensors.get(id);
  return sensor ? `${sensor.label} (${id})` : id;
}

function describeLocation(location) {
  if (!location) return "n/a";
  const pipe = state.pipes.get(location.pipe_id);
  return `${location.offset_m.toFixed(1)} m from ${pipe.start_sensor_id} on ${pipe.label}`;
}

function alertInPanel(message) {
  const report = $("#report");
  report.className = "report";
  report.replaceChildren();
  const banner = document.createElement("div");
  banner.className = "banner unheard";
  banner.textContent = message;
  report.appendChild(banner);
}

function renderDetected(outcome) {
  const a = outcome.analysis;
  const report = $("#report");
  report.className = "report";
  report.innerHTML = `
    <div class="banner pending">Sound detected · AI analysing…
      <small>Closest: ${sensorName(a.primary_sensor_id)} · Second: ${sensorName(a.secondary_sensor_id)}</small>
    </div>`;
  appendWaveforms(report, outcome);
}

function renderReport(outcome) {
  const report = $("#report");
  report.className = "report";
  const verdict = verdictOf(outcome);
  const scenario = outcome.scenario;
  const analysis = outcome.analysis;

  const simulated = `${pretty(scenario.event_type)}${scenario.event_type === "sensor_fault" ? "" : ` at intensity ${scenario.intensity.toFixed(2)}`}${scenario.fault_kind ? ` + ${pretty(scenario.fault_kind)} on ${scenario.faulty_sensor_id}` : ""}`;

  if (!analysis) {
    report.innerHTML = `<div class="banner unheard">${verdict.text}<small>${outcome.note ?? ""}</small></div>
      <dl class="facts"><dt>Simulated</dt><dd>${simulated}</dd><dt>Where</dt><dd>${describeLocation(scenario.location)}</dd></dl>`;
    return;
  }

  const faults = analysis.sensor_faults.map((f) => `${f.sensor_id}: ${pretty(f.fault_kind)} (${f.detail})`).join("<br>") || "None";
  const probs = Object.entries(analysis.class_probabilities).sort((x, y) => y[1] - x[1]);
  const probRows = probs
    .map(([name, p], i) => `<div class="prob${i === 0 ? " top" : ""}"><span>${pretty(name)}</span><span class="bar"><span style="width:${(p * 100).toFixed(1)}%"></span></span><span class="val">${percent(p)}</span></div>`)
    .join("");
  const errorText = outcome.location_error_m == null ? "" : ` (error ${outcome.location_error_m.toFixed(1)} m)`;
  const leakFacts = analysis.is_leak
    ? `<dt>Intensity</dt><dd>${analysis.intensity.toFixed(2)}</dd><dt>Severity</dt><dd>${pretty(analysis.severity)}</dd>`
    : "";

  report.innerHTML = `
    <div class="banner ${verdict.kind}">${verdict.text}
      <small>Closest: ${sensorName(analysis.primary_sensor_id)} · Second: ${sensorName(analysis.secondary_sensor_id)}</small>
    </div>
    <dl class="facts">
      <dt>Confidence</dt><dd>${percent(analysis.confidence)}</dd>
      ${leakFacts}
      <dt>Estimated at</dt><dd>${describeLocation(analysis.estimated_location)}</dd>
      <dt>Simulated</dt><dd>${simulated}</dd>
      <dt>Actually at</dt><dd>${describeLocation(scenario.location)}${errorText}</dd>
      <dt>Sensor faults</dt><dd>${faults}</dd>
    </dl>
    ${probRows ? `<div class="probs">${probRows}</div>` : ""}
    <div class="summary" id="summary"><span class="muted">Writing AI summary…</span></div>`;
  appendWaveforms(report, outcome);
}

function appendWaveforms(container, outcome) {
  const analysis = outcome.analysis;
  const order = [analysis.primary_sensor_id, analysis.secondary_sensor_id].filter(Boolean);
  for (const id of Object.keys(analysis.waveforms)) if (!order.includes(id)) order.push(id);
  for (const id of order) {
    const samples = analysis.waveforms[id];
    if (!samples) continue;
    const colour = id === analysis.primary_sensor_id ? "#f85149" : id === analysis.secondary_sensor_id ? "#e3b341" : "#8b98a5";
    const wrap = document.createElement("div");
    wrap.className = "wave";
    wrap.innerHTML = `<div class="wave-title"><span class="dot" style="background:${colour}"></span>${sensorName(id)} · waveform</div>`;
    const canvas = document.createElement("canvas");
    wrap.appendChild(canvas);
    container.appendChild(wrap);
    drawWave(canvas, samples, colour);
  }
}

function drawWave(canvas, samples, colour) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 360;
  const height = canvas.clientHeight || 60;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.strokeStyle = "#26303b";
  ctx.beginPath();
  ctx.moveTo(0, height / 2);
  ctx.lineTo(width, height / 2);
  ctx.stroke();
  const peak = Math.max(1e-6, ...samples.map((v) => Math.abs(v)));
  ctx.strokeStyle = colour;
  ctx.lineWidth = 1;
  ctx.beginPath();
  samples.forEach((v, i) => {
    const x = (i / (samples.length - 1)) * width;
    const y = height / 2 - (v / peak) * (height / 2 - 3);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

async function loadSummary(outcome) {
  const box = $("#summary");
  try {
    const summary = await api(`/api/events/${outcome.event_id}/summary`, { method: "POST" });
    if ($("#summary") !== box) return; // a newer event replaced the report
    const source = summary.source === "claude" ? "Written by Claude" : summary.source === "template" ? "Template summary (no API key set)" : summary.source;
    box.textContent = summary.summary;
    const tag = document.createElement("span");
    tag.className = "source";
    tag.textContent = source;
    box.appendChild(tag);
  } catch (error) {
    if ($("#summary") === box) box.textContent = `Summary unavailable: ${error.message}`;
  }
}

function addLogRow(outcome) {
  state.log.unshift(outcome);
  state.log = state.log.slice(0, 25);
  const body = $("#log-body");
  body.replaceChildren();
  for (const item of state.log) {
    const verdict = verdictOf(item);
    const correct = verdict.kind === expectedKind(item.scenario.event_type) || verdict.kind === "unheard";
    const confidence = item.analysis ? percent(item.analysis.confidence) : "–";
    const sensors = item.analysis ? `${item.analysis.primary_sensor_id ?? "–"} / ${item.analysis.secondary_sensor_id ?? "–"}` : "–";
    const error = item.location_error_m == null ? "–" : `${item.location_error_m.toFixed(1)} m`;
    const row = document.createElement("tr");
    row.innerHTML = `<td>${new Date(item.created_at).toLocaleTimeString()}</td>
      <td>${pretty(item.scenario.event_type)}${item.scenario.event_type === "sensor_fault" ? "" : ` · ${item.scenario.intensity.toFixed(2)}`}</td>
      <td><span class="tag ${verdict.kind}${correct ? "" : " wrong"}" title="${correct ? "Matches the simulation" : "Does not match the simulation"}">${verdict.text}</span></td>
      <td>${confidence}</td><td>${sensors}</td><td>${error}</td>`;
    body.appendChild(row);
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function runEvent(request) {
  if (state.busy) return;
  state.busy = true;
  setButtonsDisabled(true);
  $("#config-error").hidden = true;
  try {
    const outcome = await api("/api/simulations", { method: "POST", body: JSON.stringify(request) });
    const analysis = outcome.analysis;
    state.activePipeIds = new Set([outcome.scenario.location.pipe_id]);
    if (!analysis) {
      state.alert = null;
      state.markers = { truth: outcome.scenario.location, estimate: null, calm: true };
      draw();
      renderReport(outcome);
    } else {
      // Stage 1: detection. Closest bulb blinks red, second yellow.
      state.alert = { primary: analysis.primary_sensor_id, secondary: analysis.secondary_sensor_id, phase: "detected" };
      state.markers = { truth: null, estimate: analysis.estimated_location, calm: false };
      draw();
      renderDetected(outcome);
      await sleep(ANALYSIS_REVEAL_MS);
      // Stage 2: AI verdict. Leaks keep blinking; false alarms and faults calm down.
      const verdict = verdictOf(outcome);
      state.alert.phase = verdict.kind === "leak" ? "leak" : "calm";
      state.markers = { truth: outcome.scenario.location, estimate: analysis.estimated_location, calm: verdict.kind !== "leak" };
      setNetwork(await api("/api/network")); // pick up sensors flagged as faulty
      renderReport(outcome);
      loadSummary(outcome);
    }
    addLogRow(outcome);
  } catch (error) {
    $("#config-error").textContent = error.message;
    $("#config-error").hidden = !$("#configure").open;
    alertInPanel(`Simulation failed: ${error.message}`);
  } finally {
    state.busy = false;
    setButtonsDisabled(false);
  }
}

function setButtonsDisabled(disabled) {
  for (const button of document.querySelectorAll("button")) button.disabled = disabled;
}

function readConfiguredRequest() {
  const form = new FormData($("#config-form"));
  const request = {
    position_fraction: Number(form.get("position")) / 100,
    intensity: Number(form.get("intensity")) / 100,
  };
  for (const key of ["event_type", "pipe_id", "faulty_sensor_id", "fault_kind"]) {
    const value = form.get(key);
    if (value) request[key] = value;
  }
  if (request.event_type === "sensor_fault") delete request.intensity;
  return request;
}

function populateForm() {
  const pipeSelect = $("#pipe-select");
  for (const pipe of state.network.pipes) {
    const option = document.createElement("option");
    option.value = pipe.pipe_id;
    option.textContent = `${pipe.label} (${pipe.length_m} m)`;
    pipeSelect.appendChild(option);
  }
  pipeSelect.addEventListener("change", updateFaultSensors);
  updateFaultSensors();
  const form = $("#config-form");
  form.position.addEventListener("input", () => ($("#position-out").textContent = `${form.position.value}%`));
  form.intensity.addEventListener("input", () => ($("#intensity-out").textContent = (form.intensity.value / 100).toFixed(2)));
}

function updateFaultSensors() {
  const select = $("#fault-sensor-select");
  const pipe = state.pipes.get($("#pipe-select").value);
  select.replaceChildren(new Option("Either pipe end", ""));
  if (!pipe) return;
  for (const id of [pipe.start_sensor_id, pipe.end_sensor_id]) select.appendChild(new Option(sensorName(id), id));
}

function setAuto(enabled) {
  clearInterval(state.autoTimer);
  state.autoTimer = null;
  if (enabled) {
    const interval = Number($("#auto-interval").value);
    state.autoTimer = setInterval(() => runEvent({}), interval);
    runEvent({});
  }
}

async function loadModelInfo() {
  try {
    const model = await api("/api/model");
    const accuracy = model.validation_accuracy == null ? "" : ` · validation accuracy ${percent(model.validation_accuracy)}`;
    $("#model-info").textContent = `AI model: ${model.model_type}${accuracy}`;
  } catch (error) {
    $("#model-info").textContent = `Model unavailable: ${error.message}`;
  }
}

async function main() {
  setNetwork(await api("/api/network"));
  populateForm();
  $("#btn-random").addEventListener("click", () => runEvent({}));
  $("#config-form").addEventListener("submit", (event) => {
    event.preventDefault();
    runEvent(readConfiguredRequest());
  });
  $("#auto-toggle").addEventListener("change", (event) => setAuto(event.target.checked));
  $("#auto-interval").addEventListener("change", () => setAuto($("#auto-toggle").checked));
  loadModelInfo();
}

main().catch((error) => alertInPanel(`Dashboard failed to load: ${error.message}`));
