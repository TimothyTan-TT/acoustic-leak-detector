// "Recordings" panel: analyse an uploaded WAV file, or label it and retrain the AI on it.
// Self-contained; it only appears when the server offers /api/recordings.

/** First element matching a CSS selector. */
const $ = (selector) => document.querySelector(selector);
/** Escape text for safe use inside HTML. */
const esc = (text) =>
  String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
/** A snake_case label in plain words. */
const pretty = (text) => String(text ?? "").replaceAll("_", " ");
/** A 0..1 value as a whole percentage. */
const percent = (p) => `${Math.round(p * 100)}%`;
const BANDS = ["125", "250", "500", "1k", "2k", "4k"];
const NAMES = {};

/** Call the API; throws an Error with the server's message on failure. */
async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep status text */
    }
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

/** The WAV file chosen in the upload box, or null. */
function file() {
  return $("#rec-file").files[0] ?? null;
}

/** Query string from the non-empty values. */
function query(params) {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value !== "" && value != null) q.set(key, value);
  return q.toString();
}

/** Show or clear the recordings panel's error message. */
function showError(message) {
  const box = $("#rec-error");
  box.textContent = message;
  box.hidden = !message;
}

/** Fill the sensor and pipe lists from the building. */
async function fillPlaces() {
  try {
    const network = await api("/api/network");
    const sensors = network.sensors.map((s) => `<option value="${esc(s.sensor_id)}">${esc(s.label || s.sensor_id)}</option>`);
    for (const s of network.sensors) NAMES[s.sensor_id] = s.label || s.sensor_id;
    $("#rec-sensor").innerHTML = `<option value="">Not on the map</option>${sensors.join("")}`;
    const pipes = network.pipes.map((p) => `<option value="${esc(p.pipe_id)}">${esc(p.label || p.pipe_id)}</option>`);
    $("#rec-pipe").innerHTML = `<option value="">Unknown</option>${pipes.join("")}`;
  } catch {
    /* the selects keep their defaults */
  }
}

/** Upload the chosen WAV for analysis and show the verdict. */
async function analyse() {
  const wav = file();
  if (!wav) return showError("Choose a WAV file first.");
  showError("");
  const button = $("#rec-analyse");
  button.disabled = true;
  $("#rec-result").innerHTML = `<div class="banner pending">Analysing ${esc(wav.name)}…</div>`;
  try {
    const sensor = $("#rec-sensor").value || "recording";
    const pipe = $("#rec-pipe").value || "unknown";
    const body = await api(`/api/recordings/analyse?${query({ sensor_id: sensor, pipe_id: pipe })}`, {
      method: "POST",
      headers: { "Content-Type": "audio/wav" },
      body: wav,
    });
    renderResult(body, wav.name);
    summarise(body.event_id);
  } catch (error) {
    $("#rec-result").innerHTML = "";
    showError(`Could not analyse the recording: ${error.message}`);
  } finally {
    button.disabled = false;
  }
}

/** Headline and CSS class for a recording's verdict. */
function verdict(a) {
  if (a.label == null) return { kind: "fault", text: "No verdict: the recording looks like a sensor fault" };
  if (a.is_leak) return { kind: "leak", text: `${pretty(a.label)} (${pretty(a.severity)} severity)` };
  if (a.label === "background_noise") return { kind: "false-alarm", text: "Background noise, not a leak" };
  return { kind: "false-alarm", text: "No leak heard" };
}

/** Show a recording's verdict, class probabilities, warnings, spectrum, waveform and summary. */
function renderResult(body, name) {
  const a = body.analysis;
  const v = verdict(a);
  const probs = Object.entries(a.class_probabilities)
    .sort((x, y) => y[1] - x[1])
    .map(
      ([label, p], i) =>
        `<div class="prob${i === 0 ? " top" : ""}"><span>${pretty(label)}</span><span class="bar"><span style="width:${(p * 100).toFixed(1)}%"></span></span><span class="val">${percent(p)}</span></div>`,
    )
    .join("");
  const faults = a.sensor_faults.map((f) => esc(`${pretty(f.fault_kind)} (${f.detail})`)).join("<br>") || "None";
  const leakFacts = a.is_leak ? `<dt>Intensity</dt><dd>${a.intensity.toFixed(2)}</dd>` : "";
  const where = NAMES[body.sensor_id] ?? (body.sensor_id === "recording" ? "Not on the map" : body.sensor_id);
  $("#rec-result").innerHTML = `
    <div class="banner ${v.kind}">${esc(v.text)}<small>${esc(name)} · ${body.duration_s.toFixed(1)} s, originally ${body.original_sample_rate_hz} Hz${body.original_channels > 1 ? `, ${body.original_channels} channels` : ""}</small></div>
    <dl class="facts">
      <dt>Confidence</dt><dd>${percent(a.confidence)}</dd>
      ${leakFacts}
      <dt>Sensor</dt><dd>${esc(where)}</dd>
      <dt>Loudness</dt><dd>${a.loudest_level_dbfs.toFixed(0)} dBFS</dd>
      <dt>Faults</dt><dd>${faults}</dd>
    </dl>
    ${(body.warnings ?? []).map((w) => `<div class="banner fault">${esc(w)}</div>`).join("")}
    ${a.label == null ? "" : `<div class="probs">${probs}</div>`}
    <div class="summary" id="rec-summary"><span class="muted">Writing AI summary…</span></div>`;
  const id = Object.keys(a.spectra)[0];
  if (id) {
    appendSpectrum($("#rec-result"), a.spectra[id]);
    appendWave($("#rec-result"), a.waveforms[id] ?? []);
  }
  if (a.label) $("#rec-label").value = a.label;
  syncLabelFields();
}

/** Octave-band spectrum as a small bar chart. */
function appendSpectrum(container, levels) {
  const top = Math.max(...levels);
  const bars = levels
    .map((v, i) => {
      const h = Math.max(2, Math.min(100, ((v - (top - 45)) / 45) * 100));
      return `<div class="sbar${i >= 2 && i <= 4 ? " band" : ""}"><b>${v.toFixed(0)}</b><i style="height:${h}%"></i><span>${BANDS[i]}</span></div>`;
    })
    .join("");
  const wrap = document.createElement("div");
  wrap.className = "spectrum-wrap";
  wrap.innerHTML = `<div class="wave-title">Sound spectrum (dBFS per octave)</div><div class="spectrum">${bars}</div>`;
  container.appendChild(wrap);
}

/** Waveform of the recording on a canvas. */
function appendWave(container, samples) {
  if (samples.length < 2) return;
  const wrap = document.createElement("div");
  wrap.className = "wave";
  wrap.innerHTML = `<div class="wave-title">Waveform (first 0.25 s)</div>`;
  const canvas = document.createElement("canvas");
  wrap.appendChild(canvas);
  container.appendChild(wrap);
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 360;
  const height = canvas.clientHeight || 60;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const peak = Math.max(1e-6, ...samples.map((v) => Math.abs(v)));
  ctx.strokeStyle = "#4c8dff";
  ctx.beginPath();
  samples.forEach((v, i) => {
    const x = (i / (samples.length - 1)) * width;
    const y = height / 2 - (v / peak) * (height / 2 - 3);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

/** Fetch and show the AI summary for an analysed recording. */
async function summarise(eventId) {
  const box = $("#rec-summary"); // a newer upload may replace this box before the summary arrives
  try {
    const s = await api(`/api/recordings/analyses/${encodeURIComponent(eventId)}/summary`, { method: "POST" });
    if ($("#rec-summary") !== box) return;
    box.innerHTML = `${esc(s.summary)}<span class="source">${s.source === "claude" ? "Written by Claude" : "Template summary (no API key set)"}</span>`;
  } catch {
    if ($("#rec-summary") !== box) return;
    box.innerHTML = `<span class="muted">The summary could not be written.</span>`;
  }
}

/** Show the intensity and noise-source fields only for labels that use them. */
function syncLabelFields() {
  const label = $("#rec-label").value;
  const isLeak = label === "small_leak" || label === "large_leak";
  $("#rec-intensity-row").hidden = !isLeak;
  $("#rec-noise-row").hidden = label !== "background_noise";
  const range = $("#rec-intensity");
  if (label === "small_leak") Object.assign(range, { min: "0.05", max: "0.5", value: "0.25" });
  if (label === "large_leak") Object.assign(range, { min: "0.55", max: "1", value: "0.75" });
  $("#rec-intensity-out").textContent = Number(range.value).toFixed(2);
}

/** Save the chosen WAV with its label for retraining. */
async function saveLabelled() {
  const wav = file();
  if (!wav) return showError("Choose a WAV file first.");
  showError("");
  const label = $("#rec-label").value;
  const isLeak = label === "small_leak" || label === "large_leak";
  const params = {
    label,
    intensity: isLeak ? $("#rec-intensity").value : "",
    noise_source: label === "background_noise" ? $("#rec-noise").value : "",
    sensor_id: $("#rec-sensor").value,
    pipe_id: $("#rec-pipe").value,
    filename: wav.name,
    notes: $("#rec-notes").value.trim(),
  };
  const button = $("#rec-save");
  button.disabled = true;
  try {
    await api(`/api/recordings?${query(params)}`, { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav });
    $("#rec-notes").value = "";
    await loadLibrary();
  } catch (error) {
    showError(`Could not save the recording: ${error.message}`);
  } finally {
    button.disabled = false;
  }
}

/** List saved recordings with counts per label. */
async function loadLibrary() {
  const list = await api("/api/recordings");
  const counts = {};
  for (const r of list) counts[r.label] = (counts[r.label] ?? 0) + 1;
  const summary = Object.entries(counts)
    .map(([label, n]) => `${n} ${pretty(label)}`)
    .join(", ");
  $("#rec-count").textContent = list.length ? `${list.length} saved: ${summary}` : "No labelled recordings yet.";
  $("#rec-library").innerHTML = list
    .slice()
    .reverse()
    .map(
      (r) => `<tr><td>${esc(r.original_filename || r.recording_id.slice(0, 8))}</td><td>${pretty(r.label)}${r.label.endsWith("leak") ? ` ${r.intensity.toFixed(2)}` : ""}${r.noise_source ? ` (${pretty(r.noise_source)})` : ""}</td><td>${r.duration_s.toFixed(1)} s</td><td><button type="button" class="small" data-delete="${esc(r.recording_id)}">Delete</button></td></tr>`,
    )
    .join("");
  $("#rec-retrain").disabled = list.length === 0 || $("#rec-retrain").dataset.running === "1";
}

/** Delete a saved recording. */
async function deleteRecording(id) {
  try {
    await api(`/api/recordings/${encodeURIComponent(id)}`, { method: "DELETE" });
  } catch {
    /* already gone */
  }
  loadLibrary();
}

/** Start retraining in the background. */
async function retrain() {
  try {
    renderStatus(await api("/api/recordings/retrain", { method: "POST" }));
  } catch (error) {
    showError(`Could not start retraining: ${error.message}`);
  }
}

let polling = null;

/** Show retraining progress and result; disable the button while it runs. */
function renderStatus(status) {
  const box = $("#rec-status");
  const button = $("#rec-retrain");
  const running = status.state === "running";
  button.dataset.running = running ? "1" : "0";
  button.disabled = running;
  if (status.state === "idle") {
    box.textContent = "";
  } else if (running) {
    box.textContent = `${status.message}. This takes about half a minute; analysis keeps working meanwhile.`;
  } else if (status.state === "succeeded") {
    const real =
      status.real_validation_accuracy == null
        ? "real-recording accuracy needs at least 8 recordings to measure"
        : `${percent(status.real_validation_accuracy)} on held-back real recordings`;
    box.textContent = `Retrained with ${status.n_recordings} recording(s): ${percent(status.validation_accuracy)} on simulated events, ${real}. The new model is in use.`;
  } else {
    box.textContent = status.message;
  }
  if (running && !polling) polling = setInterval(pollStatus, 2000);
  if (!running && polling) {
    clearInterval(polling);
    polling = null;
    loadLibrary();
    if (status.state === "succeeded") document.dispatchEvent(new Event("model-retrained"));
  }
}

/** Poll retraining status while it runs. */
async function pollStatus() {
  try {
    renderStatus(await api("/api/recordings/retrain"));
  } catch {
    /* try again next tick */
  }
}

/** Load the library and status, and wire up the recordings panel. */
async function init() {
  try {
    await loadLibrary();
  } catch {
    return; // no recordings API here (e.g. the browser-only demo): keep the panel hidden
  }
  $("#recordings-card").hidden = false;
  fillPlaces();
  $("#rec-analyse").addEventListener("click", analyse);
  $("#rec-save").addEventListener("click", saveLabelled);
  $("#rec-retrain").addEventListener("click", retrain);
  $("#rec-label").addEventListener("change", syncLabelFields);
  $("#rec-intensity").addEventListener("input", () => {
    $("#rec-intensity-out").textContent = Number($("#rec-intensity").value).toFixed(2);
  });
  $("#rec-library").addEventListener("click", (event) => {
    const id = event.target?.dataset?.delete;
    if (id) deleteRecording(id);
  });
  syncLabelFields();
  pollStatus();
}

init();
