// Dashboard for the acoustic leak detector demo. Plain ES module, no build step.

const SVG_NS = "http://www.w3.org/2000/svg";
const ANALYSIS_REVEAL_MS = 1400; // pause so the operator sees detection before the AI verdict
const BULB_RADIUS = 11;

const state = {
  network: null,
  leakAges: new Map(), // leak_id -> the "how long" label beside its dot, updated in place every second
  view: "map", // which dashboard tab is showing
  healthPick: null, // sensor chosen in the health editor
  unfedWarned: null, // parts no pump reaches, already pointed out on Save
  repairedIds: new Set(), // leaks the operator repaired, so a late AI verdict doesn't bring their markers back
  sensors: new Map(),
  pipes: new Map(),
  alert: null, // { primary, secondary, phase: "detected" | "leak" | "calm" }
  markers: null, // { estimate, truth, calm }
  activePipeIds: new Set(),
  busy: false,
  autoTimer: null,
  log: [],
  leaks: null, // active leaks and water-loss totals from /api/leaks
  editing: false,
  draft: null, // { name, sensors, pipes } while the building editor is open
  tool: "move",
  selected: null, // { kind: "sensor" | "pipe", id }
  pipeStart: null,
  drag: null,
  water: [], // animated water lines: { pipe_id, el, label, flow, offset }
  taps: [], // tap outlets on branch pipes: { key, pipe_id, x, y, open, lpm, el }
  supplyLines: [], // the mains from the PUB supply and a drop into each pump
  flowLabels: [],
  heatmap: false,
  telemetry: null,
  pipeDetail: null, // pipe_id whose page is open (#pipe=<id>)
  pipeRecord: null, // its record from /api/pipes/{id}/record: details, key dates, maintenance history
  pipeRecordError: null, // why the record could not be loaded
  pipeEditingDetails: false, // the details are open in their edit form
};

const MATERIAL_NAMES = { copper: "copper", upvc: "uPVC" };
const IDLE_FLOW_LPM = 0.3; // normal consumption trickle so the pipes look alive
const REDUCED_MOTION = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

/** Escape text for safe use inside HTML. */
const esc = (text) =>
  String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** First element matching a CSS selector. */
const $ = (selector) => document.querySelector(selector);

/** FastAPI validation errors come as a list; say which item and field in words instead of showing raw JSON. */
function readableDetail(detail) {
  if (!Array.isArray(detail)) return JSON.stringify(detail);
  const lines = detail.slice(0, 3).map((d) => {
    const where = (d.loc ?? []).filter((part) => part !== "body").map((part) => (typeof part === "number" ? `#${part + 1}` : part)).join(" ");
    return `${where ? `${where}: ` : ""}${String(d.msg ?? "invalid").replace(/^Value error, /, "")}`;
  });
  return lines.join("; ") + (detail.length > 3 ? ` (and ${detail.length - 3} more)` : "");
}

/** Call the dashboard API; throws an Error with a readable message on failure, returns null on 204. */
async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) throw new Error(await errorDetail(response));
  return response.status === 204 ? null : response.json();
}

/** The message in a failed response: the API's `detail`, else the HTTP status. */
async function errorDetail(response) {
  try {
    const body = await response.json();
    if (body.detail) return typeof body.detail === "string" ? body.detail : readableDetail(body.detail);
  } catch {
    /* not JSON: keep the status text */
  }
  return `${response.status} ${response.statusText}`;
}

/** Create an SVG element with attributes, optionally appending it to a parent. */
function svg(tag, attrs = {}, parent = null) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  if (parent) parent.appendChild(el);
  return el;
}

/**
 * Make a map item reachable with Tab and usable with Enter or Space, and name it for screen readers.
 * `key` identifies the item across redraws so keyboard focus can be put back on it.
 */
function focusable(el, key, label, activate) {
  el.setAttribute("tabindex", "0");
  el.setAttribute("role", "button");
  el.setAttribute("aria-label", label);
  el.dataset.key = key;
  el.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    activate(event);
  });
}

/** Store a fresh network snapshot from the API and index its sensors and pipes by id. */
function setNetwork(network) {
  state.network = network;
  state.sensors = new Map(network.sensors.map((s) => [s.sensor_id, s]));
  state.pipes = new Map(network.pipes.map((p) => [p.pipe_id, p]));
  if (state.pipeDetail && !state.pipes.has(state.pipeDetail)) showView("map"); // the pipe left the building
  draw();
  renderPipeDetails();
}

// Water enters from the external (PUB) supply at the pump room (the PUMP sensor, else the lowest
// sensor) and spreads through a spanning tree of the pipes. Open taps and active leaks each draw
// their flow along every pipe between the supply and themselves.
const TAP_FRACTIONS = [1 / 3, 2 / 3];
const TAP_STUB = 16;

/** Where water enters: the pumps on duty (standby pumps carry nothing), else the PUMP sensor, else the lowest one. */
function supplyIds() {
  const sensors = state.network.sensors;
  const pumps = sensors.filter((s) => s.kind === "pump");
  const duty = pumps.filter((s) => !s.standby && !s.failed);
  if (duty.length) return duty.map((s) => s.sensor_id);
  if (pumps.length) return [pumps[0].sensor_id];
  if (sensors.some((s) => s.sensor_id === "PUMP")) return ["PUMP"];
  const low = sensors.reduce((lowest, s) => (s.y > lowest.y ? s : lowest), sensors[0]);
  return low ? [low.sensor_id] : [];
}

/** Every pump has failed: the building has no water supply (pressures read 0 bar). */
function noSupply() {
  const pumps = state.network.sensors.filter((s) => s.kind === "pump");
  return !state.editing && pumps.length > 0 && pumps.every((s) => s.standby || s.failed);
}

/** The sensor water enters the building from (first pump on duty, else the supply node). */
function supplySensorId() {
  return supplyIds()[0];
}

/** True for sensor ids named after a floor, such as L3-E1. */
const isFloorId = (id) => /^L\d+-/.test(id);

/** Spanning tree of the pipes from the water supply: which end of each pipe is upstream. */
function flowTree() {
  const tree = new Map(); // pipe_id -> { from, to }
  const parentPipe = new Map();
  const sources = supplyIds();
  if (!sources.length) return { tree, parentPipe };
  for (const source of sources) parentPipe.set(source, null);
  const queue = [...sources];
  while (queue.length) {
    const here = queue.shift();
    for (const pipe of state.network.pipes) {
      const there =
        pipe.start_sensor_id === here ? pipe.end_sensor_id : pipe.end_sensor_id === here ? pipe.start_sensor_id : null;
      if (there === null || parentPipe.has(there)) continue;
      parentPipe.set(there, pipe.pipe_id);
      tree.set(pipe.pipe_id, { from: here, to: there });
      queue.push(there);
    }
  }
  for (const pipe of state.network.pipes) {
    if (!tree.has(pipe.pipe_id)) tree.set(pipe.pipe_id, { from: pipe.start_sensor_id, to: pipe.end_sensor_id }); // loop-closing pipe
  }
  return { tree, parentPipe };
}

/** Flow along every pipe: each open tap and each active leak draws water back up the tree to the pump. */
function computeFlows() {
  const { tree, parentPipe } = flowTree();
  const flows = new Map([...tree].map(([id, t]) => [id, { ...t, flow: 0, leakFlow: 0 }]));
  const draw = (pipeId, lpm, isLeak) => {
    const pipeFlow = flows.get(pipeId);
    if (!pipeFlow) return;
    pipeFlow.flow += lpm;
    if (isLeak) pipeFlow.leakFlow += lpm;
    let sensor = pipeFlow.from;
    while (parentPipe.get(sensor)) {
      const upstream = flows.get(parentPipe.get(sensor));
      upstream.flow += lpm;
      if (isLeak) upstream.leakFlow += lpm;
      sensor = upstream.from;
    }
  };
  for (const leak of state.leaks?.active ?? []) if (leak.flowing !== false) draw(leak.location.pipe_id, leak.flow_lpm, true);
  const open = state.taps.filter((t) => t.open);
  for (const tap of open) draw(tap.pipe_id, tap.lpm, false);
  return flows;
}

/** True when a pipe between two points runs more up-and-down than across. */
const isVertical = (a, b) => Math.abs(a.x - b.x) < Math.abs(a.y - b.y);

/** Floors are rows of sensors at the same height (the pump room's row excluded). */
function floorRows() {
  const source = supplySensorId();
  const named = state.network.sensors.some((s) => isFloorId(s.sensor_id)); // L1-..., L2-...: other nodes are plant
  const rows = [];
  for (const s of [...state.network.sensors].sort((p, q) => q.y - p.y)) {
    if (s.sensor_id === source || s.kind === "pump" || (named && !isFloorId(s.sensor_id))) continue;
    const row = rows.find((r) => Math.abs(r.y - s.y) < 30);
    if (row) row.sensors.push(s);
    else rows.push({ y: s.y, sensors: [s] });
  }
  return rows.length <= 12 ? rows : [];
}

/** Static pressure: 0.7 bar at the top floor plus 0.098 bar per metre below it (pipe metres up the riser). */
function floorPressures(rows) {
  const { tree, parentPipe } = flowTree();
  const height = new Map(supplyIds().map((id) => [id, 0]));
  const heightOf = (id) => {
    if (height.has(id)) return height.get(id);
    const pipeId = parentPipe.get(id);
    if (!pipeId) return 0;
    const pipe = state.pipes.get(pipeId);
    const t = tree.get(pipeId);
    const a = state.sensors.get(t.from), b = state.sensors.get(t.to);
    const h = heightOf(t.from) + (isVertical(a, b) ? pipe.length_m * Math.sign(a.y - b.y) : 0);
    height.set(id, h);
    return h;
  };
  const heights = rows.map((r) => Math.min(...r.sensors.map((s) => heightOf(s.sensor_id))));
  const top = Math.max(...heights);
  if (noSupply()) return heights.map(() => 0);
  return heights.map((h) => 0.7 + 0.0981 * (top - h));
}

/** Draw the shaded floor bands and floor labels (with static pressure) behind the network. */
function drawBuilding(bandLayer, labelLayer) {
  if (state.editing) {
    // Plain floor labels while editing; the bands follow the saved layout.
    return;
  }
  const rows = floorRows();
  const source = state.sensors.get(supplySensorId());
  const xs = state.network.sensors.map((s) => s.x);
  const left = Math.min(...xs) - 40, right = Math.max(...xs) + 50;
  const gap = rows.length > 1 ? Math.min(...rows.slice(1).map((r, i) => Math.abs(rows[i].y - r.y))) : 120;
  const pressures = floorPressures(rows);
  rows.forEach((row, i) => {
    const top = row.y - gap * 0.62, height = gap;
    svg("rect", { x: left, y: top, width: right - left, height, class: "floor-band" }, bandLayer);
    const match = row.sensors.map((s) => s.sensor_id.match(/^L(\d+)-/)).find(Boolean);
    const name = match ? `L${match[1]}` : `Floor ${i + 1}`;
    svg("text", { x: left - 12, y: row.y - 2, "text-anchor": "end", class: "floor-name" }, labelLayer).textContent = name;
    svg("text", { x: left - 12, y: row.y + 14, "text-anchor": "end", class: "floor-pressure" }, labelLayer).textContent =
      `${pressures[i].toFixed(1)} bar`;
  });
  if (!source) return;
  // Pump room (around every pump) and the external mains supply feeding it.
  // One room per pump set (a building with a separate high zone has two). The mains run along under
  // the pump rooms and drop into every pump, so each pump (duty or standby, in every set) is on the supply.
  const pumps = state.network.sensors.filter((s) => s.kind === "pump");
  const rooms = [];
  for (const pump of pumps) {
    const set = pumpSet(pump.sensor_id);
    const room = rooms.find((r) => r.some((p) => set.has(p.sensor_id) || pumpSet(p.sensor_id).has(pump.sensor_id)));
    if (room) room.push(pump);
    else rooms.push([pump]);
  }
  if (!rooms.length) rooms.push([source]);
  const fed = rooms.flat();
  const mainsY = Math.max(...fed.map((s) => s.y)) + 30;
  const boxes = rooms
    .map((room) => ({
      x0: Math.min(...room.map((s) => s.x)) - 18, x1: Math.max(...room.map((s) => s.x)) + 18,
      // Take the mains into the room when they run just under it; a higher room's drops come down to them.
      y0: Math.min(...room.map((s) => s.y)) - 18,
      y1: mainsY - Math.max(...room.map((s) => s.y)) <= 40 ? mainsY + 10 : Math.max(...room.map((s) => s.y)) + 18,
    }))
    .sort((a, b) => a.x0 - b.x0);
  for (const b of boxes) {
    svg("rect", { x: b.x0, y: b.y0, width: b.x1 - b.x0, height: b.y1 - b.y0, rx: 6, class: "pump-room" }, bandLayer);
    svg("text", { x: b.x1 + 8, y: b.y1 - 4, class: "pump-label" }, labelLayer).textContent = "Pump room";
  }
  const supplyX = Math.max(Math.min(left - 110, boxes[0].x0 - 160), 6);
  const lastX = Math.max(...fed.map((s) => s.x));
  const main = { a: { x: supplyX, y: mainsY }, b: { x: lastX, y: mainsY }, pumpId: null };
  const drops = fed.map((s) => ({ a: { x: s.x, y: mainsY }, b: { x: s.x, y: s.y }, pumpId: s.sensor_id }));
  for (const line of [main, ...drops]) svg("line", { x1: line.a.x, y1: line.a.y, x2: line.b.x, y2: line.b.y, class: "pipe supply-pipe" }, bandLayer);
  svg("text", { x: supplyX, y: mainsY - 10, class: "supply-name" }, labelLayer).textContent = "PUB supply";
  state.supplyLines = [main, ...drops];
}

/**
 * Taps come from the building layout (state.network.taps, or the editor's draft). Each one is on
 * auto (the live feed opens it to match metered use) or turned on/off by the operator.
 */
function tapCenter(tap) {
  const p = tapPoint(tap);
  if (!p) return null;
  return { x: p.x + p.dx + (p.dx ? 4 : 0), y: p.y + p.dy + (p.dy ? 4 : 0) };
}

/** Where a tap sits on the drawing: a point along its pipe and the offset of its little stub. */
function tapPoint(tap) {
  const pipe = state.pipes.get(tap.pipe_id);
  if (!pipe) return null;
  const a = state.sensors.get(pipe.start_sensor_id), b = state.sensors.get(pipe.end_sensor_id);
  const f = tap.position_fraction;
  const vertical = isVertical(a, b);
  return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, dx: vertical ? TAP_STUB : 0, dy: vertical ? 0 : TAP_STUB };
}

/** Rebuild the tap list from the saved network, or from the draft while the editor is open. */
function buildTaps() {
  const previous = new Map(state.taps.map((t) => [t.tap_id, t]));
  const source = state.editing ? state.draft?.taps ?? [] : state.network.taps ?? [];
  state.taps = source.map((t) => {
    const state_ = t.state ?? "auto";
    const was = previous.get(t.tap_id);
    const open = state_ === "on" ? true : state_ === "off" ? false : (was?.open ?? false);
    return { ...t, state: state_, open, lpm: was?.lpm ?? 0, el: null, title: null };
  });
}

/** Each tap's state comes from the live feed, which runs every tap on its own through the day. */
function updateTaps(readings) {
  const byId = new Map((readings ?? []).map((r) => [r.tap_id, r]));
  for (const tap of state.taps) {
    const r = byId.get(tap.tap_id);
    if (!r) continue;
    tap.open = r.open;
    tap.lpm = r.flow_lpm;
  }
}

/** Draw every tap as a small clickable outlet on its pipe. */
function drawTaps(layer) {
  for (const tap of state.taps) {
    const p = tapPoint(tap);
    if (!p) continue;
    svg("line", { x1: p.x, y1: p.y, x2: p.x + p.dx, y2: p.y + p.dy, class: "tap-stub" }, layer);
    const { x: cx, y: cy } = tapCenter(tap);
    tap.el = svg("circle", { cx, cy, r: 5.5, class: tapClass(tap) }, layer);
    svg("text", { x: cx, y: cy + 15, "text-anchor": "middle", class: "tap-name" }, layer).textContent = tapShortName(tap);
    tap.title = svg("title", {}, tap.el);
    tap.title.textContent = tapTitle(tap);
    const activate = (event) => {
      if (state.editing) onEditTapClick(tap);
      else if (event.shiftKey) toggleTap(tap);
      else runAtTap(tap);
    };
    tap.el.addEventListener("click", (event) => {
      event.stopPropagation();
      activate(event);
    });
    focusable(tap.el, `tap:${tap.tap_id}`, tapLabel(tap), activate);
    tap.el.addEventListener("contextmenu", (event) => {
      if (state.editing) return;
      event.preventDefault();
      toggleTap(tap);
    });
    tap.el.addEventListener("pointerdown", (event) => startTapDrag(event, tap));
  }
}

/** CSS class for a tap: running, forced on/off, selected in the editor. */
function tapClass(tap) {
  if (state.editing) {
    const selected = state.selected?.kind === "tap" && state.selected.id === tap.tap_id;
    return `tap edit${selected ? " selected" : ""}`;
  }
  return `tap${tap.open ? " open" : ""}${tap.state !== "auto" ? " manual" : ""}`;
}

/** Short name under each tap on the map: the unit number (#03-02) when the label has one. */
function tapShortName(tap) {
  const unit = tap.label.match(/#\d+-\d+/);
  return unit ? unit[0] : tap.label.length > 12 ? `${tap.label.slice(0, 11)}…` : tap.label;
}

/** Tooltip for a tap: its unit, whether it is running and who set it. */
function tapTitle(tap) {
  if (state.editing) return `${tap.label} (${tap.tap_id})`;
  const how = tap.state === "auto" ? "automatic" : "set by you";
  const flow = tap.open ? `in use · ${tap.lpm.toFixed(1)} L/min` : "off";
  return `${tap.label}: ${flow} (${how}). Click to make this tap leak (or run the event chosen under Configure here). Right-click or Shift+click to turn it ${tap.open ? "off" : "on"}.`;
}

/** Screen-reader name of a tap: its tooltip plus what Enter does. */
function tapLabel(tap) {
  const hint = state.editing ? "Enter to select" : "Enter to simulate a leak here, Shift+Enter to turn it on or off";
  return `Tap ${tapTitle(tap)}. ${hint}.`;
}

/** Turn a tap on if it is off, or off if it is running. */
async function toggleTap(tap) {
  await setTapState(tap.tap_id, tap.open ? "off" : "on");
}

/** Force a tap on, off or back to automatic through the API. */
async function setTapState(tapId, value) {
  try {
    setNetwork(await api(`/api/taps/${encodeURIComponent(tapId)}/state`, { method: "PUT", body: JSON.stringify({ state: value }) }));
  } catch (error) {
    alertInPanel(`Could not change the tap: ${error.message}`);
  }
}

/** Hand every tap the operator set back to automatic. */
async function resetTaps() {
  for (const tap of state.taps.filter((t) => t.state !== "auto")) await setTapState(tap.tap_id, "auto");
}

/** Show the "Taps back to automatic" button only when some tap is set by hand. */
function updateTapControls() {
  const manual = state.editing ? 0 : state.taps.filter((t) => t.state !== "auto").length;
  $("#btn-taps-auto").hidden = manual === 0;
  $("#btn-taps-auto").textContent = `Taps back to automatic (${manual})`;
}

/** Draw the animated water lines and the per-riser flow labels. */
function drawWater(layer, labelLayer) {
  state.water = [];
  state.flowLabels = [];
  if (state.editing) return;
  for (const pipe of state.network.pipes) {
    const el = svg("line", { class: "wat idle" }, layer);
    const label = svg("text", { class: "flow-label" }, labelLayer);
    state.water.push({ pipe_id: pipe.pipe_id, el, label, flow: 0, offset: 0 });
  }
  for (const { a, b, pumpId } of state.supplyLines) {
    const el = svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "wat idle" }, layer);
    const label = pumpId ? null : svg("text", { x: a.x, y: a.y + 18, class: "flow-label" }, labelLayer);
    state.water.push({ pipe_id: null, supplyPump: pumpId, el, label, flow: 0, offset: 0 });
  }
  refreshFlows();
}

/** Updates the flow lines, riser numbers and taps in place (called every second by the live feed). */
function refreshFlows() {
  if (state.editing || !state.water.length) return;
  const flows = computeFlows();
  const supplied = new Set(supplyIds());
  const fromPump = new Map(); // water each running pump sends out
  let total = 0;
  for (const w of state.water) {
    if (w.pipe_id === null) continue;
    const pipe = state.pipes.get(w.pipe_id);
    const f = flows.get(w.pipe_id);
    if (!pipe || !f) continue;
    const a = state.sensors.get(f.from);
    let b = state.sensors.get(f.to);
    // Water that only feeds leaks on this pipe stops at the farthest of them.
    const leaksHere = (state.leaks?.active ?? []).filter((l) => l.location.pipe_id === pipe.pipe_id);
    const ownFlow = leaksHere.reduce((sum, l) => sum + l.flow_lpm, 0);
    if (leaksHere.length && Math.abs(f.flow - ownFlow) < 1e-6) {
      const fromStart = f.from === pipe.start_sensor_id;
      const far = leaksHere.reduce((best, l) =>
        (fromStart ? l.location.offset_m > best.location.offset_m : l.location.offset_m < best.location.offset_m) ? l : best,
      );
      b = pointOn(far.location) ?? b;
    }
    if (supplied.has(f.from)) {
      total += f.flow;
      fromPump.set(f.from, (fromPump.get(f.from) ?? 0) + f.flow);
    }
    w.flow = f.flow + IDLE_FLOW_LPM;
    for (const [k, v] of Object.entries({ x1: a.x, y1: a.y, x2: b.x, y2: b.y })) w.el.setAttribute(k, v);
    w.el.setAttribute("class", `wat ${f.flow > 0.05 ? "flowing" : "idle"}${f.leakFlow > 0 ? " leak-path" : ""}`);
    const end = state.sensors.get(f.to);
    const showNumber = f.flow > 0.05 && isVertical(a, end);
    w.label.textContent = showNumber ? `${f.flow.toFixed(1)} L/min` : "";
    if (showNumber) {
      w.label.setAttribute("x", Math.min(a.x, end.x) - 14);
      w.label.setAttribute("y", (a.y + end.y) / 2 + 4);
      w.label.setAttribute("text-anchor", "end");
    }
  }
  for (const supply of state.water.filter((w) => w.pipe_id === null)) {
    const flow = supply.supplyPump ? fromPump.get(supply.supplyPump) ?? 0 : total;
    supply.flow = flow + IDLE_FLOW_LPM;
    supply.el.setAttribute("class", `wat ${flow > 0.05 ? "flowing" : "idle"}`);
    if (supply.label) supply.label.textContent = `${total.toFixed(1)} L/min`;
  }
  for (const tap of state.taps) {
    if (!tap.el) continue;
    tap.el.setAttribute("class", tapClass(tap));
    tap.title.textContent = tapTitle(tap);
    tap.el.setAttribute("aria-label", tapLabel(tap)); // kept in step as the tap opens and closes
  }
}

/** Heatmap colour from yellow (few leaks) to red (the most leaks on any pipe). */
function heatColour(share) {
  // yellow (few leaks) to red (the most leaks on any pipe)
  const g = Math.round(179 - 98 * share);
  const b = Math.round(65 + 8 * share);
  return `rgb(${Math.round(227 + 21 * share)}, ${g}, ${b})`;
}

/** Shade pipes by how many leaks they have had, when the heatmap is switched on. */
function drawHeatmap(layer, labelLayer) {
  if (!state.heatmap || state.editing) return;
  const counts = state.leaks?.leak_counts ?? {};
  const most = Math.max(0, ...Object.values(counts));
  for (const pipe of state.network.pipes) {
    const count = counts[pipe.pipe_id] ?? 0;
    if (!count) continue;
    const a = state.sensors.get(pipe.start_sensor_id);
    const b = state.sensors.get(pipe.end_sensor_id);
    const share = Math.min(count / Math.max(most, 3), 1); // one leak reads yellow, repeat offenders red
    svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "heat", stroke: heatColour(share) }, layer);
    svg("text", { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - 9, "text-anchor": "middle", class: "heat-label" }, labelLayer)
      .textContent = `${count}×`;
  }
}

let lastFrame = null;
/** Animation frame: move the dashes along each water line at a speed set by its flow. */
function animateWater(now) {
  const dt = lastFrame === null ? 0 : Math.min(now - lastFrame, 100);
  lastFrame = now;
  for (const w of state.water) {
    w.offset -= (8 + Math.min(w.flow, 20) * 3) * (dt / 1000);
    w.el.style.strokeDashoffset = w.offset.toFixed(1);
  }
  requestAnimationFrame(animateWater);
}

/** Drawing coordinates of a point on a pipe, from a pipe id and an offset in metres. */
function pointOn(location) {
  const pipe = state.pipes.get(location.pipe_id);
  if (!pipe) return null;
  const a = state.sensors.get(pipe.start_sensor_id);
  const b = state.sensors.get(pipe.end_sensor_id);
  const t = Math.min(Math.max(location.offset_m / pipe.length_m, 0), 1);
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

/** CSS class for a sensor bulb: listening, offline, fault, or blinking red/yellow during an alert. */
function bulbClass(sensor) {
  if (sensor.flat_battery) return "offline"; // a flat battery: no radio, no hearing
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

/** Redraw the whole map: floors, pipes, water, heatmap, taps, sensors, pumps and event markers. */
function draw() {
  const root = $("#network");
  const focusedKey = root.contains(document.activeElement) ? document.activeElement.dataset?.key : null;
  root.replaceChildren();
  const maxX = Math.max(980, ...state.network.sensors.map((s) => s.x + 120));
  const maxY = Math.max(600, ...state.network.sensors.map((s) => s.y + 80));
  root.setAttribute("viewBox", `0 0 ${maxX} ${maxY}`);
  root.classList.toggle("editing", state.editing);
  const bandLayer = svg("g", { "pointer-events": "none" }, root);
  const pipesLayer = svg("g", {}, root);
  const tapLayer = svg("g", {}, root);
  const waterLayer = svg("g", { "pointer-events": "none" }, root);
  const labelLayer = svg("g", {}, root);
  const markerLayer = svg("g", {}, root);
  const bulbLayer = svg("g", {}, root);

  state.supplyLines = [];
  drawBuilding(bandLayer, labelLayer);
  if (state.editing) {
    for (const row of floorRows()) {
      const match = row.sensors.map((s) => s.sensor_id.match(/^L(\d+)-/)).find(Boolean);
      if (match) svg("text", { x: 20, y: row.y + 4, class: "floor-label" }, labelLayer).textContent = `Level ${match[1]}`;
    }
    // While dragging, show which row or column the sensor has snapped to.
    const box = root.viewBox.baseVal;
    for (const g of state.drag ? state.snapGuides ?? [] : []) {
      const line = g.key === "x" ? { x1: g.value, y1: 0, x2: g.value, y2: box.height } : { x1: 0, y1: g.value, x2: box.width, y2: g.value };
      svg("line", { ...line, class: "snap-guide" }, labelLayer);
    }
  }

  for (const pipe of state.network.pipes) {
    const a = state.sensors.get(pipe.start_sensor_id);
    const b = state.sensors.get(pipe.end_sensor_id);
    const selected = state.selected?.kind === "pipe" && state.selected.id === pipe.pipe_id;
    const active = state.editing
      ? (selected ? " selected" : "")
      : state.activePipeIds.has(pipe.pipe_id) ? " active" : "";
    svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: `pipe mat-${pipe.material ?? "copper"}${active}` }, pipesLayer);
    if (!state.editing && pipe.covered === false) {
      const gap = svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "gap" }, pipesLayer);
      svg("title", {}, gap).textContent = "Coverage gap: no two working sensors bracket this pipe";
    }
    const hit = svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "pipe-hit" }, pipesLayer);
    svg("title", {}, hit).textContent =
      `${pipe.label} · ${pipe.length_m} m ${MATERIAL_NAMES[pipe.material] ?? "copper"} (${pipe.pipe_id}). ` +
      "Click to open its page (details and maintenance history); Shift+click to simulate an event here.";
    const activatePipe = (event) => {
      if (state.editing) onEditPipeClick(pipe, event);
      else if (event.shiftKey) runAtPipe(pipe, event);
      else openPipePage(pipe.pipe_id);
    };
    hit.addEventListener("click", (event) => {
      event.stopPropagation();
      activatePipe(event);
    });
    const middle = { x: Math.round((a.x + b.x) / 2), y: Math.round((a.y + b.y) / 2) };
    focusable(
      hit,
      `pipe:${pipe.pipe_id}`,
      `Pipe ${pipe.label}, ${pipe.length_m} m ${MATERIAL_NAMES[pipe.material] ?? "copper"}${pipe.covered === false ? ", coverage gap" : ""}. ` +
        (state.editing ? "Enter to select." : "Enter to open its page, Shift+Enter to simulate an event at its middle."),
      (event) => activatePipe({ type: "keydown", point: middle, shiftKey: event.shiftKey, altKey: event.altKey }),
    );
  }

  drawHeatmap(waterLayer, labelLayer);
  buildTaps();
  drawTaps(tapLayer);
  updateTapControls();
  drawWater(waterLayer, labelLayer);

  if (state.markers && !state.editing) {
    const { estimate, truth, calm, tapId } = state.markers;
    // A tap event is drawn on the tap, below its pipe: move both markers down the tap's stub to match.
    const tap = tapId ? state.taps.find((t) => t.tap_id === tapId) : null;
    const stub = tap ? tapPoint(tap) : null;
    const shift = (p) => (p && stub ? { x: p.x + stub.dx + (stub.dx ? 4 : 0), y: p.y + stub.dy + (stub.dy ? 4 : 0) } : p);
    if (truth) {
      const p = tap ? tapCenter(tap) : pointOn(truth);
      if (p) {
      const ring = svg("circle", { cx: p.x, cy: p.y, r: 9, class: "marker-truth" }, markerLayer);
      svg("title", {}, ring).textContent = "Simulated source (ground truth)";
      }
    }
    if (estimate && pointOn(estimate)) {
      const p = shift(pointOn(estimate));
      const size = 11; // an outline larger than the leak dot, so the dot inside stays visible
      const g = svg("g", { class: `marker-estimate${calm ? " calm" : ""}` }, markerLayer);
      svg("polygon", { points: `${p.x},${p.y - size} ${p.x + size},${p.y} ${p.x},${p.y + size} ${p.x - size},${p.y}` }, g);
      svg("text", { x: p.x, y: p.y - size - 4, "text-anchor": "middle" }, g).textContent = "AI estimate";
      svg("title", {}, g).textContent =
        "Where the AI thinks the sound came from (cross-correlation between the two sensors). This is not a repair.";
    }
  }

  // Leak dots go above the AI's position markers so they can always be clicked to repair.
  state.leakAges = new Map();
  if (state.leaks && !state.editing) {
    for (const leak of state.leaks.active) {
      const p = leakPoint(leak);
      if (!p) continue;
      const g = svg("g", { class: "active-leak" }, markerLayer);
      for (const [i, dx] of [-5, 0, 5].entries()) {
        svg("circle", { cx: p.x + dx, cy: p.y + 6, r: 2, class: "drip", style: `animation-delay:${i * 0.3}s` }, g);
      }
      svg("circle", { cx: p.x, cy: p.y, r: 5.5, class: "leak-dot" }, g);
      svg("circle", { cx: p.x, cy: p.y, r: 13, class: "leak-hit" }, g);
      const age = svg("text", { x: p.x + 15, y: p.y + 4, class: "leak-age" }, g);
      age.textContent = leakAgeText(leak);
      state.leakAges.set(leak.leak_id, age);
      svg("title", {}, g).textContent =
        `${leakName(leak)}${leak.work_order ? ` (${leak.work_order})` : leak.cause ? ` (after the ${leak.cause}, not yet inspected)` : " (not reported by the AI)"} · ${leak.flowing === false ? "no water supply, losing nothing for now" : `${leak.flow_lpm} L/min`} · ${Math.round(leak.water_lost_l)} L lost. Click to repair.`;
      g.addEventListener("click", (event) => {
        event.stopPropagation();
        repairLeak(leak.leak_id);
      });
      focusable(g, `leak:${leak.leak_id}`, `${svgTitle(g)} Enter to repair.`.replace(" Click to repair.", ""), () =>
        repairLeak(leak.leak_id),
      );
    }
  }
  for (const sensor of state.network.sensors) {
    const pump = sensor.kind === "pump";
    const failed = pump && sensor.failed && !state.editing;
    const pumpClass = pump ? ` pump${sensor.standby ? " standby" : ""}${failed ? " failed" : ""}` : "";
    const bulb = svg("circle", { cx: sensor.x, cy: sensor.y, r: BULB_RADIUS, class: `bulb ${state.editing ? editBulbClass(sensor) : bulbClass(sensor)}${pumpClass}` }, bulbLayer);
    svg("title", {}, bulb).textContent = state.editing
      ? `${sensor.label} (${sensor.sensor_id})${pump ? (sensor.standby ? " · standby pump" : " · duty pump") : ""}`
      : failed
      ? `${sensor.label} (${sensor.sensor_id}) · FAILED. Click to repair it; it comes back on standby (or runs, if no other pump is running).`
      : pump && pumpCount() > 1
      ? `${sensor.label} (${sensor.sensor_id}) · ${sensor.standby ? "standby" : "on duty"}. Click to ${sensor.standby ? "run this pump instead" : "switch to the next pump"}. Set its sensor's state on the Sensors tab.`
      : sensor.flat_battery
        ? `${sensor.label} (${sensor.sensor_id}) · flat battery: it hears and sends nothing. Replace the battery on the Sensors tab.`
        : `${sensor.label} (${sensor.sensor_id}) · ${sensor.status}. Click to change.`;
    if (pump) svg("text", { x: sensor.x, y: sensor.y + 4, "text-anchor": "middle", class: "pump-mark" }, bulbLayer).textContent = failed ? "✕" : "P";
    const activateSensor = () => {
      if (state.editing) onEditSensorClick(sensor);
      else if (failed) repairPump(sensor);
      else if (pump && pumpSet(sensor.sensor_id).size > 1) swapDuty(sensor);
      else cycleSensor(sensor);
    };
    bulb.addEventListener("click", (event) => {
      event.stopPropagation();
      activateSensor();
    });
    const sensorHint = state.editing ? " Enter to select; arrow keys move it (Shift for small steps)." : "";
    focusable(
      bulb,
      `sensor:${sensor.sensor_id}`,
      `${pump ? "Pump" : "Sensor"} ${svgTitle(bulb).replaceAll("Click to", "Enter to")}${sensorHint}`,
      activateSensor,
    );
    bulb.addEventListener("keydown", (event) => moveWithKeys(event, sensor));
    bulb.addEventListener("pointerdown", (event) => startDrag(event, sensor));
    svg("text", { x: sensor.x, y: sensor.y - 18, "text-anchor": "middle", class: "sensor-label" }, bulbLayer).textContent =
      sensor.sensor_id;
  }
  if (focusedKey) [...root.querySelectorAll("[data-key]")].find((el) => el.dataset.key === focusedKey)?.focus();
}

/** Text of an SVG element's tooltip (its <title> child), for reuse as its accessible name. */
function svgTitle(el) {
  return el.querySelector("title")?.textContent ?? "";
}

/** In the editor's move tool, arrow keys nudge a sensor 10 px (1 px with Shift); taps on its pipes stay put. */
function moveWithKeys(event, sensor) {
  const steps = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  if (!state.editing || state.tool !== "move" || !steps[event.key]) return;
  event.preventDefault();
  const spec = state.draft.sensors.find((s) => s.sensor_id === sensor.sensor_id);
  const size = event.shiftKey ? 1 : 10;
  const box = $("#network").viewBox.baseVal;
  const to = {
    x: Math.min(Math.max(spec.x + steps[event.key][0] * size, 20), box.width - 20),
    y: Math.min(Math.max(spec.y + steps[event.key][1] * size, 30), box.height - 20),
  };
  if (state.draft.sensors.some((s) => s !== spec && Math.hypot(s.x - to.x, s.y - to.y) < MIN_SENSOR_GAP)) return;
  const pinned = pinnedTaps(spec.sensor_id);
  Object.assign(spec, to);
  keepTapsInPlace(pinned);
  state.selected = { kind: "sensor", id: spec.sensor_id };
  showDraft();
}

/**
 * A leak right next to a sensor would hide under its bulb, so a click would hit the sensor instead.
 * Draw such a leak just outside the bulb, along its pipe.
 */
function leakPoint(leak) {
  if (leak.tap_id) {
    const tap = state.taps.find((t) => t.tap_id === leak.tap_id);
    const c = tap && tapCenter(tap);
    if (c) return c;
  }
  return clearOfBulbs(leak.location);
}

/** A point on the pipe nudged just clear of the nearest bulb, so a leak drawn there can still be clicked. */
function clearOfBulbs(location) {
  const p = pointOn(location);
  const pipe = state.pipes.get(location.pipe_id);
  if (!p || !pipe) return p;
  const gap = BULB_RADIUS + 8;
  for (const [near, far] of [[pipe.start_sensor_id, pipe.end_sensor_id], [pipe.end_sensor_id, pipe.start_sensor_id]]) {
    const a = state.sensors.get(near), b = state.sensors.get(far);
    if (!a || !b) continue;
    const length = Math.hypot(b.x - a.x, b.y - a.y);
    if (length > 2 * gap && Math.hypot(p.x - a.x, p.y - a.y) < gap) {
      return { x: a.x + ((b.x - a.x) * gap) / length, y: a.y + ((b.y - a.y) * gap) / length };
    }
  }
  return p;
}

/** How many pumps the building has. */
function pumpCount() {
  return state.network.sensors.filter((s) => s.kind === "pump").length;
}

/**
 * Duty/standby: clicking a standby pump runs it; clicking the duty pump hands over to the next pump.
 * Pumps that work together: piped to each other or to the same header. Mirrors PipeNetwork.pump_set.
 */
function pumpSet(sensorId, net = state.network) {
  const pumps = new Set(net.sensors.filter((s) => s.kind === "pump").map((s) => s.sensor_id));
  const neighbours = (node) =>
    net.pipes.filter((p) => p.start_sensor_id === node || p.end_sensor_id === node).map((p) => (p.start_sensor_id === node ? p.end_sensor_id : p.start_sensor_id));
  const near = neighbours(sensorId);
  const shared = near.filter((n) => !pumps.has(n)).flatMap(neighbours);
  return new Set([sensorId, ...[...near, ...shared].filter((id) => pumps.has(id))]);
}

/** The pump now running in a pump's set, for the pump-failure report. */
function runningInSet(pumpId) {
  const set = pumpSet(pumpId);
  const running = state.network.sensors.find((s) => set.has(s.sensor_id) && s.kind === "pump" && !s.standby && !s.failed);
  return running ? sensorName(running.sensor_id) : "No pump in this set: the floors it feeds have no water";
}

/** Repair a failed pump through the API. */
async function repairPump(sensor) {
  try {
    setNetwork(await api(`/api/pumps/${encodeURIComponent(sensor.sensor_id)}/repair`, { method: "POST" }));
    renderAlertStrip();
  } catch (error) {
    alertInPanel(`Could not repair the pump: ${error.message}`);
  }
}

/** Make this pump the running one in its set (the others go on standby). */
async function swapDuty(sensor) {
  const group = pumpSet(sensor.sensor_id);
  const pumps = state.network.sensors.filter((s) => group.has(s.sensor_id) && !s.failed);
  if (pumps.length < 2 && !sensor.standby) return;
  const next = sensor.standby ? sensor : pumps[(pumps.indexOf(sensor) + 1) % pumps.length];
  try {
    setNetwork(await api(`/api/pumps/${encodeURIComponent(next.sensor_id)}/duty`, { method: "PUT" }));
  } catch (error) {
    alertInPanel(`Could not switch pumps: ${error.message}`);
  }
}

/** Take a sensor offline, or bring it back online. */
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

/** A snake_case label in plain words. */
function pretty(label) {
  if (!label) return "unknown";
  return label.replaceAll("_", " ");
}

/** A 0..1 value as a whole percentage. */
function percent(value) {
  return `${Math.round(value * 100)}%`;
}

/** Headline verdict and CSS class for an event: leak, false alarm, sensor fault, pump failure or unheard. */
function verdictOf(outcome) {
  const analysis = outcome.analysis;
  if (outcome.pump_failure) {
    const p = outcome.pump_failure;
    return { kind: "pump", text: p.takeover_pump_id ? `Pump failed · ${p.takeover_pump_id} took over` : `Pump ${p.failed_pump_id} failed` };
  }
  if (!analysis) return { kind: "unheard", text: "Not detected" };
  if (analysis.is_leak) return { kind: "leak", text: `Leak: ${pretty(analysis.label)}` };
  if (analysis.sensor_faults.length > 0 && !analysis.is_leak) {
    const extra = analysis.label === "background_noise" ? " + background noise" : "";
    return { kind: "fault", text: `Sensor fault${extra}` };
  }
  if (analysis.is_false_alarm) return { kind: "false-alarm", text: `False alarm: ${pretty(analysis.label)}` };
  return { kind: "false-alarm", text: "No leak" };
}

/** What the AI should have said for this simulated event type, to mark the verdict right or wrong. */
function expectedKind(eventType) {
  if (eventType === "leak") return "leak";
  if (eventType === "sensor_fault") return "fault";
  if (eventType === "pump_failure") return "pump";
  return "false-alarm";
}

/** A sensor's label and id, for messages. */
function sensorName(id) {
  if (!id) return "none";
  const sensor = state.sensors.get(id);
  return sensor ? `${sensor.label} (${id})` : id;
}

/** Heading for an active leak: at a tap or along a pipe. */
function leakName(leak) {
  return leak.tap_id ? `Leaking tap ${tapName(leak.tap_id)}` : "Active leak";
}

/** A tap's label and id, for messages. */
function tapName(tapId) {
  const tap = (state.network?.taps ?? []).find((t) => t.tap_id === tapId);
  return tap ? `${tap.label} (${tapId})` : tapId;
}

/** Where an event is, in words: pipe, distance from its start, and tap if any. */
function describeLocation(location, tapId = null) {
  if (!location) return "n/a";
  if (tapId) return `${esc(tapName(tapId))}, ${describeLocation(location)}`;
  const pipe = state.pipes.get(location.pipe_id);
  if (!pipe) return "a pipe that is no longer in the building";
  return `${location.offset_m.toFixed(1)} m from ${esc(pipe.start_sensor_id)} on ${esc(pipe.label)}`;
}

/** Show a plain message in the report panel. */
function alertInPanel(message) {
  const report = $("#report");
  report.className = "report";
  report.replaceChildren();
  const banner = document.createElement("div");
  banner.className = "banner unheard";
  banner.textContent = message;
  report.appendChild(banner);
}

/** Report panel during the pause before the AI verdict: which sensors heard it first and second. */
function renderDetected(outcome) {
  const a = outcome.analysis;
  const report = $("#report");
  report.className = "report";
  report.innerHTML = `
    <div class="banner pending">Sound detected · AI analysing…
      ${a.primary_sensor_id ? `<small>Closest: ${esc(sensorName(a.primary_sensor_id))}${a.secondary_sensor_id ? ` · Second: ${esc(sensorName(a.secondary_sensor_id))}` : ""}</small>` : ""}
    </div>`;
  appendWaveforms(report, outcome);
}

/** Full report for an analysed event: verdict, confidence, intensity, location, waveforms, spectrum and summary. */
function renderReport(outcome) {
  const report = $("#report");
  report.className = "report";
  const verdict = verdictOf(outcome);
  const scenario = outcome.scenario;
  const analysis = outcome.analysis;

  const simulated = `${pretty(scenario.event_type)}${scenario.tap_id ? " at a tap" : ""}${["sensor_fault", "pump_failure"].includes(scenario.event_type) ? "" : ` at intensity ${scenario.intensity.toFixed(2)}`}${scenario.fault_kind ? ` + ${pretty(scenario.fault_kind)} on ${scenario.faulty_sensor_id}` : ""}`;

  if (outcome.pump_failure) {
    const p = outcome.pump_failure;
    report.innerHTML = `<div class="banner pump-failed">${esc(verdict.text)}<small>${esc(outcome.note ?? "")}</small></div>
      <dl class="facts"><dt>Failed pump</dt><dd>${esc(sensorName(p.failed_pump_id))}</dd>
      <dt>Now running</dt><dd>${esc(p.takeover_pump_id ? sensorName(p.takeover_pump_id) : runningInSet(p.failed_pump_id))}</dd>
      <dt>Next step</dt><dd>Send a technician to the pump room. Click the failed pump (✕) on the map once it is repaired.</dd></dl>`;
    return;
  }
  if (!analysis) {
    report.innerHTML = `<div class="banner unheard">${verdict.text}<small>${esc(outcome.note ?? "")}</small></div>
      <dl class="facts"><dt>Simulated</dt><dd>${simulated}</dd><dt>Where</dt><dd>${describeLocation(scenario.location, scenario.tap_id)}</dd></dl>${crackNote(outcome)}`;
    return;
  }

  const faults = analysis.sensor_faults.map((f) => esc(`${f.sensor_id}: ${pretty(f.fault_kind)} (${f.detail})`)).join("<br>") || "None";
  const probs = Object.entries(analysis.class_probabilities).sort((x, y) => y[1] - x[1]);
  const probRows = probs
    .map(([name, p], i) => `<div class="prob${i === 0 ? " top" : ""}"><span>${pretty(name)}</span><span class="bar"><span style="width:${(p * 100).toFixed(1)}%"></span></span><span class="val">${percent(p)}</span></div>`)
    .join("");
  const errorText = outcome.location_error_m == null ? "" : ` (error ${outcome.location_error_m.toFixed(1)} m)`;
  const leakFacts = analysis.is_leak
    ? `<dt>Intensity</dt><dd>${analysis.intensity.toFixed(2)}</dd><dt>Severity</dt><dd>${pretty(analysis.severity)}</dd>`
    : "";

  report.innerHTML = `
    <div class="banner ${verdict.kind}">${verdict.text}${outcome.work_order ? ` · ${outcome.work_order}` : ""}
      ${analysis.primary_sensor_id ? `<small>Closest: ${esc(sensorName(analysis.primary_sensor_id))}${analysis.secondary_sensor_id ? ` · Second: ${esc(sensorName(analysis.secondary_sensor_id))}` : ""}</small>` : ""}
    </div>
    <dl class="facts">
      <dt>Confidence</dt><dd>${percent(analysis.confidence)}</dd>
      <dt>Loudness alarm</dt><dd>${loudnessText(outcome)}</dd>
      <dt>Conditions</dt><dd>${scenario.material === "upvc" ? "uPVC plastic pipe" : "Copper pipe"}${scenario.background?.length ? `, ${scenario.background.map(pretty).join(", ")} noise` : ", quiet building"}</dd>
      ${leakFacts}
      <dt>Estimated at</dt><dd>${describeLocation(analysis.estimated_location)}</dd>
      <dt>Simulated</dt><dd>${simulated}</dd>
      <dt>Actually at</dt><dd>${describeLocation(scenario.location, scenario.tap_id)}${errorText}</dd>
      <dt>Sensor faults</dt><dd>${faults}</dd>
    </dl>
    ${probRows ? `<div class="probs">${probRows}</div>` : ""}
    ${crackNote(outcome)}
    <div class="summary" id="summary"><span class="muted">Writing AI summary…</span></div>`;
  appendSpectrum(report, analysis);
  appendWaveforms(report, outcome);
}

/** A strong earthquake is not a leak itself, but it can crack pipes: say which ones are now leaking. */
function crackNote(outcome) {
  const ids = outcome.caused_leak_ids ?? [];
  if (!ids.length) return "";
  const where = ids
    .map((id) => state.leaks?.active.find((l) => l.leak_id === id))
    .filter(Boolean)
    .map((l) => esc(state.pipes.get(l.location.pipe_id)?.label ?? l.location.pipe_id));
  return `<div class="banner leak crack">The shaking cracked ${ids.length === 1 ? "a pipe" : `${ids.length} pipes`}${where.length ? `: ${where.join(", ")}` : ""}. ${ids.length === 1 ? "It is" : "They are"} leaking now; see the red dots.</div>`;
}

/** How the naive loudness alarm would have done on this event, compared with the AI. */
function loudnessText(outcome) {
  const a = outcome.analysis;
  const right = a.loudness_alarm === (outcome.scenario.event_type === "leak");
  return `${a.loudness_alarm ? "would alarm" : "would stay quiet"} (loudest ${a.loudest_level_dbfs.toFixed(0)} dBFS) · ${right ? "right" : "wrong"}`;
}

const BANDS = ["125", "250", "500", "1k", "2k", "4k"];

/** Draw the octave-band spectrum of the closest sensor as a small bar chart. */
function appendSpectrum(container, analysis) {
  const id = analysis.primary_sensor_id ?? Object.keys(analysis.spectra)[0];
  const levels = analysis.spectra?.[id];
  if (!levels) return;
  const wrap = document.createElement("div");
  wrap.className = "spectrum-wrap";
  const top = Math.max(...levels);
  const bars = levels
    .map((v, i) => {
      const h = Math.max(2, Math.min(100, ((v - (top - 45)) / 45) * 100)); // 45 dB window under the loudest band
      const leakBand = i >= 2 && i <= 4;
      return `<div class="sbar${leakBand ? " band" : ""}"><b>${v.toFixed(0)}</b><i style="height:${h}%"></i><span>${BANDS[i]}</span></div>`;
    })
    .join("");
  wrap.innerHTML = `<div class="wave-title">${esc(sensorName(id))} · sound spectrum (dBFS per octave)</div>
    <div class="spectrum">${bars}</div>
    <p class="muted small">Shaded: 500 Hz to 2 kHz, where leak hiss sits. Pumps, traffic and aircon are mostly below 250 Hz.</p>`;
  container.appendChild(wrap);
}

/** Fetch active leaks and water-loss totals, then update the top bar and map. */
async function loadLeaks() {
  try {
    state.leaks = await api("/api/leaks");
  } catch {
    return;
  }
  const l = state.leaks;
  clearRepairedAlert(l.active);
  $("#k-active").textContent = String(l.active.length);
  $("#k-flow").textContent = `${l.leak_flow_lpm.toFixed(1)}`;
  $("#k-lost").textContent = `${Math.round(l.water_lost_l).toLocaleString()} L`;
  $("#k-cost").textContent = `S$${l.cost_sgd.toFixed(2)}`;
  renderLeakStrip(l.active);
  const signature = `${l.active.length}|${JSON.stringify(l.leak_counts ?? {})}`;
  if (!state.editing && state.network && state.leakCount !== signature) {
    state.leakCount = signature;
    draw();
  }
  renderPipeLive();
}

/**
 * How long a leak has been running, in building minutes (the server reports it; older servers only report
 * water lost, which grows at the leak's flow every building minute).
 */
function leakMinutes(leak) {
  if (leak.minutes_running != null) return leak.minutes_running;
  return leak.flow_lpm > 0 ? leak.water_lost_l / leak.flow_lpm : 0;
}

/** Minutes as "12 min" or "1 h 05 min". */
function durationText(minutes) {
  const m = Math.floor(minutes);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** Running-time label shown beside a leak. */
function leakAgeText(leak) {
  return `⏱ ${durationText(leakMinutes(leak))}`;
}

/** Sensor and pump problems in the top bar, so they are seen on every tab, not only on the Sensors tab. */
function sensorAlerts() {
  const alerts = [];
  const readings = state.telemetry?.readings ?? [];
  const group = (health) => readings.filter((r) => r.health === health);
  const ids = (list, extra = () => "") => list.map((r) => `${r.sensor_id}${extra(r)}`).join(", ");
  const pumps = (state.network?.sensors ?? []).filter((s) => s.kind === "pump");
  const failed = pumps.filter((p) => p.failed);
  if (failed.length && noSupply()) {
    alerts.push({ level: "critical", text: "No water supply: every pump has failed", title: `Failed: ${failed.map((p) => p.sensor_id).join(", ")}. Click a failed pump (✕) on the map to repair it.`, view: "map" });
  } else if (failed.length) {
    // One alert per pump set with a failure: each set (zone) runs its own pump.
    const done = new Set();
    for (const pump of failed) {
      if (done.has(pump.sensor_id)) continue;
      const set = pumpSet(pump.sensor_id);
      const members = pumps.filter((p) => set.has(p.sensor_id));
      members.forEach((p) => done.add(p.sensor_id));
      const down = members.filter((p) => p.failed).map((p) => p.sensor_id).join(", ");
      const running = members.find((p) => !p.standby && !p.failed);
      const spare = members.some((p) => p.standby && !p.failed);
      alerts.push(running
        ? { level: "critical", text: `Pump ${down} failed · ${running.sensor_id} running`, title: `${spare ? "A standby pump is still ready." : "No standby left if the running pump fails too."} Click the failed pump (✕) on the map to repair it.`, view: "map" }
        : { level: "critical", text: `No water from pump set ${members.map((p) => p.sensor_id).join("/")}: ${down} failed`, title: "The floors this pump set feeds have no water. Click a failed pump (✕) on the map to repair it.", view: "map" });
    }
  }
  const fault = group("fault"), offline = group("offline"), battery = group("low battery"), flat = group("flat battery");
  // A weak signal is flagged even when the sensor's health shows something else first (such as a low battery).
  const signal = readings.filter((r) => r.signal_dbm < WEAK_SIGNAL_DBM && r.health !== "flat battery" && r.status !== "offline");
  if (flat.length) alerts.push({ level: "warn", text: `Flat battery: ${flat.length > 2 ? `${flat.length} sensors` : ids(flat)}`, title: `${ids(flat)}. They hear nothing and send nothing, so pipes they watch may not be covered. Replace sets them back to 100%.`, view: "sensors", action: { label: "Replace battery", batteries: flat.map((r) => r.sensor_id) } });
  if (fault.length) alerts.push({ level: "warn", text: `Sensor fault: ${fault.length > 2 ? `${fault.length} sensors` : ids(fault)}`, title: `${ids(fault)}. Check the clamp and wiring, then set it back to Listening on the Sensors tab.`, view: "sensors" });
  if (offline.length) alerts.push({ level: "warn", text: `Offline: ${offline.length > 2 ? `${offline.length} sensors` : ids(offline)}`, title: `${ids(offline)}. Pipes they watch may not be covered.`, view: "sensors" });
  if (battery.length) alerts.push({ level: "info", text: `Low battery: ${battery.length > 2 ? `${battery.length} sensors` : ids(battery, (r) => ` (${Math.round(r.battery_pct)}%)`)}`, title: `${ids(battery, (r) => ` ${Math.round(r.battery_pct)}%`)}. Replace sets them back to 100%.`, view: "sensors", action: { label: "Replace battery", batteries: battery.map((r) => r.sensor_id) } });
  if (signal.length) alerts.push({ level: "info", text: `Weak signal: ${signal.length > 2 ? `${signal.length} sensors` : ids(signal)}`, title: `${ids(signal, (r) => ` ${Math.round(r.signal_dbm)} dBm`)}. Fix signal sends a technician to re-seat the antenna.`, view: "sensors", action: { label: "Fix signal", signals: signal.map((r) => r.sensor_id) } });
  return alerts;
}

/** Render the top-bar alert strip, with quick-fix buttons such as Replace battery and Fix signal. */
function renderAlertStrip() {
  const strip = $("#alert-strip");
  if (!strip) return;
  const alerts = sensorAlerts();
  const key = JSON.stringify(alerts);
  if (strip.dataset.key === key) return; // unchanged: keep the buttons (and any hover) as they are
  strip.dataset.key = key;
  strip.replaceChildren(
    ...alerts.map((a) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = `alert-chip ${a.level}`;
      chip.textContent = a.text;
      chip.title = a.title;
      chip.addEventListener("click", () => showView(a.view));
      if (!a.action) return chip;
      const fix = document.createElement("button");
      fix.type = "button";
      fix.className = `alert-chip alert-action ${a.level}`;
      fix.textContent = a.action.label;
      if (a.action.signals) {
        fix.title = `Fix the signal of ${a.action.signals.join(", ")}`;
        fix.addEventListener("click", () => fixSignals(a.action.signals));
      } else {
        fix.title = `Put a fresh battery in ${a.action.batteries.join(", ")}`;
        fix.addEventListener("click", () => replaceBatteries(a.action.batteries));
      }
      const pair = document.createElement("span");
      pair.className = "alert-pair";
      pair.append(chip, fix);
      return pair;
    }),
  );
  const badge = $("#tab-alerts");
  const count = alerts.filter((a) => a.view === "sensors").length;
  badge.hidden = count === 0;
  badge.textContent = String(count);
}

/** Active leaks in the top strip, with how long each has run, so they stay in view on every tab. */
function renderLeakStrip(active) {
  for (const leak of active) {
    const label = state.leakAges.get(leak.leak_id);
    if (label) label.textContent = leakAgeText(leak);
  }
  const strip = $("#leak-strip");
  const badge = $("#tab-leaks");
  badge.hidden = active.length === 0;
  badge.textContent = String(active.length);
  if (!active.length) {
    strip.innerHTML = '<span class="muted">No active leaks</span>';
    return;
  }
  const sorted = [...active].sort((a, b) => leakMinutes(b) - leakMinutes(a));
  strip.replaceChildren(
    ...sorted.map((leak) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "leak-chip";
      const pipe = state.pipes.get(leak.location.pipe_id);
      const dry = leak.flowing === false;
      chip.append(`${leak.tap_id ? `Tap ${tapName(leak.tap_id)}` : pipe?.label ?? leak.location.pipe_id}${leak.cause ? ` (${leak.cause})` : ""} · ${dry ? "no supply, " : ""}leaking `);
      const b = document.createElement("b");
      b.textContent = durationText(leakMinutes(leak));
      chip.append(b);
      chip.title = `${dry ? "No water reaches this pipe (its pumps have failed), so it is losing nothing for now" : `${leak.flow_lpm} L/min`} · ${Math.round(leak.water_lost_l)} L lost. Show on the building map.`;
      chip.addEventListener("click", () => showView("map"));
      return chip;
    }),
  );
}

// "pipe" is one pipe's page (state.pipeDetail), opened by clicking the pipe on the map; it has no tab of its own.
const VIEWS = ["map", "water", "sensors", "events", "pipe"];
const PAGE_TITLE = document.title; // a pipe's page puts the pipe's name in front

/**
 * Show one dashboard tab or a pipe's page (the editor always stays on the map), and put it in the address bar.
 * `push` adds a browser history entry, so the browser's Back button returns from a pipe's page to the map.
 */
function showView(view, { push = false, updateUrl = true } = {}) {
  if (view === "pipe" && !state.pipes.has(state.pipeDetail)) view = "map";
  if (!VIEWS.includes(view)) view = "map";
  if (state.editing) view = "map"; // the editor lives on the map
  if (view !== "pipe" && state.pipeDetail) leavePipePage();
  state.view = view;
  document.body.dataset.view = view;
  for (const button of document.querySelectorAll(".tabs button")) {
    button.setAttribute("aria-selected", String(button.dataset.view === view));
  }
  for (const card of document.querySelectorAll("[data-tab]")) {
    card.classList.toggle("tab-off", !card.dataset.tab.split(" ").includes(view));
  }
  const hash = view === "pipe" ? `pipe=${encodeURIComponent(state.pipeDetail)}` : view;
  if (!updateUrl || location.hash.slice(1) === hash) return;
  try {
    if (push) history.pushState({ pipePage: true }, "", `#${hash}`);
    else history.replaceState(null, "", `#${hash}`);
  } catch {
    /* sandboxed page without history access: the view still switches */
  }
}

/** The view the address names: "#water" is a tab, "#pipe=P-L2-AW" a pipe's page. */
function viewFromHash() {
  const hash = location.hash.slice(1);
  if (hash.startsWith("pipe=")) return { view: "pipe", pipeId: decodeURIComponent(hash.slice(5)) };
  return { view: hash, pipeId: null };
}

/** Show what the address names: on load, and when the browser's Back or Forward button is used. */
function routeFromHash() {
  const { view, pipeId } = viewFromHash();
  if (view === "pipe" && state.pipes.has(pipeId)) openPipePage(pipeId, { updateUrl: false });
  else showView(view === "pipe" ? "map" : view); // an unknown pipe falls back to the map
}

/** Wire up the tab buttons and the browser's Back and Forward buttons, and open the tab named in the address. */
function setupTabs() {
  for (const button of document.querySelectorAll(".tabs button")) {
    button.addEventListener("click", () => showView(button.dataset.view));
  }
  window.addEventListener("popstate", () => {
    const leaving = state.view === "pipe" ? state.pipeDetail : null;
    routeFromHash();
    if (leaving && state.view === "map") focusMapItem(`pipe:${leaving}`); // back where the user clicked
  });
  // A pipe's page waits for the network to load (main calls routeFromHash); until then show the map.
  const { view } = viewFromHash();
  showView(view === "pipe" ? "map" : view, { updateUrl: view !== "pipe" });
}

/** Put keyboard focus on a map item by its focusable() key, scrolling it into view. */
function focusMapItem(key) {
  [...$("#network").querySelectorAll("[data-key]")].find((el) => el.dataset.key === key)?.focus();
}

/**
 * Once the leak behind the last event is repaired, stop blinking its sensors and drop its position markers,
 * so the pipe no longer looks like it is still leaking.
 */
function clearRepairedAlert(active) {
  const markers = state.markers;
  if (state.busy || !markers?.eventId) return;
  if (active.some((leak) => leak.leak_id === markers.eventId)) {
    markers.leakSeen = true; // a real leak (missed or not by the AI); false alarms never get here
    return;
  }
  if (!markers.leakSeen) return;
  clearEventMarkers();
}

// Nothing to repair after a false alarm or a sensor fault, so its markers and blinking go by themselves.
const CALM_MARKER_MS = 6000;
/** Fade the markers of a false alarm (or similar) a few seconds after it, unless a newer event replaced them. */
function fadeEventMarkers(eventId) {
  setTimeout(() => {
    if (state.markers?.eventId !== eventId || state.editing) return;
    clearEventMarkers();
    draw();
  }, CALM_MARKER_MS);
}

/** Clear the blinking sensors and the event's markers on the map. */
function clearEventMarkers() {
  state.alert = null;
  state.markers = null;
  state.activePipeIds = new Set();
  state.leakCount = -1; // force a redraw
}

/** Repair a leak through the API, clearing its markers unless they point at another running leak. */
async function repairLeak(id) {
  state.repairedIds.add(id);
  // Drop the last event's markers (the AI estimate and the dotted ring at the simulated source) unless they still
  // point at a leak that is running, so no stale ring stays behind on the map after a repair.
  const markers = state.markers;
  if (markers) {
    const ids = [markers.eventId, markers.pendingId, ...(markers.causedIds ?? [])].filter(Boolean);
    const running = (state.leaks?.active ?? []).some((leak) => leak.leak_id !== id && ids.includes(leak.leak_id));
    // While the AI is still working on an event, only a repair of that event's own leak clears it.
    if (ids.includes(id) || (!running && !state.busy)) clearEventMarkers();
  }
  try {
    state.leaks = await api(`/api/leaks/${encodeURIComponent(id)}`, { method: "DELETE" });
  } catch {
    /* already repaired */
  }
  state.leakCount = -1;
  loadLeaks();
  loadPipeRecord(); // the repair was logged as maintenance on its pipe
}

/** Pipe material and building noise chosen under Conditions, sent with each simulation. */
function conditions() {
  const form = new FormData($("#conditions"));
  return { material: form.get("material") || null, background: form.getAll("background") };
}

/** Draw each listening sensor's waveform, closest sensor first. */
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
    wrap.innerHTML = `<div class="wave-title"><span class="dot" style="background:${colour}"></span>${esc(sensorName(id))} · waveform</div>`;
    const canvas = document.createElement("canvas");
    wrap.appendChild(canvas);
    container.appendChild(wrap);
    drawWave(canvas, samples, colour);
  }
}

/** Draw one waveform on a canvas, sharp on high-DPI screens. */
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

/** Fetch and show the AI summary (Claude or template) for an event. */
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

/** Add an event to the Events & AI log table (newest first, last 25 kept). */
function addLogRow(outcome) {
  state.log.unshift(outcome);
  state.log = state.log.slice(0, 25);
  const body = $("#log-body");
  body.replaceChildren();
  for (const item of state.log) {
    const verdict = verdictOf(item);
    const faultInjected = Boolean(item.scenario.faulty_sensor_id) && item.scenario.event_type !== "leak";
    const correct =
      verdict.kind === expectedKind(item.scenario.event_type) ||
      verdict.kind === "unheard" ||
      (faultInjected && verdict.kind === "fault");
    const confidence = item.analysis ? percent(item.analysis.confidence) : "–";
    const sensors = item.analysis ? `${item.analysis.primary_sensor_id ?? "–"} / ${item.analysis.secondary_sensor_id ?? "–"}` : "–";
    const error = item.location_error_m == null ? "–" : `${item.location_error_m.toFixed(1)} m`;
    const loud = item.analysis
      ? item.analysis.loudness_alarm === (item.scenario.event_type === "leak")
        ? `<span class="muted">${item.analysis.loudness_alarm ? "alarm" : "quiet"}</span>`
        : `<span class="tag wrong">${item.analysis.loudness_alarm ? "false alarm" : "missed"}</span>`
      : "–";
    const row = document.createElement("tr");
    row.innerHTML = `<td>${new Date(item.created_at).toLocaleTimeString()}</td>
      <td>${pretty(item.scenario.event_type)}${item.scenario.tap_id ? " at tap" : ""}${["sensor_fault", "pump_failure"].includes(item.scenario.event_type) ? "" : ` · ${item.scenario.intensity.toFixed(2)}`}${item.caused_leak_ids?.length ? ` · cracked ${item.caused_leak_ids.length}` : ""}</td>
      <td><span class="tag ${verdict.kind}${correct ? "" : " wrong"}" title="${correct ? "Matches the simulation" : "Does not match the simulation"}">${verdict.text}${item.work_order ? ` · ${item.work_order}` : ""}</span></td>
      <td>${confidence}</td><td>${loud}</td><td>${sensors}</td><td>${error}</td>`;
    body.appendChild(row);
  }
}

/** Promise that resolves after ms milliseconds. */
function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Where the simulated sound came from. A sensor fault makes no sound anywhere, so it has no ring. */
function soundSource(outcome) {
  return outcome.scenario.event_type === "sensor_fault" ? null : outcome.scenario.location;
}

/** Run one simulated event: blink the closest two sensors, pause, then show the AI verdict and update leaks. */
async function runEvent(request) {
  if (state.busy) return;
  state.busy = true;
  setButtonsDisabled(true);
  $("#config-error").hidden = true;
  try {
    const outcome = await api("/api/simulations", { method: "POST", body: JSON.stringify({ ...conditions(), ...request }) });
    await loadLeaks(); // before the report, which names any pipes an earthquake cracked
    const analysis = outcome.analysis;
    state.activePipeIds = new Set([outcome.scenario.location.pipe_id]);
    if (outcome.pump_failure) {
      state.alert = null;
      state.markers = null;
      state.activePipeIds = new Set();
      setNetwork(await api("/api/network"));
      renderAlertStrip();
      renderReport(outcome);
    } else if (!analysis) {
      state.alert = null;
      // Nobody heard it. The ring shows where it happened: an unheard leak keeps it until the leak is repaired,
      // anything else fades like a false alarm.
      state.markers = { truth: soundSource(outcome), estimate: null, calm: true, eventId: outcome.event_id, tapId: outcome.scenario.tap_id, causedIds: outcome.caused_leak_ids ?? [] };
      if (outcome.scenario.event_type !== "leak") fadeEventMarkers(outcome.event_id);
      draw();
      renderReport(outcome);
    } else {
      // Stage 1: detection. Closest bulb blinks red, second yellow.
      state.alert = { primary: analysis.primary_sensor_id, secondary: analysis.secondary_sensor_id, phase: "detected" };
      state.markers = { truth: null, estimate: analysis.estimated_location, calm: false, pendingId: outcome.event_id, tapId: outcome.scenario.tap_id };
      draw();
      renderDetected(outcome);
      await sleep(ANALYSIS_REVEAL_MS);
      // Stage 2: AI verdict. Leaks keep blinking; false alarms and faults calm down.
      const verdict = verdictOf(outcome);
      if (state.alert) state.alert.phase = verdict.kind === "leak" ? "leak" : "calm";
      state.markers = {
        truth: soundSource(outcome),
        estimate: verdict.kind === "fault" ? null : analysis.estimated_location, // a faulty sensor locates nothing
        calm: verdict.kind !== "leak",
        eventId: outcome.event_id, // the active leak's id, so its markers go when it is repaired
        tapId: outcome.scenario.tap_id,
        causedIds: outcome.caused_leak_ids ?? [], // pipes an earthquake cracked
      };
      if (state.repairedIds.has(outcome.event_id)) clearEventMarkers(); // repaired while the AI was still working
      // A false alarm's markers fade. So do an earthquake's: the pipes it cracked keep their own leak markers.
      else if (outcome.scenario.event_type !== "leak") fadeEventMarkers(outcome.event_id);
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

/** Disable the simulate buttons while an event runs. */
function setButtonsDisabled(disabled) {
  for (const button of document.querySelectorAll("#simulate-card button")) button.disabled = disabled;
  $("#btn-edit").disabled = disabled || state.editing;
}

/** Simulation request built from the Configure form. */
function readConfiguredRequest() {
  const form = new FormData($("#config-form"));
  const request = {
    position_fraction: Number(form.get("position")) / 100,
    intensity: Number(form.get("intensity")) / 100,
  };
  for (const key of ["event_type", "pipe_id", "tap_id", "faulty_sensor_id", "fault_kind"]) {
    const value = form.get(key);
    if (value) request[key] = value;
  }
  if (request.tap_id) {
    delete request.pipe_id; // the tap decides where
    delete request.position_fraction;
  }
  if (request.event_type === "sensor_fault") delete request.intensity;
  if (request.event_type === "pump_failure") return { event_type: "pump_failure" }; // the running pump breaks
  return request;
}

/** Fill the Configure form's pipe list. */
function populatePipes() {
  const pipeSelect = $("#pipe-select");
  pipeSelect.replaceChildren(new Option("Random", ""));
  for (const pipe of state.network.pipes) {
    const option = document.createElement("option");
    option.value = pipe.pipe_id;
    option.textContent = `${pipe.label} (${pipe.length_m} m)`;
    pipeSelect.appendChild(option);
  }
  const tapSelect = $("#tap-select");
  const chosen = tapSelect.value;
  tapSelect.replaceChildren(new Option("None: along a pipe", ""));
  for (const tap of state.network.taps ?? []) tapSelect.appendChild(new Option(`${tap.label} (${tap.tap_id})`, tap.tap_id));
  tapSelect.value = [...tapSelect.options].some((o) => o.value === chosen) ? chosen : "";
  updateFaultSensors();
}

/** Fill the Configure form and keep its fault-sensor list in step with the chosen pipe. */
function populateForm() {
  populatePipes();
  $("#pipe-select").addEventListener("change", updateFaultSensors);
  const form = $("#config-form");
  form.position.addEventListener("input", () => ($("#position-out").textContent = `${form.position.value}%`));
  form.intensity.addEventListener("input", () => ($("#intensity-out").textContent = (form.intensity.value / 100).toFixed(2)));
}

/** Offer only the chosen pipe's end sensors as the faulty sensor. */
function updateFaultSensors() {
  const select = $("#fault-sensor-select");
  const pipe = state.pipes.get($("#pipe-select").value);
  select.replaceChildren(new Option("Either pipe end", ""));
  if (!pipe) return;
  for (const id of [pipe.start_sensor_id, pipe.end_sensor_id]) select.appendChild(new Option(sensorName(id), id));
}

/** Start or stop automatic random events. */
function setAuto(enabled) {
  clearInterval(state.autoTimer);
  state.autoTimer = null;
  if (enabled) {
    const interval = Number($("#auto-interval").value);
    state.autoTimer = setInterval(() => runEvent({}), interval);
    runEvent({});
  }
}

/** Show the classifier type and validation accuracy in the top bar. */
async function loadModelInfo() {
  try {
    const model = await api("/api/model");
    const accuracy = model.validation_accuracy == null ? "" : ` · validation accuracy ${percent(model.validation_accuracy)}`;
    const real = model.n_real_recordings ? ` · also learnt from ${model.n_real_recordings} labelled recording(s)` : "";
    const short = model.validation_accuracy == null ? "ready" : `${percent(model.validation_accuracy)} accurate in testing`;
    $("#model-info").textContent = `AI model ${short}${model.n_real_recordings ? ` · ${model.n_real_recordings} real recording(s)` : ""}`;
    $("#model-info").title = `${model.model_type}${accuracy}${real}`;
  } catch (error) {
    $("#model-info").textContent = `Model unavailable: ${error.message}`;
  }
}

// ---- Building editor -----------------------------------------------------------
const PX_PER_M = 20; // guess for a new pipe's default length from its drawn length

const TOOL_HINTS = {
  move: "Drag sensors and taps to move them. Click a sensor, pipe or tap to edit it; click a pipe to add, remove or spread its taps.",
  sensor: "Click a pipe to put a sensor on it (the pipe is split in two and keeps its taps), or click an empty spot to add one; it is piped to the nearest sensor if that box is ticked.",
  pipe: "Click one sensor, then another, to lay a pipe between them.",
  tap: "Click a pipe to add a tap (named after its unit, e.g. #03-05). Drag a tap along its pipe to move it. Select a pipe to spread taps evenly along it.",
  pump: "Click an empty spot to add a pump header with a duty pump and a standby pump, already piped. Once there are pumps, each click adds a standby pump to the nearest pump set, on the same supply. Move, delete or select a pump to change it.",
  delete: "Click a sensor (and its pipes), a pipe (and its taps) or a tap to remove it.",
};

/** CSS class for a sensor in the editor: selected, or the start of a pipe being drawn. */
function editBulbClass(sensor) {
  const selected = state.selected?.kind === "sensor" && state.selected.id === sensor.sensor_id;
  return `edit${selected ? " selected" : ""}${state.pipeStart === sensor.sensor_id ? " pending" : ""}`;
}

/**
 * Each pump set runs one pump, whatever was added, deleted or ticked: keep `prefer` running if it is set to run,
 * else the set's first running pump, else its first pump that isn't `avoid`.
 */
function oneDutyPerSet(d, prefer = null, avoid = null) {
  const done = new Set();
  for (const pump of d.sensors.filter((s) => s.kind === "pump")) {
    if (done.has(pump.sensor_id)) continue;
    const set = pumpSet(pump.sensor_id, d);
    const members = d.sensors.filter((s) => s.kind === "pump" && set.has(s.sensor_id));
    for (const m of members) done.add(m.sensor_id);
    const keep = (prefer && members.includes(prefer) && !prefer.standby ? prefer : null)
      ?? members.find((m) => !m.standby && m !== avoid) ?? members.find((m) => m !== avoid) ?? members[0];
    for (const m of members) {
      m.standby = m !== keep;
      if (/^(Duty|Standby) pump /.test(m.label)) m.label = m.label.replace(/^(Duty|Standby)/, m.standby ? "Standby" : "Duty");
    }
  }
  for (const s of d.sensors) if (s.kind !== "pump") delete s.standby;
}

/** Redraw the editor draft after a change (one duty pump per set, units renumbered). */
function showDraft() {
  const d = state.draft;
  oneDutyPerSet(d);
  renumberUnits();
  state.network = { sensors: d.sensors.map((s) => ({ ...s, status: "edit" })), pipes: d.pipes };
  state.sensors = new Map(state.network.sensors.map((s) => [s.sensor_id, s]));
  state.pipes = new Map(d.pipes.map((p) => [p.pipe_id, p]));
  draw();
  renderSelection();
  $("#draft-stats").textContent = `${d.sensors.length} sensors · ${d.pipes.length} pipes · ${d.taps.length} taps`;
  fillFloorTools();
}

/** Open the building editor on a copy of the saved layout. */
async function openEditor() {
  showView("map"); // also leaves a pipe's page
  setAuto(false);
  $("#auto-toggle").checked = false;
  try {
    const layout = await api("/api/layout");
    state.draft = structuredClone(layout);
    state.draft.taps ??= [];
  } catch (error) {
    alertInPanel(`Could not load the building: ${error.message}`);
    return;
  }
  state.editing = true;
  state.selected = null;
  state.pipeStart = null;
  $("#editor-card").hidden = false;
  $("#simulate-card").hidden = true;
  $("#btn-edit").textContent = "Editing building…";
  $("#btn-edit").disabled = true;
  $("#layout-name").value = state.draft.name;
  setEditorError("");
  setTool("move");
  showDraft();
}

/** Leave the editor without saving and redraw the saved building. */
async function closeEditor() {
  state.editing = false;
  state.draft = null;
  state.selected = null;
  state.pipeStart = null;
  state.alert = null;
  state.markers = null;
  state.activePipeIds = new Set();
  $("#editor-card").hidden = true;
  $("#simulate-card").hidden = false;
  $("#btn-edit").textContent = "Edit building";
  $("#btn-edit").disabled = false;
  setNetwork(await api("/api/network"));
  populatePipes();
}

/** Pick an editor tool (move, sensor, pipe, tap, delete). */
function setTool(tool) {
  state.tool = tool;
  state.pipeStart = null;
  for (const button of document.querySelectorAll("[data-tool]")) button.classList.toggle("on", button.dataset.tool === tool);
  $("#tool-hint").textContent = TOOL_HINTS[tool];
  if (state.editing) showDraft();
}

/** Show or clear the editor's error message. */
function setEditorError(message) {
  $("#editor-error").textContent = message;
  $("#editor-error").hidden = !message;
}

/** First free id of the form prefix1, prefix2 ... */
function nextId(prefix, taken) {
  let n = 1;
  while (taken.has(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
}

/** Drawing coordinates of a mouse event. */
function svgPoint(event) {
  if (event.point) return event.point; // keyboard activation: the middle of the focused pipe
  const root = $("#network");
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(root.getScreenCTM().inverse());
  const box = root.viewBox.baseVal;
  return { x: Math.round(Math.min(Math.max(point.x, 20), box.width - 20)), y: Math.round(Math.min(Math.max(point.y, 30), box.height - 20)) };
}

/** Editor click on empty canvas: add a sensor, pump or riser there, depending on the tool. */
function onCanvasClick(event) {
  if (!state.editing || event.target !== $("#network")) return;
  if (state.tool === "sensor") {
    const point = snapPoint(svgPoint(event), event, null);
    try {
      const id = addSensorAt(point);
      if ($("#auto-join").checked) joinToNearest(id);
      state.selected = { kind: "sensor", id };
      setEditorError("");
    } catch (error) {
      setEditorError(error.message);
    }
  } else if (state.tool === "pump") {
    const point = snapPoint(svgPoint(event), event, null);
    try {
      const id = state.draft.sensors.some((s) => s.kind === "pump") ? addPumpToSet(point) : addPumpSet(point);
      state.selected = { kind: "sensor", id };
      setEditorError("");
    } catch (error) {
      setEditorError(error.message);
    }
  } else {
    state.selected = null;
    state.pipeStart = null;
  }
  showDraft();
}

/** Editor click on a sensor: select, delete, or start/finish a pipe, depending on the tool. */
function onEditSensorClick(sensor) {
  const d = state.draft;
  const id = sensor.sensor_id;
  if (state.tool === "delete") {
    d.sensors = d.sensors.filter((s) => s.sensor_id !== id);
    d.pipes = d.pipes.filter((p) => p.start_sensor_id !== id && p.end_sensor_id !== id);
    dropOrphanTaps();
    state.selected = null;
  } else if (state.tool === "pipe") {
    if (!state.pipeStart || state.pipeStart === id) {
      state.pipeStart = state.pipeStart === id ? null : id;
    } else {
      const start = state.pipeStart;
      const exists = d.pipes.some((p) => new Set([p.start_sensor_id, p.end_sensor_id, start, id]).size === 2);
      if (exists) {
        setEditorError(`A pipe already joins ${start} and ${id}.`);
      } else {
        const a = state.sensors.get(start);
        const length = Math.max(1, Math.round((Math.hypot(a.x - sensor.x, a.y - sensor.y) / PX_PER_M) * 2) / 2);
        const pipeId = nextId("PIPE-", new Set(d.pipes.map((p) => p.pipe_id)));
        d.pipes.push({ pipe_id: pipeId, label: `Pipe ${start} to ${id}`, start_sensor_id: start, end_sensor_id: id, length_m: length, material: "copper" });
        state.selected = { kind: "pipe", id: pipeId };
        setEditorError("");
      }
      state.pipeStart = null;
    }
  } else {
    state.selected = { kind: "sensor", id };
  }
  showDraft();
}

/** Drop taps whose pipe was deleted. */
function dropOrphanTaps() {
  const pipes = new Set(state.draft.pipes.map((p) => p.pipe_id));
  state.draft.taps = state.draft.taps.filter((t) => pipes.has(t.pipe_id));
}

// Pumps come as in the default building: a header (HDR) with a duty pump and a standby pump under it,
// each piped to the header. Once there are pumps, each click adds one more standby pump to the nearest set.
const PUMP_DROP = 80, PUMP_SPACING = 90;
/** Add a pump header with a duty/standby pair at a point, optionally joined to the nearest riser. */
function addPumpSet({ x, y }, header = "HDR", join = $("#auto-join").checked) {
  const d = state.draft;
  d.sensors.push({ sensor_id: header, label: header === "HDR" ? "Pump header" : `Pump header ${header.slice(4)}`, x, y });
  if (join) joinToNearest(header);
  const pipeIds = new Set(d.pipes.map((p) => p.pipe_id));
  const taken = new Set(d.sensors.map((s) => s.sensor_id));
  let first = null;
  const running = d.sensors.some((s) => s.kind === "pump" && !s.standby); // a pump elsewhere already runs
  for (const [i, dx] of [-PUMP_SPACING / 2, PUMP_SPACING / 2].entries()) {
    const id = nextId("PUMP-", taken);
    taken.add(id);
    first ??= id;
    const standby = (header === "HDR" && running) || i > 0; // a separate zone's set runs its own duty pump
    d.sensors.push({ sensor_id: id, label: `${standby ? "Standby" : "Duty"} pump ${id.slice(5)}`, x: x + dx, y: y + PUMP_DROP, kind: "pump", standby });
    d.pipes.push({ pipe_id: uniqueId(`P-${id}`, pipeIds), label: `${id} to header`, start_sensor_id: header, end_sensor_id: id, length_m: 2, material: "copper" });
  }
  return first;
}

/** Every pump in the set that `id` belongs to (pumps piped to each other or to the same header). */
function pumpSetMembers(d, id) {
  const members = new Set([id]);
  for (let grew = true; grew; ) {
    grew = false;
    for (const m of [...members]) for (const other of pumpSet(m, d)) if (!members.has(other)) (members.add(other), (grew = true));
  }
  return d.sensors.filter((s) => members.has(s.sensor_id));
}

/**
 * One more standby pump, in the pump set nearest the click, so it shares that set's supply and header.
 * It is piped to the set's header (HDR...), or, in a set without one (a single PUMP feeding the riser),
 * to the pump that feeds the building, as the generated layouts do. It lines up to the right of the set.
 */
function addPumpToSet(point) {
  const d = state.draft;
  const pumps = d.sensors.filter((s) => s.kind === "pump");
  const nearest = pumps.reduce((best, s) => (Math.hypot(s.x - point.x, s.y - point.y) < Math.hypot(best.x - point.x, best.y - point.y) ? s : best));
  const members = pumpSetMembers(d, nearest.sensor_id);
  const ids = new Set(members.map((m) => m.sensor_id));
  const neighbours = (id) => d.pipes.flatMap((p) => (p.start_sensor_id === id ? [p.end_sensor_id] : p.end_sensor_id === id ? [p.start_sensor_id] : []));
  const outside = members.flatMap((m) => neighbours(m.sensor_id).filter((n) => !ids.has(n)));
  const header = outside.find((n) => n.startsWith("HDR")) ?? outside.find((n, i) => outside.indexOf(n) !== i);
  const feeder = members.find((m) => neighbours(m.sensor_id).some((n) => !ids.has(n))) ?? members.find((m) => !m.standby) ?? members[0];
  const joinTo = header ?? feeder.sensor_id;
  const right = members.reduce((r, m) => (m.x > r.x ? m : r));
  let x = right.x + PUMP_SPACING;
  const y = right.y;
  while (d.sensors.some((s) => Math.hypot(s.x - x, s.y - y) < 40) && x < 3900) x += PUMP_SPACING / 2;
  if (x > 3900) throw new Error("There is no room for another pump to the right of this pump set.");
  const id = nextId("PUMP-", new Set(d.sensors.map((s) => s.sensor_id)));
  d.sensors.push({ sensor_id: id, label: `Standby pump ${id.slice(5)}`, x, y, kind: "pump", standby: true });
  d.pipes.push({ pipe_id: uniqueId(`P-${id}`, new Set(d.pipes.map((p) => p.pipe_id))), label: `${id} to ${joinTo}`, start_sensor_id: joinTo, end_sensor_id: id, length_m: 2, material: "copper" });
  return id;
}

// Snap: line a sensor up with another sensor's row or column when it comes within a few pixels,
// otherwise round to a 10 px grid. Untick "Snap" or hold Alt while dragging to place freely.
const SNAP_GRID = 10, SNAP_ALIGN = 14, MIN_SENSOR_GAP = 16;
/** True when snapping is on and Alt is not held. */
function snapOn(event) {
  return $("#snap").checked && !event.altKey;
}

/** Snap a dragged sensor in line with other sensors (shown as guides), else to the grid. */
function snapPoint(point, event, self) {
  state.snapGuides = [];
  if (!snapOn(event)) return point;
  const others = state.draft.sensors.filter((s) => s !== self);
  const axis = (key) => {
    const near = others.reduce((best, s) => (Math.abs(s[key] - point[key]) < Math.abs((best?.[key] ?? Infinity) - point[key]) ? s : best), null);
    if (near && Math.abs(near[key] - point[key]) <= SNAP_ALIGN) {
      state.snapGuides.push({ key, value: near[key] });
      return near[key];
    }
    return Math.round(point[key] / SNAP_GRID) * SNAP_GRID;
  };
  return { x: axis("x"), y: axis("y") };
}

/** Fraction along a pipe (0 at its start sensor) nearest to a point on the drawing. */
function fractionAlong(pipe, point) {
  const a = state.sensors.get(pipe.start_sensor_id), b = state.sensors.get(pipe.end_sensor_id);
  const vx = b.x - a.x, vy = b.y - a.y;
  const t = ((point.x - a.x) * vx + (point.y - a.y) * vy) / Math.max(vx * vx + vy * vy, 1);
  return Math.round(Math.min(Math.max(t, 0.02), 0.98) * 1000) / 1000;
}

/** Editor click on a pipe: select, delete, split with a new sensor, or add a tap, depending on the tool. */
function onEditPipeClick(pipe, event) {
  if (state.tool === "delete") {
    state.draft.pipes = state.draft.pipes.filter((p) => p.pipe_id !== pipe.pipe_id);
    dropOrphanTaps();
    state.selected = null;
  } else if (state.tool === "tap") {
    const id = addTap(pipe, fractionAlong(pipe, svgPoint(event)));
    state.selected = { kind: "tap", id };
  } else if (state.tool === "sensor") {
    try {
      const id = splitPipeWithSensor(pipe, fractionAlong(pipe, svgPoint(event)));
      state.selected = { kind: "sensor", id };
      setEditorError("");
    } catch (error) {
      setEditorError(error.message);
    }
  } else {
    state.selected = { kind: "pipe", id: pipe.pipe_id };
  }
  showDraft();
}

/** Editor click on a tap: select or delete it. */
function onEditTapClick(tap) {
  if (state.drag?.moved) return;
  if (state.tool === "delete") {
    state.draft.taps = state.draft.taps.filter((t) => t.tap_id !== tap.tap_id);
    state.selected = null;
  } else {
    state.selected = { kind: "tap", id: tap.tap_id };
  }
  showDraft();
}

/** Start dragging a tap along its pipe. */
function startTapDrag(event, tap) {
  if (!state.editing || state.tool !== "move") return;
  event.preventDefault();
  event.stopPropagation();
  state.drag = { tapId: tap.tap_id, moved: false };
  state.selected = { kind: "tap", id: tap.tap_id };
}

/** Start dragging a sensor; taps on its pipes are pinned where they are. */
function startDrag(event, sensor) {
  if (!state.editing || state.tool !== "move") return;
  event.preventDefault();
  state.drag = { id: sensor.sensor_id, moved: false, taps: pinnedTaps(sensor.sensor_id) };
  state.selected = { kind: "sensor", id: sensor.sensor_id };
}

/**
 * Taps on the pipes of a sensor being dragged stay where they are on the drawing, not where they are along the pipe,
 * so moving a sensor (e.g. one just put between two taps) doesn't drag the taps with it.
 */
function pinnedTaps(sensorId) {
  const d = state.draft;
  const at = (id) => d.sensors.find((s) => s.sensor_id === id);
  const pipes = new Map(d.pipes.filter((p) => p.start_sensor_id === sensorId || p.end_sensor_id === sensorId).map((p) => [p.pipe_id, p]));
  return d.taps
    .filter((t) => pipes.has(t.pipe_id))
    .map((t) => {
      const pipe = pipes.get(t.pipe_id);
      const a = at(pipe.start_sensor_id), b = at(pipe.end_sensor_id);
      const f = t.position_fraction;
      return { tap: t, pipe, x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f };
    });
}

/** Move pinned taps back to their old drawing positions after a sensor moves. */
function keepTapsInPlace(pinned) {
  const at = (id) => state.draft.sensors.find((s) => s.sensor_id === id);
  for (const { tap, pipe, x, y } of pinned) {
    const a = at(pipe.start_sensor_id), b = at(pipe.end_sensor_id);
    const vx = b.x - a.x, vy = b.y - a.y;
    const t = ((x - a.x) * vx + (y - a.y) * vy) / Math.max(vx * vx + vy * vy, 1);
    tap.position_fraction = Math.round(Math.min(Math.max(t, 0.05), 0.95) * 1000) / 1000;
  }
}

/** Drag in progress: move the sensor (snapped) or slide the tap along its pipe. */
function onDragMove(event) {
  if (!state.drag) return;
  if (state.drag.tapId) {
    const spec = state.draft.taps.find((t) => t.tap_id === state.drag.tapId);
    const pipe = state.pipes.get(spec.pipe_id);
    if (pipe) {
      const f = fractionAlong(pipe, svgPoint(event));
      spec.position_fraction = snapOn(event) ? Math.min(0.95, Math.max(0.05, Math.round(f * 20) / 20)) : f; // 5% steps
    }
    state.drag.moved = true;
    showDraft();
    return;
  }
  const spec = state.draft.sensors.find((s) => s.sensor_id === state.drag.id);
  const to = snapPoint(svgPoint(event), event, spec);
  // Never drop a sensor on top of another one: the two bulbs couldn't be told apart or clicked.
  if (state.draft.sensors.some((s) => s !== spec && Math.hypot(s.x - to.x, s.y - to.y) < MIN_SENSOR_GAP)) return;
  Object.assign(spec, to);
  keepTapsInPlace(state.drag.taps ?? []);
  state.drag.moved = true;
  showDraft();
}

// ---- Quick add: sensible names, sensors on pipes, taps spread along pipes ----

/** Floor number at a height on the drawing, from the floor rows; null away from any floor. */
function levelAt(y) {
  return draftRows().find((r) => Math.abs(r.y - y) < 40)?.level ?? null;
}

/** Floor number of a pipe, from its sensor names or its height; null if unknown. */
function pipeLevel(pipe) {
  const ends = [pipe.start_sensor_id, pipe.end_sensor_id];
  const named = ends.map((id) => id.match(/^L(\d+)-/)).find(Boolean);
  if (named) return Number(named[1]);
  const [a, b] = ends.map((id) => state.draft.sensors.find((s) => s.sensor_id === id));
  return a && b ? levelAt((a.y + b.y) / 2) : null;
}

/** Add a sensor at a point, named after its floor, refusing spots too close to another sensor. */
function addSensorAt({ x, y }) {
  const d = state.draft;
  const near = d.sensors.find((s) => Math.hypot(s.x - x, s.y - y) < MIN_SENSOR_GAP);
  if (near) throw new Error(`Too close to ${near.sensor_id}: put the new sensor a little further away.`);
  const level = levelAt(y);
  const id = nextId(level ? `L${level}-S` : "S", new Set(d.sensors.map((s) => s.sensor_id)));
  d.sensors.push({ sensor_id: id, label: level ? `Level ${level} sensor ${id.split("-S")[1]}` : `Sensor ${id.slice(1)}`, x, y });
  return id;
}

/** Pipe length in metres from drawing distance, to the nearest half metre (at least 1 m). */
function pipeLength(a, b) {
  return Math.max(1, Math.round((Math.hypot(a.x - b.x, a.y - b.y) / PX_PER_M) * 2) / 2);
}

/** Pipe a new sensor to the nearest other one: uPVC along a floor, copper up and down. */
function joinToNearest(id) {
  const d = state.draft;
  const me = d.sensors.find((s) => s.sensor_id === id);
  const others = d.sensors.filter((s) => s !== me);
  if (!others.length) return;
  const near = others.reduce((best, s) => (Math.hypot(s.x - me.x, s.y - me.y) < Math.hypot(best.x - me.x, best.y - me.y) ? s : best));
  if (Math.hypot(near.x - me.x, near.y - me.y) > 450) return;
  const flat = Math.abs(near.y - me.y) < 30;
  d.pipes.push({
    pipe_id: nextId("PIPE-", new Set(d.pipes.map((p) => p.pipe_id))),
    label: `Pipe ${near.sensor_id} to ${id}`,
    start_sensor_id: near.sensor_id,
    end_sensor_id: id,
    length_m: pipeLength(near, me),
    material: flat ? "upvc" : "copper",
  });
}

/** Put a sensor on a pipe: the pipe becomes two, lengths split where it was clicked, and its taps stay where they were. */
function splitPipeWithSensor(pipe, fraction) {
  const d = state.draft;
  const a = d.sensors.find((s) => s.sensor_id === pipe.start_sensor_id);
  const b = d.sensors.find((s) => s.sensor_id === pipe.end_sensor_id);
  const f = Math.min(Math.max(fraction, 0.1), 0.9);
  const id = addSensorAt({ x: Math.round(a.x + (b.x - a.x) * f), y: Math.round(a.y + (b.y - a.y) * f) });
  const first = Math.max(0.5, Math.round(pipe.length_m * f * 2) / 2);
  const second = Math.max(0.5, Math.round((pipe.length_m - first) * 2) / 2);
  const rest = {
    ...pipe,
    pipe_id: uniqueId(`${pipe.pipe_id}-2`, new Set(d.pipes.map((p) => p.pipe_id))),
    label: `${pipe.label} (part 2)`.slice(0, 60),
    start_sensor_id: id,
    length_m: second,
  };
  const original = d.pipes.find((p) => p.pipe_id === pipe.pipe_id);
  Object.assign(original, { end_sensor_id: id, length_m: first });
  d.pipes.push(rest);
  const clamp = (v) => Math.round(Math.min(Math.max(v, 0.02), 0.98) * 1000) / 1000;
  for (const tap of d.taps.filter((t) => t.pipe_id === pipe.pipe_id)) {
    if (tap.position_fraction < f) tap.position_fraction = clamp(tap.position_fraction / f);
    else Object.assign(tap, { pipe_id: rest.pipe_id, position_fraction: clamp((tap.position_fraction - f) / (1 - f)) });
  }
  return id;
}

/** A new tap named after its unit: #03-05 is level 3, the next unit number free on that floor. */
function addTap(pipe, fraction) {
  const d = state.draft;
  const level = pipeLevel(pipe);
  const taken = new Set(d.taps.map((t) => t.tap_id));
  if (!level) {
    const id = nextId("TAP-", taken);
    d.taps.push({ tap_id: id, label: `Tap ${id.slice(4)}`, pipe_id: pipe.pipe_id, position_fraction: fraction });
    return id;
  }
  const prefix = `#${String(level).padStart(2, "0")}-`;
  const used = new Set(d.taps.map((t) => Number(t.label.split(prefix)[1]?.slice(0, 2)) || 0));
  let unit = 1;
  while (used.has(unit)) unit++; // the lowest free unit number, so removed units are reused
  const id = nextId(`T-L${level}-U`, taken);
  d.taps.push({ tap_id: id, label: `Unit ${prefix}${String(unit).padStart(2, "0")}`, pipe_id: pipe.pipe_id, position_fraction: fraction });
  return id;
}

/** One more tap, in the middle of the biggest gap along the pipe (ends included). */
function addTapInGap(pipe) {
  const spots = [0, ...state.draft.taps.filter((t) => t.pipe_id === pipe.pipe_id).map((t) => t.position_fraction).sort((a, b) => a - b), 1];
  if (spots.length - 2 >= 12) throw new Error("A pipe can have at most 12 taps.");
  let best = 0;
  for (let i = 1; i < spots.length - 1; i++) if (spots[i + 1] - spots[i] > spots[best + 1] - spots[best]) best = i;
  addTap(pipe, Math.round(((spots[best] + spots[best + 1]) / 2) * 1000) / 1000);
}

/** − 1 takes off the tap added most recently to this pipe (new taps go to the end of the list). */
function removeLastTap(pipe) {
  const d = state.draft;
  const mine = d.taps.filter((t) => t.pipe_id === pipe.pipe_id);
  if (!mine.length) throw new Error("This pipe has no taps.");
  const last = mine[mine.length - 1];
  d.taps = d.taps.filter((t) => t !== last);
}

// Keep unit numbers in order: on each floor, taps named "Unit #FF-NN" are numbered 01, 02, …
// from left to right (then top to bottom), so adding or deleting a tap renumbers the rest.
const UNIT_LABEL = /^Unit #\d+-\d+$/;
/** Renumber tap units left to right on each floor (#FF-01, #FF-02 ...). */
function renumberUnits() {
  const d = state.draft;
  if (!d) return;
  const byId = new Map(d.sensors.map((s) => [s.sensor_id, s]));
  const pipes = new Map(d.pipes.map((p) => [p.pipe_id, p]));
  const floors = new Map();
  for (const tap of d.taps) {
    if (!UNIT_LABEL.test(tap.label)) continue; // a name typed by hand stays as it is
    const pipe = pipes.get(tap.pipe_id);
    const a = pipe && byId.get(pipe.start_sensor_id), b = pipe && byId.get(pipe.end_sensor_id);
    if (!a || !b) continue;
    const level = pipeLevel(pipe) ?? Number(tap.label.match(/#(\d+)-/)[1]);
    const at = { x: a.x + (b.x - a.x) * tap.position_fraction, y: a.y + (b.y - a.y) * tap.position_fraction };
    if (!floors.has(level)) floors.set(level, []);
    floors.get(level).push({ tap, at });
  }
  for (const [level, list] of floors) {
    list.sort((p, q) => p.at.x - q.at.x || p.at.y - q.at.y);
    const prefix = `#${String(level).padStart(2, "0")}-`;
    list.forEach(({ tap }, i) => (tap.label = `Unit ${prefix}${String(i + 1).padStart(2, "0")}`));
  }
}

/** Replace a pipe's taps with `count` taps spaced evenly, reusing the old names first. */
function spreadTaps(pipe, count) {
  if (!(Number.isInteger(count) && count >= 0 && count <= 12)) throw new Error("Use a whole number of taps, 0 to 12, on one pipe.");
  const d = state.draft;
  const old = d.taps.filter((t) => t.pipe_id === pipe.pipe_id).sort((x, y) => x.position_fraction - y.position_fraction);
  d.taps = d.taps.filter((t) => t.pipe_id !== pipe.pipe_id);
  for (let i = 0; i < count; i++) {
    const fraction = Math.round(((i + 1) / (count + 1)) * 1000) / 1000;
    if (old[i]) d.taps.push({ ...old[i], position_fraction: fraction });
    else addTap(pipe, fraction);
  }
}

/** Branch pipes: both ends on the same floor and neither a pump. */
function isBranch(pipe) {
  const [a, b] = [pipe.start_sensor_id, pipe.end_sensor_id].map((id) => state.draft.sensors.find((s) => s.sensor_id === id));
  return a && b && a.kind !== "pump" && b.kind !== "pump" && Math.abs(a.y - b.y) < 30 && levelAt(a.y) !== null;
}

/** Put count taps on every branch pipe that has none. */
function fillEmptyBranches(count) {
  const d = state.draft;
  if (!(Number.isInteger(count) && count >= 1 && count <= 12)) throw new Error("Use a whole number of taps per branch, 1 to 12.");
  const empty = d.pipes.filter((p) => isBranch(p) && !d.taps.some((t) => t.pipe_id === p.pipe_id));
  if (!empty.length) throw new Error("Every branch pipe already has taps.");
  for (const pipe of [...empty].sort((x, y) => Math.min(...ends(x)) - Math.min(...ends(y)))) spreadTaps(pipe, count);
  return empty.length;
}

/**
 * Set every branch pipe in the building to `count` taps, spaced evenly along each branch.
 * Existing taps keep their names (and settings) where they can; extra ones are removed.
 */
function setAllBranches(count) {
  const d = state.draft;
  if (!(Number.isInteger(count) && count >= 0 && count <= 12)) throw new Error("Use a whole number of taps per branch, 0 to 12.");
  const branches = d.pipes.filter(isBranch);
  if (!branches.length) throw new Error("There are no branch pipes yet. Add a floor or a riser with branches first.");
  for (const pipe of [...branches].sort((x, y) => Math.min(...ends(x)) - Math.min(...ends(y)))) spreadTaps(pipe, count);
  return branches.length;
}

/** x of each end of a pipe in the draft. */
function ends(pipe) {
  return [pipe.start_sensor_id, pipe.end_sensor_id].map((id) => state.draft.sensors.find((s) => s.sensor_id === id)?.x ?? 0);
}

/** Delete the top floor (its sensors, pipes and taps). */
function removeTopFloor() {
  const d = state.draft;
  const rows = draftRows();
  if (rows.length < 2) throw new Error("Keep at least one floor.");
  const top = new Set(rows[rows.length - 1].sensors.map((s) => s.sensor_id));
  d.sensors = d.sensors.filter((s) => !top.has(s.sensor_id));
  d.pipes = d.pipes.filter((p) => !top.has(p.start_sensor_id) && !top.has(p.end_sensor_id));
  dropOrphanTaps();
}

// ---- Floor tools: copy a floor several times, add a riser through every floor ----

/** Floors of the draft, bottom to top. Sensors named L<n>-... give the floor number; pumps and plant are left out. */
function draftRows() {
  const sensors = state.draft.sensors;
  const named = sensors.some((s) => isFloorId(s.sensor_id));
  const lowest = Math.max(...sensors.map((s) => s.y));
  const rows = [];
  for (const s of [...sensors].sort((a, b) => b.y - a.y)) {
    if (s.kind === "pump" || (named ? !isFloorId(s.sensor_id) : s.y === lowest)) continue;
    const row = rows.find((r) => Math.abs(r.y - s.y) < 30);
    if (row) row.sensors.push(s);
    else rows.push({ y: s.y, sensors: [s] });
  }
  rows.forEach((r, i) => {
    const m = r.sensors.map((s) => s.sensor_id.match(/^L(\d+)-/)).find(Boolean);
    r.level = m ? Number(m[1]) : i + 1;
  });
  return rows;
}

/** Fill the floor tools' floor list from the draft. */
function fillFloorTools() {
  const rows = draftRows();
  const select = $("#copy-floor");
  const chosen = select.value;
  select.replaceChildren(...rows.map((r, i) => new Option(`Level ${r.level} (${r.sensors.length} sensors)`, i)));
  if ([...select.options].some((o) => o.value === chosen)) select.value = chosen;
  else if (rows.length) select.value = String(rows.length - 1);
  showRiserSpot();
}

// A new wing goes to the right of everything on the floors, a set gap clear of the last wing's east end.
const WING_WEST = 190, WING_EAST = 170;
/** Where a new riser would go: a set gap right of the last wing or left of the first. */
function riserSpot() {
  const rows = draftRows();
  const xs = rows.flatMap((r) => r.sensors.map((s) => s.x));
  if (!xs.length) return null;
  const gap = Number($("#riser-gap").value) > 0 ? Number($("#riser-gap").value) : 100;
  const branches = $("#riser-branches").checked;
  if ($("#riser-side").value === "left") return Math.round(Math.min(...xs) - gap - (branches ? WING_EAST : 0));
  return Math.round(Math.max(...xs) + gap + (branches ? WING_WEST : 0));
}

/** Make room on the left: move the whole building right so a new wing at x keeps its west branch on the drawing. */
function roomOnLeft(x, branches, ownPumps = false) {
  const need = 60 + Math.max(branches ? WING_WEST : 0, ownPumps ? PUMP_SPACING / 2 : 0) - x;
  if (need <= 0) return x;
  for (const s of state.draft.sensors) s.x += need;
  return x + need;
}

/** Describe where Add riser will put the new wing. */
function showRiserSpot() {
  const x = riserSpot();
  const side = $("#riser-side").value === "left" ? "left of the first wing" : "right of the last wing";
  $("#riser-where").textContent = x === null ? "" : `The new riser goes ${side} (x = ${x}), clear of the existing wings${x < 60 + WING_WEST ? "; the building shifts right to make room" : ""}.`;
}

// The server's limits for a building (see BuildingLayout and SensorSpec).
const LAYOUT_LIMITS = { sensors: 200, pipes: 400, taps: 800, size: 4000 };
/** Throw if the draft passes the building limits (sensors, pipes, taps, drawing size). */
function checkDraftLimits(d) {
  for (const [key, label] of [["sensors", "sensors"], ["pipes", "pipes"], ["taps", "taps"]]) {
    const n = (d[key] ?? []).length;
    if (n > LAYOUT_LIMITS[key]) throw new Error(`That would make ${n} ${label}; a building can have at most ${LAYOUT_LIMITS[key]}.`);
  }
  if (d.sensors.some((s) => s.x < 0 || s.y < 0 || s.x > LAYOUT_LIMITS.size || s.y > LAYOUT_LIMITS.size)) {
    throw new Error(`That would go past the edge of the drawing (${LAYOUT_LIMITS.size} px). Use a smaller gap, fewer copies, or remove a wing first.`);
  }
}

/** Floor and riser tools change many things at once: if the result breaks a limit, nothing is changed. */
function runFloorTool(work) {
  const before = JSON.stringify(state.draft);
  try {
    work();
    checkDraftLimits(state.draft);
    setEditorError("");
    state.selected = null;
  } catch (error) {
    state.draft = JSON.parse(before);
    setEditorError(error.message);
  }
  showDraft();
}

/** An id no longer than 24 characters that isn't taken yet, and reserve it. */
function uniqueId(base, taken) {
  let id = base.slice(0, 24);
  for (let n = 2; taken.has(id); n++) id = `${base.slice(0, 20)}-${n}`;
  taken.add(id);
  return id;
}

/** Rename "Level n"/"Ln" references in an id or label to another floor number. */
function renumber(text, from, to) {
  return text.replace(new RegExp(`(Level |L)${from}(?!\\d)`, "g"), `$1${to}`);
}

/** Copy a floor (sensors, pipes, taps) count times on top, renumbering and joining the risers. */
function copyFloor(index, count) {
  const d = state.draft;
  let rows = draftRows();
  if (!rows[index]) throw new Error("Pick a floor to copy.");
  if (!(Number.isInteger(count) && count >= 1 && count <= 10)) throw new Error("Make a whole number of copies, 1 to 10, at a time.");
  const gap = rows.length > 1 ? Math.abs(rows[rows.length - 1].y - rows[rows.length - 2].y) : 120;
  const room = rows[rows.length - 1].y - gap * count - 40;
  if (room < 0) for (const s of d.sensors) s.y += -room; // make space above by moving the building down
  rows = draftRows();
  const source = rows[index];
  const ids = new Set(source.sensors.map((s) => s.sensor_id));
  const sensorIds = new Set(d.sensors.map((s) => s.sensor_id));
  const pipeIds = new Set(d.pipes.map((p) => p.pipe_id));
  const tapIds = new Set(d.taps.map((t) => t.tap_id));
  const inside = d.pipes.filter((p) => ids.has(p.start_sensor_id) && ids.has(p.end_sensor_id));
  const byId = new Map(d.sensors.map((s) => [s.sensor_id, s]));
  // Pipes from this floor down to the one below (risers): each copy joins the floor under it the same way.
  const down = d.pipes.filter((p) => {
    const [a, b] = [byId.get(p.start_sensor_id), byId.get(p.end_sensor_id)];
    return (ids.has(a.sensor_id) && !ids.has(b.sensor_id) && b.y > source.y + 30) || (ids.has(b.sensor_id) && !ids.has(a.sensor_id) && a.y > source.y + 30);
  });
  let below = rows[rows.length - 1];
  let level = Math.max(...rows.map((r) => r.level));
  for (let k = 0; k < count; k++) {
    level += 1;
    const y = below.y - gap;
    const map = new Map();
    const made = source.sensors.map((s) => {
      const id = uniqueId(isFloorId(s.sensor_id) ? s.sensor_id.replace(/^L\d+-/, `L${level}-`) : `${s.sensor_id}-${level}`, sensorIds);
      map.set(s.sensor_id, id);
      return { ...s, sensor_id: id, label: renumber(s.label, source.level, level).slice(0, 60), y };
    });
    d.sensors.push(...made);
    for (const p of inside) {
      const id = uniqueId(renumber(p.pipe_id, source.level, level), pipeIds);
      d.pipes.push({ ...p, pipe_id: id, label: renumber(p.label, source.level, level).slice(0, 60), start_sensor_id: map.get(p.start_sensor_id), end_sensor_id: map.get(p.end_sensor_id) });
      for (const t of d.taps.filter((t) => t.pipe_id === p.pipe_id)) {
        const label = renumber(t.label, source.level, level).replace(/#\d+-/, `#${String(level).padStart(2, "0")}-`);
        d.taps.push({ tap_id: uniqueId(renumber(t.tap_id, source.level, level), tapIds), label: label.slice(0, 60), pipe_id: id, position_fraction: t.position_fraction });
      }
    }
    for (const p of down) {
      const mine = ids.has(p.start_sensor_id) ? p.start_sensor_id : p.end_sensor_id;
      const x = byId.get(mine).x;
      const under = below.sensors.find((s) => Math.abs(s.x - x) < 8);
      if (!under) continue;
      d.pipes.push({ ...p, pipe_id: uniqueId(`P-RISER-${map.get(mine)}`, pipeIds), label: `Riser, below level ${level}`, start_sensor_id: under.sensor_id, end_sensor_id: map.get(mine) });
    }
    below = { y, sensors: made };
  }
}

/** Add a riser wing at x with a base node, optionally branches and units on each floor and its own pumps. */
function addRiser(x, withBranches, ownPumps = false) {
  const d = state.draft;
  const rows = draftRows();
  if (!rows.length) throw new Error("Add at least one floor first.");
  if (x === null) throw new Error("Add at least one floor first.");
  if (!(x >= 40 && x <= 3800)) throw new Error("The building is too wide for another riser here. Use a smaller gap.");
  const taken = new Set(d.sensors.map((s) => s.sensor_id));
  const pipeIds = new Set(d.pipes.map((p) => p.pipe_id));
  const used = new Set(d.sensors.map((s) => s.sensor_id.match(/^L\d+-([A-Z])$/)?.[1]).filter(Boolean));
  const letter = [..."ABCDEFGHJKMNPQSTUVWXYZ"].find((c) => !used.has(c));
  const clear = (px, py) => !d.sensors.some((s) => Math.hypot(s.x - px, s.y - py) < 40);
  if (!rows.every((r) => clear(x, r.y))) throw new Error("Another sensor is in the way there. Pick a different x.");
  const mainHeader = d.sensors.find((s) => s.sensor_id === "HDR");
  let below;
  if (ownPumps) {
    // A separate pressure zone: this riser gets its own header with a duty and a standby pump.
    const headerY = mainHeader?.y ?? Math.max(...rows.map((r) => r.y)) + 110;
    const header = uniqueId(`HDR-${letter}`, taken);
    addPumpSet({ x, y: headerY }, header, false);
    taken.add(header);
    for (const s of d.sensors) taken.add(s.sensor_id);
    for (const p of d.pipes) pipeIds.add(p.pipe_id);
    below = header;
  } else {
    // Feed it from the pump header if there is one, else from the pump room.
    const feed = mainHeader ?? d.sensors.find((s) => s.kind === "pump" && !s.standby) ?? d.sensors.find((s) => s.sensor_id === "PUMP");
    if (!feed) throw new Error("Add a pump first, or tick \"Own pumps\", so the riser has somewhere to draw water from.");
    below = feed.sensor_id;
  }
  const feed = d.sensors.find((s) => s.sensor_id === below);
  if (!ownPumps && feed.sensor_id === "HDR" && clear(x, feed.y)) {
    // A base node beside the header, like the other wings, so the riser rises straight up from it.
    const base = uniqueId(`BASE-${letter}`, taken);
    d.sensors.push({ sensor_id: base, label: `Riser ${letter} base`, x, y: feed.y });
    d.pipes.push({ pipe_id: uniqueId(`P-HDR-${letter}`, pipeIds), label: `Header to riser ${letter}`, start_sensor_id: feed.sensor_id, end_sensor_id: base, length_m: 6, material: "copper" });
    below = base;
  }
  const tapIds = new Set(d.taps.map((t) => t.tap_id));
  const addUnits = (pipeId, level, side) => {
    // Two flats per branch, numbered after the units already on that floor (#FF-NN).
    const prefix = `#${String(level).padStart(2, "0")}-`;
    let n = Math.max(0, ...d.taps.map((t) => (t.label.includes(prefix) ? Number(t.label.split(prefix)[1]?.slice(0, 2)) || 0 : 0)));
    for (const [i, fraction] of (side === "W" ? [0.7, 0.35] : [0.35, 0.7]).entries()) { // left to right on the map
      n += 1;
      const tapId = uniqueId(`T-L${level}-${letter}${side}-${i + 1}`, tapIds);
      d.taps.push({ tap_id: tapId, label: `Unit ${prefix}${String(n).padStart(2, "0")}`, pipe_id: pipeId, position_fraction: fraction });
    }
  };
  for (const row of rows) {
    const id = uniqueId(`L${row.level}-${letter}`, taken);
    d.sensors.push({ sensor_id: id, label: `Level ${row.level} riser ${letter}`, x, y: row.y });
    d.pipes.push({ pipe_id: uniqueId(`P-RISER-${letter}${row.level}`, pipeIds), label: `Riser ${letter}, below level ${row.level}`, start_sensor_id: below, end_sensor_id: id, length_m: below === feed.sensor_id ? 15 : 12, material: "copper" });
    if (withBranches) {
      for (const [side, dx, length] of [["W", -190, 15], ["E", 170, 18]]) {
        if (!clear(x + dx, row.y)) continue;
        const branch = uniqueId(`L${row.level}-${letter}${side}`, taken);
        d.sensors.push({ sensor_id: branch, label: `Level ${row.level} ${letter} ${side === "W" ? "west" : "east"}`, x: x + dx, y: row.y });
        const branchPipe = uniqueId(`P-L${row.level}-${letter}${side}`, pipeIds);
        d.pipes.push({ pipe_id: branchPipe, label: `Level ${row.level} ${letter} ${side === "W" ? "west" : "east"} branch`, start_sensor_id: id, end_sensor_id: branch, length_m: length, material: "upvc" });
        addUnits(branchPipe, row.level, side);
      }
    }
    below = id;
  }
}

/** Show the editor's form for the selected sensor, pipe or tap. */
function renderSelection() {
  const box = $("#editor-selection");
  const sel = state.selected;
  const item = sel?.kind === "sensor"
    ? state.draft.sensors.find((s) => s.sensor_id === sel.id)
    : sel?.kind === "pipe" ? state.draft.pipes.find((p) => p.pipe_id === sel.id)
    : sel?.kind === "tap" ? state.draft.taps.find((t) => t.tap_id === sel.id) : null;
  if (!item) {
    box.innerHTML = `<p class="muted">Nothing selected.</p>`;
    return;
  }
  const lengthField = sel.kind === "pipe"
    ? `<label>Length (m)<input type="number" id="sel-length" min="0.5" max="500" step="0.5" value="${item.length_m}"></label>
       <label>Material<select id="sel-material">${Object.entries(MATERIAL_NAMES)
         .map(([v, n]) => `<option value="${v}"${(item.material ?? "copper") === v ? " selected" : ""}>${n === "uPVC" ? "uPVC plastic" : "Copper"}</option>`)
         .join("")}</select></label>
       <div class="tap-tools">
         <strong>Taps on this pipe</strong>
         <div class="row">
           <button type="button" id="sel-tap-less" title="Remove the last tap on this pipe">− 1</button>
           <input type="number" id="sel-tap-count" min="0" max="12" value="${state.draft.taps.filter((t) => t.pipe_id === item.pipe_id).length}" aria-label="Number of taps">
           <button type="button" id="sel-tap-more" title="Add one tap in the biggest gap">+ 1</button>
           <button type="button" id="sel-spread" class="primary">Spread evenly</button>
         </div>
         <p class="hint">+ 1 adds a tap in the biggest gap. To put a tap at an exact spot, choose <b>Add tap</b> above and click the pipe there.</p>
       </div>
       <p class="muted">Joins ${esc(item.start_sensor_id)} and ${esc(item.end_sensor_id)}. Length drives the acoustics; the drawing is only a schematic.</p>`
    : sel.kind === "tap"
    ? `<label>Position along the pipe (%)<input type="number" id="sel-position" min="2" max="98" step="1" value="${Math.round(item.position_fraction * 100)}"></label>
       <p class="muted">On ${esc(item.pipe_id)}. Drag it to move it along the pipe.</p>`
    : `<label>Type<select id="sel-kind"><option value="sensor"${item.kind === "pump" ? "" : " selected"}>Sensor</option><option value="pump"${item.kind === "pump" ? " selected" : ""}>Pump (with sensor)</option></select></label>
       ${item.kind === "pump" ? `<label class="chk"><input type="checkbox" id="sel-standby"${item.standby ? " checked" : ""}> On standby (kept ready, not running)</label>` : ""}
       <p class="muted">Position ${Math.round(item.x)}, ${Math.round(item.y)} on the drawing.</p>`;
  const kind = { pipe: "Pipe", sensor: "Sensor", tap: "Tap" }[sel.kind];
  box.innerHTML = `<p><strong>${kind} ${esc(sel.id)}</strong></p>
    <label>Label<input type="text" id="sel-label" maxlength="60" value="${esc(item.label)}"></label>${lengthField}`;
  $("#sel-label").addEventListener("input", (e) => {
    item.label = e.target.value;
  });
  $("#sel-length")?.addEventListener("input", (e) => {
    const value = Number(e.target.value);
    const fits = value >= 0.5 && value <= 500;
    if (fits) item.length_m = value;
    setEditorError(fits || e.target.value === "" ? "" : `A pipe is 0.5 to 500 m long; it stays at ${item.length_m} m.`);
  });
  $("#sel-position")?.addEventListener("change", (e) => {
    const value = Number(e.target.value);
    if (value >= 2 && value <= 98) item.position_fraction = value / 100;
    showDraft();
  });
  $("#sel-kind")?.addEventListener("change", (e) => {
    item.kind = e.target.value;
    item.standby = item.kind === "pump" && state.draft.sensors.some((s) => s !== item && s.kind === "pump" && !s.standby);
    showDraft();
  });
  $("#sel-standby")?.addEventListener("change", (e) => {
    // Running one pump puts the rest of its set on standby; standing the running pump down hands over to the next.
    item.standby = e.target.checked;
    oneDutyPerSet(state.draft, item.standby ? null : item, item.standby ? item : null);
    setEditorError(item.standby || e.target.checked === item.standby ? "" : "This is the only pump in its set, so it keeps running.");
    showDraft();
  });
  const tapCountChange = (delta) => {
    runFloorTool(() => (delta > 0 ? addTapInGap(item) : removeLastTap(item)));
    state.selected = { kind: "pipe", id: item.pipe_id };
    showDraft();
  };
  $("#sel-tap-more")?.addEventListener("click", () => tapCountChange(1));
  $("#sel-tap-less")?.addEventListener("click", () => tapCountChange(-1));
  $("#sel-spread")?.addEventListener("click", () => {
    runFloorTool(() => spreadTaps(item, Number($("#sel-tap-count").value)));
    state.selected = { kind: "pipe", id: item.pipe_id };
    showDraft();
  });
  $("#sel-material")?.addEventListener("change", (e) => {
    item.material = e.target.value;
    showDraft();
  });
}

/** Sensors that no pump reaches through the pipes. */
function unfedSensors(d) {
  const pumps = d.sensors.filter((s) => s.kind === "pump").map((s) => s.sensor_id);
  if (!pumps.length) return [];
  const seen = new Set(pumps);
  const todo = [...pumps];
  while (todo.length) {
    const n = todo.pop();
    for (const p of d.pipes) {
      const other = p.start_sensor_id === n ? p.end_sensor_id : p.end_sensor_id === n ? p.start_sensor_id : null;
      if (other && !seen.has(other)) {
        seen.add(other);
        todo.push(other);
      }
    }
  }
  return d.sensors.filter((s) => !seen.has(s.sensor_id)).map((s) => s.sensor_id);
}

/** An API validation error in plain words. */
function describeError(error) {
  return error.message.replace(/^\[|\]$/g, "").replace(/Value error, /g, "");
}

/** Validate the draft, warn once about parts no pump reaches, and save it with PUT /api/layout. */
async function saveDraft() {
  const d = state.draft;
  d.name = $("#layout-name").value.trim() || "Custom building";
  for (const item of [...d.sensors, ...d.pipes, ...d.taps]) {
    if (!item.label?.trim()) item.label = item.sensor_id ?? item.pipe_id ?? item.tap_id; // a cleared name falls back to the id
  }
  if (d.sensors.length < 2 || d.pipes.length < 1) {
    setEditorError("A building needs at least two sensors and one pipe.");
    return;
  }
  const piped = new Set(d.pipes.flatMap((p) => [p.start_sensor_id, p.end_sensor_id]));
  const loose = d.sensors.filter((s) => !piped.has(s.sensor_id)).map((s) => s.sensor_id);
  if (loose.length) {
    setEditorError(`Connect or delete sensors without a pipe: ${loose.join(", ")}.`);
    return;
  }
  // Parts of the building that no pump reaches get no water. Say so once; a second Save keeps it as drawn.
  const unfed = unfedSensors(d);
  const key = unfed.join();
  if (unfed.length && state.unfedWarned !== key) {
    state.unfedWarned = key;
    setEditorError(`No pump reaches ${unfed.length} sensor${unfed.length > 1 ? "s" : ""} (${unfed.slice(0, 6).join(", ")}${unfed.length > 6 ? ", …" : ""}), so they get no water. Pipe them to the rest of the building, or click Save again to keep it like this.`);
    return;
  }
  state.unfedWarned = null;
  try {
    await api("/api/layout", { method: "PUT", body: JSON.stringify(d) });
    await closeEditor();
    alertInPanel(`Saved "${d.name}". New events use the edited building.`);
  } catch (error) {
    setEditorError(`Could not save: ${describeError(error)}`);
  }
}

/** Replace the draft with a generated block from the Generate form (saved only on Save). */
async function generateLayout(event) {
  event.preventDefault();
  const form = new FormData(event.target);
  const body = Object.fromEntries([...form.entries()].map(([k, v]) => [k, k.endsWith("material") ? v : Number(v)]));
  try {
    state.draft = structuredClone(await api("/api/layout/generate", { method: "POST", body: JSON.stringify(body) }));
    $("#layout-name").value = state.draft.name;
    state.selected = null;
    setEditorError("");
    showDraft();
  } catch (error) {
    setEditorError(`Could not generate: ${describeError(error)}`);
  }
}

// Ready-made buildings. Each is generated like "Start from a generated block"; the tower then gets a
// second riser with its own pumps, a separate pressure zone. "default" is the building the app starts with.
const PRESETS = {
  default: { params: {} },
  small: { params: { floors: 2, risers: 1, pumps: 1 }, name: "Small block" },
  midrise: { params: { floors: 6, risers: 3, pumps: 3 }, name: "Mid-rise block" },
  tower: { params: { floors: 8, risers: 1, pumps: 2 }, name: "Tower, two pump zones", ownZone: true },
};

/** Replace the draft with a preset building (generated by the API), keeping the old one on failure. */
async function loadPreset(key) {
  const preset = PRESETS[key];
  if (!preset) return;
  const before = state.draft;
  try {
    state.draft = structuredClone(await api("/api/layout/generate", { method: "POST", body: JSON.stringify(preset.params) }));
    if (preset.name) state.draft.name = preset.name;
    if (preset.ownZone) {
      const xs = draftRows().flatMap((r) => r.sensors.map((s) => s.x));
      addRiser(Math.round(Math.max(...xs) + 100 + WING_WEST), true, true);
    }
    checkDraftLimits(state.draft);
    $("#layout-name").value = state.draft.name;
    state.selected = null;
    setEditorError("");
  } catch (error) {
    state.draft = before;
    setEditorError(`Could not load the preset: ${describeError(error)}`);
  }
  showDraft();
}

/** Copy the draft as JSON to the clipboard. */
async function copyLayout() {
  try {
    await navigator.clipboard.writeText(JSON.stringify(state.draft, null, 2));
    setEditorError("");
    $("#tool-hint").textContent = "Layout JSON copied.";
  } catch {
    $("#layout-json").value = JSON.stringify(state.draft, null, 2);
    $("#json-details").open = true;
  }
}

/** Pasted JSON must hold a drawable building before it replaces the draft; otherwise the draft stays as it was. */
function checkedImport(layout) {
  const isObject = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
  const isId = (x) => typeof x === "string" && /^[A-Za-z0-9_-]{1,24}$/.test(x);
  const isNumber = (x) => typeof x === "number" && Number.isFinite(x);
  const label = (x, id) => (typeof x === "string" && x.trim() ? x.slice(0, 60) : id);
  if (!isObject(layout) || !Array.isArray(layout.sensors) || !Array.isArray(layout.pipes)) throw new Error("expected sensors and pipes lists");
  if (layout.taps != null && !Array.isArray(layout.taps)) throw new Error("taps must be a list");
  const sensors = layout.sensors.map((s, i) => {
    if (!isObject(s) || !isId(s.sensor_id)) throw new Error(`sensor ${i + 1} needs a sensor_id of letters, digits, - or _`);
    if (!isNumber(s.x) || !isNumber(s.y)) throw new Error(`sensor ${s.sensor_id} needs numeric x and y`);
    const kind = s.kind === "pump" ? "pump" : "sensor";
    return { sensor_id: s.sensor_id, label: label(s.label, s.sensor_id), x: s.x, y: s.y, kind, standby: kind === "pump" && s.standby === true };
  });
  const sensorIds = new Set(sensors.map((s) => s.sensor_id));
  const pipes = layout.pipes.map((p, i) => {
    if (!isObject(p) || !isId(p.pipe_id)) throw new Error(`pipe ${i + 1} needs a pipe_id of letters, digits, - or _`);
    for (const end of [p.start_sensor_id, p.end_sensor_id]) {
      if (!sensorIds.has(end)) throw new Error(`pipe ${p.pipe_id} joins unknown sensor ${String(end).slice(0, 30)}`);
    }
    if (!isNumber(p.length_m)) throw new Error(`pipe ${p.pipe_id} needs a numeric length_m`);
    return { ...p, label: label(p.label, p.pipe_id) };
  });
  const pipeIds = new Set(pipes.map((p) => p.pipe_id));
  const taps = (layout.taps ?? []).map((t, i) => {
    if (!isObject(t) || !isId(t.tap_id)) throw new Error(`tap ${i + 1} needs a tap_id of letters, digits, - or _`);
    if (!pipeIds.has(t.pipe_id)) throw new Error(`tap ${t.tap_id} is on unknown pipe ${String(t.pipe_id).slice(0, 30)}`);
    if (!isNumber(t.position_fraction) || t.position_fraction < 0 || t.position_fraction > 1) throw new Error(`tap ${t.tap_id} needs a position_fraction from 0 to 1`);
    return { tap_id: t.tap_id, label: label(t.label, t.tap_id), pipe_id: t.pipe_id, position_fraction: t.position_fraction };
  });
  const name = typeof layout.name === "string" && layout.name.trim() ? layout.name.slice(0, 80) : "Imported building";
  return { name, sensors, pipes, taps };
}

/** Replace the draft with the pasted JSON, if it describes a drawable building. */
function importLayout() {
  const previous = state.draft;
  try {
    state.draft = checkedImport(JSON.parse($("#layout-json").value));
    $("#layout-name").value = state.draft.name;
    state.selected = null;
    setEditorError("");
    showDraft();
  } catch (error) {
    state.draft = previous;
    showDraft();
    setEditorError(`Could not read that JSON: ${error.message}`);
  }
}

/** Wire up every editor button and form. */
function setupEditor() {
  $("#btn-edit").addEventListener("click", openEditor);
  $("#btn-taps-auto").addEventListener("click", resetTaps);
  $("#btn-cancel-edit").addEventListener("click", closeEditor);
  $("#btn-save-layout").addEventListener("click", saveDraft);
  $("#generate-form").addEventListener("submit", generateLayout);
  $("#btn-load-preset").addEventListener("click", () => loadPreset($("#preset-pick").value));
  $("#btn-reset-default").addEventListener("click", () => {
    $("#preset-pick").value = "default";
    loadPreset("default");
  });
  $("#btn-copy-floor").addEventListener("click", () => runFloorTool(() => copyFloor(Number($("#copy-floor").value), Number($("#copy-count").value))));
  $("#btn-add-floor").addEventListener("click", () => runFloorTool(() => copyFloor(draftRows().length - 1, 1)));
  $("#btn-remove-floor").addEventListener("click", () => runFloorTool(removeTopFloor));
  $("#btn-fill-taps").addEventListener("click", () => runFloorTool(() => fillEmptyBranches(Number($("#fill-tap-count").value))));
  $("#btn-set-all-taps").addEventListener("click", () => runFloorTool(() => setAllBranches(Number($("#fill-tap-count").value))));
  $("#btn-add-riser").addEventListener("click", () =>
    runFloorTool(() => {
      const gap = Number($("#riser-gap").value);
      if (!(gap >= 40 && gap <= 1000)) throw new Error("Set the gap from the nearest wing between 40 and 1000.");
      const branches = $("#riser-branches").checked;
      const spot = riserSpot();
      const ownPumps = $("#riser-own-pumps").checked;
      addRiser(spot === null ? null : roomOnLeft(spot, branches, ownPumps), branches, ownPumps);
    }),
  );
  $("#riser-gap").addEventListener("input", showRiserSpot);
  $("#riser-branches").addEventListener("change", showRiserSpot);
  $("#riser-side").addEventListener("change", showRiserSpot);
  $("#btn-copy-layout").addEventListener("click", copyLayout);
  $("#btn-import-layout").addEventListener("click", importLayout);
  for (const button of document.querySelectorAll("[data-tool]")) button.addEventListener("click", () => setTool(button.dataset.tool));
  const root = $("#network");
  root.addEventListener("click", onCanvasClick);
  root.addEventListener("pointermove", onDragMove);
  window.addEventListener("pointerup", () => {
    const wasDragging = Boolean(state.drag?.moved);
    state.drag = null;
    state.snapGuides = [];
    if (wasDragging && state.editing) showDraft(); // clear the snap guides
  });
}

/** Click a tap to simulate an event right at it: a leak, unless Configure names another event type. */
function runAtTap(tap) {
  const request = readConfiguredRequest();
  delete request.pipe_id;
  delete request.position_fraction;
  delete request.faulty_sensor_id;
  request.tap_id = tap.tap_id;
  if (!request.event_type || ["sensor_fault", "pump_failure"].includes(request.event_type)) request.event_type = "leak";
  runEvent(request);
}

/** Simulate an event at the clicked point of a pipe. */
function runAtPipe(pipe, event) {
  // Click a pipe to simulate an event exactly there, using the configured event type and intensity.
  const a = state.sensors.get(pipe.start_sensor_id);
  const b = state.sensors.get(pipe.end_sensor_id);
  const p = svgPoint(event);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const t = Math.min(0.98, Math.max(0.02, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy || 1)));
  const request = readConfiguredRequest();
  if (request.event_type === "pump_failure") request.event_type = "leak"; // a pipe can't have a pump failure
  delete request.tap_id; // clicking a pipe places the event on the pipe
  request.pipe_id = pipe.pipe_id;
  request.position_fraction = Math.round(t * 1000) / 1000;
  if (request.faulty_sensor_id && ![pipe.start_sensor_id, pipe.end_sensor_id].includes(request.faulty_sensor_id)) {
    delete request.faulty_sensor_id;
  }
  runEvent(request);
}

// ---- Pipe details: click a pipe for its asset record and maintenance history (a SQLite database on the server) ----

const CONDITION_NAMES = { good: "Good", fair: "Fair", poor: "Poor", critical: "Critical" };
const KIND_NAMES = {
  inspection: "Inspection",
  leak_repair: "Leak repair",
  repair: "Repair",
  replacement: "Replacement",
  flushing: "Flushing",
  other: "Other",
};
const SOURCE_TAGS = {
  system: ["automatic", "Logged by the dashboard when the leak was repaired"],
  demo: ["demo data", "Made-up starting history for the demo; delete it once real records are in"],
};

/** `<option>`s for a { value: label } map, with one selected. */
function options(names, selected = null) {
  return Object.entries(names)
    .map(([value, label]) => `<option value="${value}"${value === selected ? " selected" : ""}>${esc(label)}</option>`)
    .join("");
}

/** A "YYYY-MM-DD" date as a local Date (new Date("YYYY-MM-DD") would read it as UTC midnight). */
function parseIsoDate(iso) {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day);
}

/** Today as "YYYY-MM-DD" in the viewer's time zone. */
function todayIso() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

/** "9 Dec 2026", or a dash for no date. */
function formatDate(iso) {
  if (!iso) return "—";
  return parseIsoDate(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** The gap between two dates in words: "12 days", "5 months", "3.5 years". */
function spanText(from, to) {
  const days = Math.round(Math.abs(to - from) / 86_400_000);
  if (days < 45) return `${days} day${days === 1 ? "" : "s"}`;
  const months = Math.round(days / 30.44);
  if (months < 24) return `${months} months`;
  return `${Number((days / 365.25).toFixed(1))} years`; // "2 years", not "2.0 years"
}

/** "today", "5 months ago", or "" for no date. */
function agoText(iso) {
  if (!iso) return "";
  const date = parseIsoDate(iso), today = parseIsoDate(todayIso());
  return date >= today ? "today" : `${spanText(date, today)} ago`;
}

/** "every 12 months" as "every year", and so on. */
function monthsText(months) {
  if (months % 12 === 0) return months === 12 ? "every year" : `every ${months / 12} years`;
  return months === 1 ? "every month" : `every ${months} months`;
}

/**
 * Go to a pipe's page and load its record. The address becomes #pipe=<id> (a new history entry, so the browser's
 * Back button returns to the map), and focus moves to the page title so screen readers announce the new page.
 */
function openPipePage(pipeId, { updateUrl = true } = {}) {
  if (!state.pipes.has(pipeId)) return;
  if (state.pipeDetail !== pipeId) {
    state.pipeRecord = null;
    state.pipeRecordError = null;
    state.pipeEditingDetails = false;
    setPipeError("");
  }
  state.pipeDetail = pipeId;
  showView("pipe", { push: updateUrl, updateUrl });
  renderPipeDetails();
  loadPipeRecord();
  loadRecording();
  window.scrollTo({ top: 0 });
  $("#pd-title").focus({ preventScroll: true });
}

/** Forget the open pipe (showView calls this when another tab or the map is shown). */
function leavePipePage() {
  listeningLeakId = null;
  leakPlayer?.close(); // stops any sound, and clears a leftover note
  recordingPlayer?.close();
  document.title = PAGE_TITLE;
  state.pipeDetail = null;
  state.pipeRecord = null;
  state.pipeRecordError = null;
  state.pipeEditingDetails = false;
}

/** The page's Back button: like the browser's Back button when the map is the page before, else straight to the map. */
function backToMap() {
  const pipeId = state.pipeDetail;
  if (history.state?.pipePage) {
    history.back(); // the popstate handler shows the map and focuses the pipe
    return;
  }
  showView("map"); // opened from a link or a reload: there is no map entry to go back to
  focusMapItem(`pipe:${pipeId}`);
}

/** The small locator map: every pipe in grey, this one highlighted, so the page shows where the section is. */
function renderPipeWhere(pipe) {
  const root = $("#pd-where");
  if (root.dataset.pipe === pipe.pipe_id && root.dataset.layout === String(state.network.pipes.length)) return;
  root.dataset.pipe = pipe.pipe_id;
  root.dataset.layout = String(state.network.pipes.length);
  root.replaceChildren();
  const xs = state.network.sensors.map((s) => s.x), ys = state.network.sensors.map((s) => s.y);
  const pad = 24;
  const minX = Math.min(...xs) - pad, minY = Math.min(...ys) - pad;
  root.setAttribute("viewBox", `${minX} ${minY} ${Math.max(...xs) - minX + pad} ${Math.max(...ys) - minY + pad}`);
  root.setAttribute("aria-label", `Locator map: ${pipe.label} highlighted among the building's pipes`);
  const line = (p, cls) => {
    const a = state.sensors.get(p.start_sensor_id), b = state.sensors.get(p.end_sensor_id);
    return svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: cls }, root);
  };
  for (const p of state.network.pipes) if (p.pipe_id !== pipe.pipe_id) line(p, "where-pipe");
  line(pipe, "where-this");
  for (const id of [pipe.start_sensor_id, pipe.end_sensor_id]) {
    const s = state.sensors.get(id);
    svg("circle", { cx: s.x, cy: s.y, r: 9, class: "where-end" }, root);
  }
}

/** Fetch the open pipe's record and show it. Does nothing when no pipe is open. */
async function loadPipeRecord() {
  const pipeId = state.pipeDetail;
  if (!pipeId) return;
  try {
    const record = await api(`/api/pipes/${encodeURIComponent(pipeId)}/record`);
    if (state.pipeDetail !== pipeId) return; // another pipe was opened meanwhile
    state.pipeRecord = record;
    state.pipeRecordError = null;
  } catch (error) {
    if (state.pipeDetail !== pipeId) return;
    state.pipeRecordError = error.message === "Not Found"
      ? "Pipe records are not available on this server."
      : `Could not load the pipe record: ${error.message}`;
  }
  renderPipeDetails();
}

/** Show or clear the page's error line. */
function setPipeError(message) {
  $("#pd-error").textContent = message;
  $("#pd-error").hidden = !message;
}

/** Redraw the whole page for the open pipe: heading, locator map, live leak status and its record. */
function renderPipeDetails() {
  const pipe = state.pipes.get(state.pipeDetail);
  if (!pipe || state.editing) return;
  $("#pd-title").textContent = pipe.label;
  document.title = `${pipe.label} · Acoustic Leak Detector`;
  $("#pd-facts").textContent =
    `${pipe.pipe_id} · ${pipe.length_m} m ${MATERIAL_NAMES[pipe.material] ?? "copper"} · ` +
    `from ${sensorName(pipe.start_sensor_id)} to ${sensorName(pipe.end_sensor_id)}`;
  renderPipeLive();
  renderPipeRecord();
}

/** Live status from the leak feed: leaks running on this pipe (each with a Repair button), a coverage gap, and its leak count. Called every second. */
function renderPipeLive() {
  const pipe = state.pipes.get(state.pipeDetail);
  if (!pipe || state.editing) return;
  const leaks = (state.leaks?.active ?? []).filter((leak) => leak.location.pipe_id === pipe.pipe_id);
  const count = state.leaks?.leak_counts?.[pipe.pipe_id] ?? 0;
  const parts = [];
  if (leaks.length) {
    const lpm = leaks.reduce((sum, leak) => sum + leak.flow_lpm, 0);
    const rows = leaks
      .map((leak) => {
        const where = `${leak.location.offset_m.toFixed(1)} m from ${sensorName(pipe.start_sensor_id)}`;
        const listening = listeningLeakId === leak.leak_id;
        return `<li><span>${esc(where)} · ${leak.flow_lpm.toFixed(1)} L/min · running ${durationText(leakMinutes(leak))}` +
          `${leak.work_order ? ` · ${esc(leak.work_order)}` : ""}${leak.flowing === false ? " · no water, silent" : ""}</span>` +
          `<span class="pd-leak-actions">` +
          `<button type="button" class="small" data-action="listen-leak" data-leak="${esc(leak.leak_id)}" ` +
          `aria-label="Listen to the leak ${esc(where)}"${listening ? ' aria-current="true"' : ""}>🔊 Listen</button>` +
          `<button type="button" class="small" data-action="repair-leak" data-leak="${esc(leak.leak_id)}" ` +
          `aria-label="Repair the leak ${esc(where)}">Repair</button></span></li>`;
      })
      .join("");
    parts.push(
      `<div class="banner leak">Leaking now: ${leaks.length} active leak${leaks.length === 1 ? "" : "s"}, ${lpm.toFixed(1)} L/min` +
        `<ul class="pd-leaks">${rows}</ul><small>A repair is logged in the maintenance history automatically.</small></div>`,
    );
  }
  if (pipe.covered === false) {
    parts.push('<div class="banner unheard">Not monitored<small>No two working sensors bracket this pipe, so a leak here could go unheard.</small></div>');
  }
  parts.push(
    `<p class="muted small">${count ? `${count} simulated leak${count === 1 ? "" : "s"}` : "No simulated leaks"} on this pipe since the totals were last reset.</p>`,
  );
  // The leak being listened to was repaired (here or on the map): stop its sound.
  if (listeningLeakId && !leaks.some((leak) => leak.leak_id === listeningLeakId)) closeListen("The leak was repaired, so it has gone quiet.");
  const box = $("#pd-live");
  const html = parts.join("");
  if (box.dataset.html === html) return; // only touch the DOM on a change
  const focused = box.contains(document.activeElement) ? document.activeElement : null;
  box.innerHTML = html;
  box.dataset.html = html;
  if (focused?.dataset.leak) { // the running times tick every second: keep keyboard focus on the same button
    const again = [...box.querySelectorAll("[data-leak]")]
      .find((el) => el.dataset.leak === focused.dataset.leak && el.dataset.action === focused.dataset.action);
    (again ?? $("#pd-title")).focus({ preventScroll: true });
  }
}

// ---- Sound players: a leak's sound, and every pipe's last ten seconds. The server synthesises each as a stereo WAV ----

const EVENT_SOUND_NAMES = {
  leak: "Leak starts",
  fan: "Fan",
  tapping: "Tapping",
  running_water: "Running water",
  sensor_fault: "Sensor fault",
  thunderstorm: "Thunder",
  lightning: "Lightning",
  earthquake: "Earthquake",
};

let audioContext = null; // one for the page, made on the first click (browsers only allow sound after one)

/**
 * Plays a sound from a pipe's two sensors (one per WAV channel): a row per sensor with its waveform and a Play button,
 * a stereo button and a volume slider. Optional markers shade or label stretches of time on the waveforms. Only one
 * player on the page plays at a time.
 */
class SoundPlayer {
  static current = null;

  /** @param {HTMLElement} box the element the player draws itself in */
  constructor(box) {
    this.box = box;
    this.volume = 1;
    this.loads = 0;
    this.gain = null;
    this.view = null;
    this.clear();
    box.addEventListener("click", (event) => {
      const button = event.target.closest("[data-action]");
      if (button?.dataset.action === "play-sound") this.play(button.dataset.channel);
      else if (button?.dataset.action === "close-player") {
        this.close();
        this.view?.onClose?.();
      }
    });
    box.addEventListener("input", (event) => {
      if (!event.target.matches(".pd-volume input")) return;
      this.volume = Number(event.target.value);
      if (this.gain) this.gain.gain.value = this.volume;
    });
  }

  /** The page's AudioContext, made on first use. */
  static context() {
    audioContext ??= new AudioContext();
    return audioContext;
  }

  /** Forget the loaded sound (without touching the page). */
  clear() {
    this.buffer = null;
    this.mono = [];
    this.sensors = [];
    this.source = null;
    this.playing = null;
    this.frame = 0;
  }

  /**
   * Fetch a WAV and show it. `view` describes it: { titleId, title, intro, actions, closable, markers, axis,
   * rowNote(sensorId, index, louder), loading, errorPrefix, onClose }. False if it failed or a newer load replaced it.
   */
  async load(url, view) {
    const token = ++this.loads;
    this.stop();
    this.view = view;
    this.box.hidden = false;
    if (!this.buffer) this.message(view.loading ?? "Loading the sound…");
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(await errorDetail(response));
      const names = (response.headers.get("X-Channel-Sensors") ?? "").split(",").filter(Boolean);
      const ctx = SoundPlayer.context();
      const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
      if (token !== this.loads) return false;
      this.stop();
      this.buffer = buffer;
      this.sensors = names.length === buffer.numberOfChannels ? names : [...Array(buffer.numberOfChannels).keys()].map((i) => `Channel ${i + 1}`);
      this.mono = this.sensors.map((_, i) => {
        const mono = ctx.createBuffer(1, buffer.length, buffer.sampleRate);
        mono.copyToChannel(buffer.getChannelData(i), 0);
        return mono;
      });
      this.render();
      return true;
    } catch (error) {
      if (token !== this.loads) return false;
      this.clear();
      this.message(`${view.errorPrefix ?? "Could not load the sound"}: ${error.message}`, { error: true });
      return false;
    }
  }

  /** The header (title, actions, close button) above `body`. */
  frameHtml(body) {
    const v = this.view ?? {};
    const close = v.closable
      ? '<button type="button" class="close-button" data-action="close-player" aria-label="Stop and close the player" title="Stop and close">×</button>'
      : "";
    return `<div class="pd-subhead"><h3 class="pd-h"${v.titleId ? ` id="${v.titleId}"` : ""}>${esc(v.title ?? "Sound")}</h3>` +
      `<div class="pd-player-actions">${v.actions ?? ""}${close}</div></div>${body}`;
  }

  /** Show a line of text in place of the waveforms (loading, or an error). */
  message(text, { error = false } = {}) {
    this.box.innerHTML = this.frameHtml(`<p class="${error ? "error" : "muted small"}">${esc(text)}</p>`);
  }

  /** Draw the loaded sound: a row per sensor, any markers and time axis, the stereo button and the volume slider. */
  render() {
    const v = this.view;
    const levels = this.mono.map((b) => rms(b.getChannelData(0)));
    const [low, high] = [Math.min(...levels), Math.max(...levels)];
    const louder = levels.length === 2 && high > 1.2 * low ? levels.indexOf(high) : -1;
    const peak = Math.max(1e-6, ...this.mono.map((b) => peakOf(b.getChannelData(0))));
    const colour = (i) => (louder === -1 ? "#58a6ff" : i === louder ? "#f85149" : "#e3b341");
    const marks = (i) => (v.markers ?? [])
      .filter((m) => m.channel == null || m.channel === i)
      .map((m) => m.kind === "event"
        ? `<span class="pd-mark pd-mark-event" style="left:${(m.from * 100).toFixed(2)}%" title="${esc(m.label)}">${i === 0 ? `<span>${esc(m.label)}</span>` : ""}</span>`
        : `<span class="pd-mark pd-mark-${m.kind}" style="left:${(m.from * 100).toFixed(2)}%;width:${((m.to - m.from) * 100).toFixed(2)}%" title="${esc(m.label)}"></span>`)
      .join("");
    const rows = this.sensors.map((id, i) => {
      const note = v.rowNote?.(id, i, i === louder) ?? "";
      return `<div class="pd-listen-row">
        <button type="button" class="small" data-action="play-sound" data-channel="${i}" aria-pressed="false">▶ Play</button>
        <div class="pd-wave">
          <div class="wave-title"><span class="dot" style="background:${colour(i)}"></span>${esc(sensorName(id))}${note ? ` · ${esc(note)}` : ""}</div>
          <div class="pd-wave-box"><canvas data-channel="${i}"></canvas>${marks(i)}<span class="pd-playhead" data-channel="${i}" hidden></span></div>
        </div>
      </div>`;
    }).join("");
    const axis = v.axis
      ? `<div class="pd-listen-row pd-axis-row" aria-hidden="true"><span class="pd-axis-spacer"></span><div class="pd-wave"><div class="pd-axis">${v.axis
        .map((a) => `<span style="left:${a.at * 100}%;transform:translateX(${a.at === 0 ? 0 : a.at === 1 ? -100 : -50}%)">${esc(a.label)}</span>`)
        .join("")}</div></div></div>`
      : "";
    const stereo = this.sensors.length === 2
      ? `<button type="button" class="small" data-action="play-sound" data-channel="both" aria-pressed="false">${SoundPlayer.BOTH}</button>
         <span class="muted small">Left ear ${esc(this.sensors[0])}, right ear ${esc(this.sensors[1])}: use headphones.</span>`
      : "";
    this.box.innerHTML = this.frameHtml(`
      ${v.intro ? `<p class="muted small">${esc(v.intro)}</p>` : ""}
      ${rows}${axis}
      <div class="row pd-listen-row">${stereo}
        <label class="pd-volume">Volume <input type="range" min="0" max="3" step="0.1" value="${this.volume}"></label>
      </div>`);
    for (const canvas of this.box.querySelectorAll("canvas")) {
      const i = Number(canvas.dataset.channel);
      drawEnvelope(canvas, this.mono[i].getChannelData(0), colour(i), peak);
    }
  }

  /** Play one sensor (in both ears) or both in stereo, looping; the same button again stops it. */
  play(channel) {
    if (!this.buffer) return;
    const again = this.playing === channel;
    SoundPlayer.current?.stop();
    this.stop();
    if (again) return;
    const ctx = SoundPlayer.context();
    if (!this.gain) {
      this.gain = ctx.createGain();
      this.gain.connect(ctx.destination);
    }
    this.gain.gain.value = this.volume;
    const source = ctx.createBufferSource();
    source.buffer = channel === "both" ? this.buffer : this.mono[Number(channel)];
    source.loop = true;
    source.connect(this.gain);
    ctx.resume();
    source.start();
    this.source = source;
    this.playing = channel;
    this.startedAt = ctx.currentTime;
    SoundPlayer.current = this;
    for (const button of this.box.querySelectorAll('[data-action="play-sound"]')) {
      const on = button.dataset.channel === channel;
      button.setAttribute("aria-pressed", String(on));
      button.textContent = on ? "■ Stop" : button.dataset.channel === "both" ? SoundPlayer.BOTH : "▶ Play";
    }
    for (const head of this.box.querySelectorAll(".pd-playhead")) {
      head.hidden = REDUCED_MOTION || !(channel === "both" || head.dataset.channel === channel);
    }
    if (!REDUCED_MOTION) this.frame = requestAnimationFrame(() => this.movePlayheads());
  }

  /** Move the playhead along the waveform as the loop plays. */
  movePlayheads() {
    if (!this.playing) return;
    const duration = this.buffer.duration;
    const fraction = ((SoundPlayer.context().currentTime - this.startedAt) % duration) / duration;
    for (const head of this.box.querySelectorAll(".pd-playhead:not([hidden])")) {
      head.style.transform = `translateX(${fraction * head.parentElement.clientWidth}px)`;
    }
    this.frame = requestAnimationFrame(() => this.movePlayheads());
  }

  /** Stop whatever this player is playing and reset its Play buttons. */
  stop() {
    cancelAnimationFrame(this.frame);
    try {
      this.source?.stop();
    } catch {
      /* never started */
    }
    this.source = null;
    this.playing = null;
    if (SoundPlayer.current === this) SoundPlayer.current = null;
    for (const button of this.box.querySelectorAll('[data-action="play-sound"]')) {
      button.setAttribute("aria-pressed", "false");
      button.textContent = button.dataset.channel === "both" ? SoundPlayer.BOTH : "▶ Play";
    }
    for (const head of this.box.querySelectorAll(".pd-playhead")) head.hidden = true;
  }

  /** Stop, forget the sound and empty the player, optionally leaving a short note in its place. */
  close(note = "") {
    this.loads++; // a load still under way is dropped
    this.stop();
    this.clear();
    this.box.innerHTML = note ? `<p class="muted small">${esc(note)}</p>` : "";
    this.box.hidden = !note;
  }
}
SoundPlayer.BOTH = "▶ Both sensors (stereo)";

/** Root mean square of a block of samples: how loud it is. */
function rms(samples) {
  let sum = 0;
  for (const v of samples) sum += v * v;
  return Math.sqrt(sum / Math.max(1, samples.length));
}

/** The largest absolute sample. */
function peakOf(samples) {
  let peak = 0;
  for (const v of samples) peak = Math.max(peak, Math.abs(v));
  return peak;
}

/** Draw a long sound as its envelope (lowest and highest sample in each pixel column), scaled to `peak`. */
function drawEnvelope(canvas, samples, colour, peak) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 480;
  const height = canvas.clientHeight || 56;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.fillStyle = colour;
  const perColumn = samples.length / width;
  const half = height / 2 - 2;
  for (let x = 0; x < width; x++) {
    let lo = 0, hi = 0;
    const end = Math.min(samples.length, Math.floor((x + 1) * perColumn));
    for (let i = Math.floor(x * perColumn); i < end; i++) {
      if (samples[i] < lo) lo = samples[i];
      if (samples[i] > hi) hi = samples[i];
    }
    const top = height / 2 - (hi / peak) * half;
    ctx.fillRect(x, top, 1, Math.max(1, ((hi - lo) / peak) * half));
  }
}

let leakPlayer = null; // made on first use: the page may open (from the address) before setupPipePage runs
let recordingPlayer = null;
let listeningLeakId = null;

/** Fetch an active leak's sound (what its two sensors hear now) and show it in the leak player. */
async function openListen(leakId) {
  leakPlayer ??= new SoundPlayer($("#pd-listen"));
  listeningLeakId = leakId;
  renderPipeLive(); // mark its Listen button
  const leak = (state.leaks?.active ?? []).find((l) => l.leak_id === leakId);
  const pipe = state.pipes.get(state.pipeDetail);
  const distance = (id) => { // metres from the leak, when the sensor is an end of this pipe
    if (!leak || !pipe) return null;
    if (id === pipe.start_sensor_id) return leak.location.offset_m;
    if (id === pipe.end_sensor_id) return pipe.length_m - leak.location.offset_m;
    return null; // a sensor further along, standing in for an offline one
  };
  await leakPlayer.load(`/api/leaks/${encodeURIComponent(leakId)}/sound`, {
    titleId: "pd-listen-title",
    title: `Listen to the leak${leak ? ` ${leak.location.offset_m.toFixed(1)} m along this pipe` : ""}`,
    intro: "What each sensor's microphone picks up now, played at its true level and looped: a bigger leak is louder, " +
      "and so is the sensor nearer to it. It is simulated sound from the demo's synthesizer, not a recording.",
    closable: true,
    loading: "Synthesising what the sensors hear…",
    errorPrefix: "Could not play this leak",
    rowNote: (id, i, louder) => {
      const metres = distance(id);
      return [metres != null ? `${metres.toFixed(1)} m from the leak` : "", louder ? "hears it louder" : ""].filter(Boolean).join(", ");
    },
    onClose: () => {
      listeningLeakId = null;
      $("#pd-title").focus({ preventScroll: true });
      renderPipeLive();
    },
  });
}

/** Stop the leak's sound and close its player, optionally leaving a short note in its place. */
function closeListen(note = "") {
  if (listeningLeakId === null) return;
  listeningLeakId = null;
  leakPlayer?.close(note);
}

/** Fetch the open pipe's last ten seconds and show them in the recording player. */
async function loadRecording() {
  const pipeId = state.pipeDetail;
  if (!pipeId) return;
  recordingPlayer ??= new SoundPlayer($("#pd-recording"));
  const path = `/api/pipes/${encodeURIComponent(pipeId)}/recording`;
  let recording;
  try {
    recording = await api(path);
  } catch (error) {
    if (state.pipeDetail !== pipeId) return;
    recordingPlayer.view = { titleId: "pd-recording-title", title: "Last 10 seconds", actions: RECORDING_REFRESH };
    recordingPlayer.box.hidden = false;
    recordingPlayer.message(error.message === "Not Found"
      ? "Pipe recordings are not available on this server."
      : `Could not load the recording: ${error.message}`, { error: true });
    return;
  }
  if (state.pipeDetail !== pipeId) return;
  await recordingPlayer.load(`${path}.wav?until_s=${recording.until_s}`, recordingView(recording));
}

const RECORDING_REFRESH = '<button type="button" class="small" data-action="refresh-recording" title="Fetch the newest ten seconds">↻ Latest 10 s</button>';

/** How the recording player shows a pipe's last seconds: what happened when, as text and as marks on the waveforms. */
function recordingView(recording) {
  const seconds = recording.seconds;
  const n = seconds.length;
  const markers = [];
  // Shade each run of seconds for which `test` holds.
  const spans = (test, kind, label, channel = null) => {
    let from = null;
    seconds.forEach((s, i) => {
      if (test(s) && from === null) from = i;
      if ((!test(s) || i === n - 1) && from !== null) {
        const to = test(s) ? i + 1 : i;
        markers.push({ from: from / n, to: to / n, kind, label, channel });
        from = null;
      }
    });
  };
  spans((s) => !s.recorded, "unrecorded", "Not recorded: the server had only just started");
  spans((s) => s.recorded && s.leaks > 0, "leak", "A leak was running");
  spans((s) => s.recorded && !s.start_listening, "silent", "This sensor recorded nothing (offline or a flat battery)", 0);
  spans((s) => s.recorded && !s.end_listening, "silent", "This sensor recorded nothing (offline or a flat battery)", 1);
  seconds.forEach((s, i) => s.events.forEach((e) => markers.push({ from: i / n, kind: "event", label: EVENT_SOUND_NAMES[e] ?? e })));

  // The same story in words, for everyone (and for screen readers, which can't see the marks).
  const story = [];
  const count = (test) => seconds.filter(test).length;
  const unrecorded = count((s) => !s.recorded);
  if (unrecorded) story.push(`the first ${unrecorded} s are from before recording began`);
  const leaking = count((s) => s.leaks > 0);
  if (leaking) story.push(leaking === n ? "a leak was running throughout" : `a leak was running for ${leaking} s`);
  seconds.forEach((s, i) => s.events.forEach((e) => story.push(`${(EVENT_SOUND_NAMES[e] ?? e).toLowerCase()} at −${n - i} s`)));
  recording.sensor_ids.forEach((id, side) => {
    const deaf = count((s) => s.recorded && !(side === 0 ? s.start_listening : s.end_listening));
    if (deaf) story.push(`${id} recorded nothing for ${deaf} s (offline or a flat battery)`);
  });
  const what = story.length ? `${story.join("; ")}.` : "Quiet: only the pipe's background hiss.";
  const clock = (s) => new Date(s * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  return {
    titleId: "pd-recording-title",
    title: `Last ${n} seconds`,
    intro: `Recorded ${clock(seconds[0].start_s)}–${clock(recording.until_s)}: ${what.charAt(0).toUpperCase()}${what.slice(1)} ` +
      "Every pipe keeps its last ten seconds (simulated sound, re-created the same every time it is played).",
    actions: RECORDING_REFRESH,
    markers,
    axis: [{ at: 0, label: `−${n} s` }, { at: 0.5, label: `−${n / 2} s` }, { at: 1, label: "now" }],
    loading: "Loading the last ten seconds…",
    errorPrefix: "Could not load the recording",
    rowNote: (id, i) => (i === 0 ? "left channel" : "right channel"),
  };
}

/** The record part of the page: key dates, asset details (or their edit form) and the maintenance history. */
function renderPipeRecord() {
  const box = $("#pd-record");
  const record = state.pipeRecord;
  if (!record || state.pipeRecordError) {
    box.dataset.pipe = "";
    box.innerHTML = `<p class="muted small">${esc(state.pipeRecordError ?? "Loading the pipe record…")}</p>`;
    return;
  }
  if (box.dataset.pipe !== record.pipe_id) buildPipeRecordSkeleton(box, record.pipe_id); // keeps a half-typed log entry otherwise
  renderPipeWhere(state.pipes.get(record.pipe_id));
  const due = record.next_inspection_due;
  const today = parseIsoDate(todayIso());
  const dueText = !due ? "add an install date" : record.inspection_overdue
    ? `overdue by ${spanText(parseIsoDate(due), today)}`
    : `in ${spanText(today, parseIsoDate(due))}`;
  $("#pd-dates").innerHTML =
    `<div title="The latest repair, replacement, flushing or other hands-on work"><span>Last maintained</span>` +
    `<strong>${record.last_maintained ? formatDate(record.last_maintained) : "Never"}</strong><small>${agoText(record.last_maintained)}</small></div>` +
    `<div><span>Last inspected</span><strong>${record.last_inspected ? formatDate(record.last_inspected) : "Never"}</strong><small>${agoText(record.last_inspected)}</small></div>` +
    `<div class="${record.inspection_overdue ? "overdue" : ""}" title="The last inspection (or the install date) plus the inspection interval">` +
    `<span>Next inspection</span><strong>${formatDate(due)}</strong><small>${dueText}</small></div>`;
  if (!state.pipeEditingDetails) renderPipeAsset(record);
  renderPipeHistory(record.entries);
}

/** Build the parts of the record that stay put while it refreshes, including the form for logging a visit. */
function buildPipeRecordSkeleton(box, pipeId) {
  box.dataset.pipe = pipeId;
  box.innerHTML = `
    <div class="kpis pd-dates" id="pd-dates"></div>
    <div class="pd-grid">
    <section class="pd-col">
      <div id="pd-asset"></div>
      <figure class="pd-where">
        <svg id="pd-where" role="img"></svg>
        <figcaption class="muted small">Where it is in the building</figcaption>
      </figure>
    </section>
    <section class="pd-col">
    <h3 class="pd-h">Maintenance history</h3>
    <ol class="pd-history" id="pd-history"></ol>
    <details class="pd-add" id="pd-add">
      <summary>Log maintenance or an inspection</summary>
      <form id="pd-add-form" class="form">
        <div class="grid2">
          <label>Date<input type="date" name="performed_on" required></label>
          <label>Type<select name="kind">${options(KIND_NAMES, "inspection")}</select></label>
        </div>
        <label>What was done or found<input type="text" name="description" maxlength="1000" required placeholder="e.g. Replaced a weeping joint"></label>
        <div class="grid2">
          <label>Technician<input type="text" name="technician" maxlength="120"></label>
          <label>Cost (S$)<input type="number" name="cost_sgd" min="0" step="0.01"></label>
        </div>
        <label>Condition afterwards<select name="condition_after"><option value="">Unchanged</option>${options(CONDITION_NAMES)}</select></label>
        <button type="submit" class="primary">Add to the history</button>
      </form>
    </details>
    </section>
    </div>`;
  const date = box.querySelector('[name="performed_on"]');
  date.value = date.max = todayIso();
}

/** The asset facts: condition, install date and age, size, rating, inspection interval, notes. */
function renderPipeAsset(record) {
  const d = record.details;
  const unknown = '<span class="muted">Unknown</span>';
  $("#pd-asset").innerHTML = `
    <div class="pd-subhead">
      <h3 class="pd-h">Asset record${record.demo_details ? ' <span class="tag demo" title="Made-up starting values for the demo. Edit them to record the real pipe.">demo data</span>' : ""}</h3>
      <button type="button" class="small" data-action="edit-details">Edit</button>
    </div>
    <dl class="facts">
      <dt>Condition</dt><dd><span class="cond ${esc(d.condition)}">${CONDITION_NAMES[d.condition] ?? esc(d.condition)}</span></dd>
      <dt>Installed</dt><dd>${d.installed_on ? `${formatDate(d.installed_on)} · ${record.age_years} years old` : unknown}</dd>
      <dt>Diameter</dt><dd>${d.diameter_mm ? `${d.diameter_mm} mm` : unknown}</dd>
      <dt>Pressure rating</dt><dd>${d.pressure_rating_bar ? `${d.pressure_rating_bar} bar` : unknown}</dd>
      <dt>Inspection</dt><dd>${monthsText(d.inspection_interval_months)}</dd>
      <dt>Leak repairs</dt><dd>${record.leak_repairs}</dd>
      ${d.notes ? `<dt>Notes</dt><dd class="pd-notes">${esc(d.notes)}</dd>` : ""}
    </dl>`;
}

/** The edit form for the asset facts. */
function renderPipeAssetForm() {
  const d = state.pipeRecord.details;
  $("#pd-asset").innerHTML = `
    <form id="pd-asset-form" class="form">
      <h3 class="pd-h">Edit asset record</h3>
      <div class="grid2">
        <label>Installed on<input type="date" name="installed_on" value="${esc(d.installed_on ?? "")}" max="${todayIso()}"></label>
        <label>Condition<select name="condition">${options(CONDITION_NAMES, d.condition)}</select></label>
        <label>Diameter (mm)<input type="number" name="diameter_mm" min="6" max="1000" step="1" value="${d.diameter_mm ?? ""}"></label>
        <label>Pressure rating (bar)<input type="number" name="pressure_rating_bar" min="0.1" max="100" step="0.1" value="${d.pressure_rating_bar ?? ""}"></label>
        <label>Inspect every (months)<input type="number" name="inspection_interval_months" min="1" max="120" step="1" required value="${d.inspection_interval_months}"></label>
      </div>
      <label>Notes<textarea name="notes" rows="3" maxlength="2000">${esc(d.notes)}</textarea></label>
      <div class="row"><button type="submit" class="small primary">Save</button><button type="button" class="small" data-action="cancel-details">Cancel</button></div>
    </form>`;
  $('#pd-asset-form [name="installed_on"]').focus();
}

/** The maintenance history, newest first, each entry with a delete button. */
function renderPipeHistory(entries) {
  $("#pd-history").innerHTML = entries.length
    ? entries
        .map((e) => {
          const kind = KIND_NAMES[e.kind] ?? e.kind;
          const [sourceTag, sourceTitle] = SOURCE_TAGS[e.source] ?? [];
          const extra = [e.technician && esc(e.technician), e.cost_sgd != null && `S$${e.cost_sgd.toFixed(2)}`].filter(Boolean);
          return `<li class="pd-entry">
            <div class="pd-entry-head">
              <span class="tag kind-${esc(e.kind)}">${esc(kind)}</span>
              <time datetime="${esc(e.performed_on)}">${formatDate(e.performed_on)}</time>
              ${sourceTag ? `<span class="tag source" title="${sourceTitle}">${sourceTag}</span>` : ""}
              <button type="button" class="close-button small-x" data-action="delete-entry" data-entry="${e.entry_id}"
                aria-label="Delete the ${esc(kind.toLowerCase())} of ${formatDate(e.performed_on)}" title="Delete this entry">×</button>
            </div>
            <p>${esc(e.description)}</p>
            ${extra.length ? `<p class="muted small">${extra.join(" · ")}</p>` : ""}
          </li>`;
        })
        .join("")
    : '<li class="muted small">Nothing logged yet.</li>';
}

/** Send a change to the open pipe's record and show the updated record; false if it failed. */
async function changePipeRecord(method, path, body = null) {
  const pipeId = state.pipeDetail;
  setPipeError("");
  try {
    const record = await api(`/api/pipes/${encodeURIComponent(pipeId)}/${path}`, {
      method,
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    if (state.pipeDetail !== pipeId) return false;
    state.pipeRecord = record;
    return true;
  } catch (error) {
    setPipeError(`Could not save: ${error.message}`);
    return false;
  }
}

/** Save the asset form. */
async function savePipeAsset(form) {
  const f = new FormData(form);
  const number = (name) => (f.get(name) === "" ? null : Number(f.get(name)));
  const saved = await changePipeRecord("PUT", "record", {
    installed_on: f.get("installed_on") || null,
    diameter_mm: number("diameter_mm"),
    pressure_rating_bar: number("pressure_rating_bar"),
    condition: f.get("condition"),
    inspection_interval_months: Number(f.get("inspection_interval_months")),
    notes: f.get("notes").trim(),
  });
  if (!saved) return;
  state.pipeEditingDetails = false;
  renderPipeRecord();
  $('#pd-asset [data-action="edit-details"]')?.focus();
}

/** Log a visit from the history form, then clear the form for the next one. */
async function addPipeMaintenance(form) {
  const f = new FormData(form);
  const saved = await changePipeRecord("POST", "maintenance", {
    performed_on: f.get("performed_on"),
    kind: f.get("kind"),
    description: f.get("description").trim(),
    technician: f.get("technician").trim(),
    cost_sgd: f.get("cost_sgd") === "" ? null : Number(f.get("cost_sgd")),
    condition_after: f.get("condition_after") || null,
  });
  if (!saved) return;
  form.reset();
  form.elements.performed_on.value = todayIso();
  renderPipeRecord();
}

/** Delete a history entry after a confirmation. */
async function deletePipeMaintenance(entryId) {
  const entry = state.pipeRecord?.entries.find((e) => e.entry_id === entryId);
  if (!entry) return;
  const kind = (KIND_NAMES[entry.kind] ?? entry.kind).toLowerCase();
  if (!window.confirm(`Delete the ${kind} of ${formatDate(entry.performed_on)} from this pipe's history? This can't be undone.`)) return;
  if (await changePipeRecord("DELETE", `maintenance/${entryId}`)) {
    renderPipeRecord();
    $("#pd-title").focus({ preventScroll: true }); // its button is gone, so keep keyboard focus on the page
  }
}

/** Wire up the pipe page: back to the map, simulate here, repair, edit, log and delete. */
function setupPipePage() {
  const page = $("#pipe-page");
  $("#pd-back").addEventListener("click", backToMap);
  $("#pd-simulate").addEventListener("click", () => {
    const pipe = state.pipes.get(state.pipeDetail);
    if (!pipe) return;
    const a = state.sensors.get(pipe.start_sensor_id), b = state.sensors.get(pipe.end_sensor_id);
    backToMap(); // the alert plays out on the map
    runAtPipe(pipe, { point: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } }); // the middle of the pipe
  });
  page.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    if (button.dataset.action === "repair-leak") {
      button.disabled = true;
      repairLeak(button.dataset.leak);
    } else if (button.dataset.action === "listen-leak") {
      openListen(button.dataset.leak);
    } else if (button.dataset.action === "refresh-recording") {
      loadRecording(); // the players handle their own Play, Stop, close and volume
    } else if (button.dataset.action === "edit-details" && state.pipeRecord) {
      state.pipeEditingDetails = true;
      renderPipeAssetForm();
    } else if (button.dataset.action === "cancel-details") {
      state.pipeEditingDetails = false;
      renderPipeRecord();
      $('#pd-asset [data-action="edit-details"]')?.focus();
    } else if (button.dataset.action === "delete-entry") {
      deletePipeMaintenance(Number(button.dataset.entry));
    }
  });
  page.addEventListener("submit", (event) => {
    event.preventDefault();
    if (event.target.id === "pd-asset-form") savePipeAsset(event.target);
    else if (event.target.id === "pd-add-form") addPipeMaintenance(event.target);
  });
}

/** Start the dashboard: load the network and model, wire up the controls, and start the live feed. */
async function main() {
  setupTabs();
  setNetwork(await api("/api/network"));
  if (viewFromHash().view === "pipe") routeFromHash(); // a reload or link to a pipe's page
  populateForm();
  $("#btn-random").addEventListener("click", () => runEvent({}));
  $("#btn-repair-all").addEventListener("click", async () => {
    state.leaks = await api("/api/leaks", { method: "DELETE" });
    for (const leak of state.leaks.active) state.repairedIds.add(leak.leak_id);
    if (state.markers?.eventId) state.repairedIds.add(state.markers.eventId);
    if (state.markers?.pendingId) state.repairedIds.add(state.markers.pendingId);
    clearEventMarkers();
    loadLeaks();
    loadPipeRecord(); // each repair was logged as maintenance on its pipe
  });
  loadLeaks();
  setInterval(loadLeaks, 1000);
  $("#heatmap-toggle").addEventListener("change", (event) => {
    state.heatmap = event.target.checked;
    draw();
  });
  setupDemand();
  setupHealthEditor();
  setupClockAndResets();
  loadTelemetry();
  setInterval(loadTelemetry, 1000);
  if (!REDUCED_MOTION) requestAnimationFrame(animateWater);
  $("#config-form").addEventListener("submit", (event) => {
    event.preventDefault();
    runEvent(readConfiguredRequest());
  });
  $("#auto-toggle").addEventListener("change", (event) => setAuto(event.target.checked));
  $("#auto-interval").addEventListener("change", () => setAuto($("#auto-toggle").checked));
  setupEditor();
  setupPipePage();
  loadModelInfo();
  // The Recordings panel announces a retrained model, so the line above stays current.
  document.addEventListener("model-retrained", loadModelInfo);
}

main().catch((error) => alertInPanel(`Dashboard failed to load: ${error.message}`));

// ---- Live feed: supply vs metered flow chart, sensor readings, sensor health ----

/** Fetch the live feed and update the charts, tables, taps and alerts. */
async function loadTelemetry() {
  try {
    state.telemetry = await api("/api/telemetry");
  } catch {
    return;
  }
  renderFlowChart(state.telemetry);
  const latest = state.telemetry.flow[state.telemetry.flow.length - 1];
  if (latest) {
    updateTaps(state.telemetry.taps);
    refreshFlows();
  }
  renderDemand(state.telemetry);
  renderFeed(state.telemetry.readings);
  renderHealth(state.telemetry.readings);
  if (state.network) fillHealthSensors();
  renderAlertStrip();
}

/** Draw supply vs metered flow over the last three building hours. */
function renderFlowChart(telemetry) {
  const root = $("#flow-chart");
  const samples = telemetry.flow;
  if (!samples.length) return;
  root.replaceChildren();
  const W = 560, H = 220, left = 34, right = 8, top = 10, bottom = 26;
  const top_ = Math.max(40, Math.ceil(Math.max(...samples.map((s) => s.supply_lpm)) / 10) * 10);
  const x = (i) => left + (i / Math.max(samples.length - 1, 1)) * (W - left - right);
  const y = (v) => top + (1 - v / top_) * (H - top - bottom);
  for (let v = 0; v <= top_; v += top_ > 60 ? 20 : 10) {
    svg("line", { x1: left, x2: W - right, y1: y(v), y2: y(v), class: "chart-grid" }, root);
    svg("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end", class: "chart-axis" }, root).textContent = v;
  }
  svg("text", { x: left + 4, y: top + 10, class: "chart-axis" }, root).textContent = "L/min";
  const nightStart = 120, nightEnd = 240;
  for (let i = 0; i < samples.length; i++) {
    const m = samples[i].minute_of_day;
    if (m === nightStart || (i === 0 && m > nightStart && m < nightEnd)) {
      let j = i;
      while (j < samples.length - 1 && samples[j + 1].minute_of_day < nightEnd && samples[j + 1].minute_of_day >= nightStart) j++;
      const band = svg("rect", { x: x(i), y: top, width: Math.max(x(j) - x(i), 1), height: H - top - bottom, class: "chart-night" }, root);
      svg("title", {}, band).textContent = "Night-flow check window, 2 to 4 AM";
      svg("text", { x: x(i) + 4, y: top + 22, class: "chart-axis night-label" }, root).textContent = "2–4 AM check";
    }
    if (m % 60 === 0) {
      svg("text", { x: x(i), y: H - 8, "text-anchor": "middle", class: "chart-axis" }, root).textContent = clockText(m);
    }
  }
  const upper = samples.map((s, i) => `${x(i).toFixed(1)},${y(s.supply_lpm).toFixed(1)}`);
  const lower = samples.map((s, i) => `${x(i).toFixed(1)},${y(s.metered_lpm).toFixed(1)}`).reverse();
  svg("polygon", { points: [...upper, ...lower].join(" "), class: "chart-gap" }, root);
  svg("polyline", { points: lower.slice().reverse().join(" "), class: "chart-metered" }, root);
  svg("polyline", { points: upper.join(" "), class: "chart-supply" }, root);
  const now = samples[samples.length - 1];
  const gap = now.supply_lpm - now.metered_lpm;
  $("#building-clock").textContent = clockText(telemetry.clock_minute_of_day);
  renderNightFlow(telemetry.night_flow);
  $("#flow-note").textContent =
    `Last three building hours (1 s = ${telemetry.demo_minutes_per_second} building minute). Now: ${now.supply_lpm.toFixed(1)} L/min in, ` +
    `${now.metered_lpm.toFixed(1)} L/min metered` +
    (gap > 0.05 ? `, ${gap.toFixed(1)} L/min unaccounted for.` : ", balanced.");
}

/** Minutes after midnight as HH:MM. */
function clockText(minuteOfDay) {
  const h = Math.floor(minuteOfDay / 60), m = minuteOfDay % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

const NIGHT_FLOW_TITLES = {
  waiting: "Night-flow check: waiting",
  in_progress: "Night-flow check: running",
  clear: "Night-flow check: clear",
  leak_suspected: "Night-flow check: probable leak",
};

/** Show the night-flow check's state and message. */
function renderNightFlow(report) {
  const box = $("#night-flow");
  box.className = `night-flow ${report.state}`;
  box.innerHTML = `<strong>${NIGHT_FLOW_TITLES[report.state]}</strong> <span class="muted small">(${esc(report.window)}, flags flow that never drops below ${report.threshold_lpm} L/min)</span><br>${esc(report.message)}`;
}

/** Label and CSS class for a sensor's state in the live feed table. */
function feedState(r) {
  if (r.health === "flat battery") return ["Flat battery", "state-offline"];
  if (r.status === "offline") return ["Offline", "state-offline"];
  if (r.status === "fault") return ["Fault", "state-fault"];
  if (r.leak_probability >= 0.5) return ["Leak suspected", "state-leak"];
  return ["Listening", "state-listening"];
}

/** A small horizontal bar for a 0..1 value, coloured warn/bad past thresholds. */
function bar(value, warnAt, badAt, invert = false) {
  const pct = Math.round(Math.min(Math.max(value, 0), 1) * 100);
  const level = invert ? (value <= badAt ? "bad" : value <= warnAt ? "warn" : "") : value >= badAt ? "bad" : value >= warnAt ? "warn" : "";
  return `<div class="bar ${level}" title="${pct}%"><span style="width:${Math.max(pct, 2)}%"></span></div>`;
}

/** Render the live feed table (leak-band level and probability per sensor). */
function renderFeed(readings) {
  $("#feed-body").innerHTML = readings
    .map((r) => {
      const [text, cls] = feedState(r);
      const level = r.leak_band_db === null ? "—" : `${r.leak_band_db.toFixed(0)} dB`;
      const prob = r.leak_probability === null ? '<span class="muted">—</span>' : bar(r.leak_probability, 0.3, 0.5);
      return `<tr><td><strong>${esc(r.sensor_id)}</strong></td><td>${esc(r.label)}</td><td class="num">${level}</td>` +
        `<td class="num muted">${r.baseline_db.toFixed(0)} dB</td><td>${prob}</td><td class="${cls}">${text}</td></tr>`;
    })
    .join("");
}

/** Signal strength as 0-4 bars. */
function signalBars(dbm) {
  const bars = dbm > -60 ? 4 : dbm > -70 ? 3 : dbm > -80 ? 2 : dbm > -90 ? 1 : 0;
  return `<span class="signal">${[4, 7, 10, 12].map((h, i) => `<i class="${i < bars ? "on" : ""}" style="height:${h}px"></i>`).join("")}</span>`;
}

/** "Last heard" time in words. */
function heardText(seconds) {
  if (seconds < 2) return "just now";
  if (seconds < 60) return `${Math.round(seconds)} s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.round(seconds / 3600)} h ago`;
}

const HEALTH_CLASS = {
  good: "state-listening",
  "low battery": "state-warn",
  "weak signal": "state-warn",
  offline: "state-offline",
  fault: "state-fault",
  "flat battery": "state-offline",
};

const LOW_BATTERY_PCT = 20; // matches the simulator's low-battery threshold
const WEAK_SIGNAL_DBM = -85; // and its weak-signal threshold

/** Render the sensor health table (battery, signal, last heard, fix buttons). */
function renderHealth(readings) {
  $("#health-body").innerHTML = readings
    .map(
      (r) =>
        `<tr data-sensor="${esc(r.sensor_id)}"${r.sensor_id === state.healthPick ? ' class="picked"' : ""}>` +
        `<td><strong>${esc(r.sensor_id)}</strong>${r.health_manual ? '<span class="manual-mark" title="Battery or signal set by hand">✎ set</span>' : ""}</td>` +
        `<td>${bar(r.battery_pct / 100, 0.4, 0.2, true)}<span class="muted small">${Math.round(r.battery_pct)}%</span>` +
        `${r.battery_pct < LOW_BATTERY_PCT ? `<button type="button" class="small battery-swap" data-battery="${esc(r.sensor_id)}" title="Put in a fresh battery (100%)">Replace</button>` : ""}</td>` +
        `<td title="${Math.round(r.signal_dbm)} dBm">${signalBars(r.signal_dbm)}` +
        `${r.signal_dbm < WEAK_SIGNAL_DBM && r.health !== "flat battery" ? `<button type="button" class="small battery-swap" data-signal="${esc(r.sensor_id)}" title="Send a technician to re-seat the antenna (strong signal again)">Fix</button>` : ""}</td>` +
        `<td>${heardText(r.last_heard_s)}</td>` +
        `<td class="${HEALTH_CLASS[r.health] ?? ""}">${esc(r.health[0].toUpperCase() + r.health.slice(1))}</td></tr>`,
    )
    .join("");
}

// ---- Sensor health editor ----

/** Wire up the sensor health editor and its fix buttons. */
function setupHealthEditor() {
  const form = $("#health-form");
  $("#health-body").addEventListener("click", (event) => {
    const swap = event.target.closest("button[data-battery]");
    if (swap) {
      replaceBatteries([swap.dataset.battery]);
      return;
    }
    const signal = event.target.closest("button[data-signal]");
    if (signal) {
      fixSignals([signal.dataset.signal]);
      return;
    }
    const row = event.target.closest("tr[data-sensor]");
    if (row) pickHealthSensor(row.dataset.sensor);
  });
  form.elements.sensor_id.addEventListener("change", (e) => pickHealthSensor(e.target.value));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = form.elements.sensor_id.value;
    const number = (name) => (form.elements[name].value === "" ? null : Number(form.elements[name].value));
    await healthCall(async () => {
      await api(`/api/sensors/${encodeURIComponent(id)}/health`, {
        method: "PUT",
        body: JSON.stringify({ battery_pct: number("battery_pct"), signal_dbm: number("signal_dbm") }),
      });
      setNetwork(
        await api(`/api/sensors/${encodeURIComponent(id)}/status`, {
          method: "PUT",
          body: JSON.stringify({ status: form.elements.status.value }),
        }),
      );
    });
  });
  $("#health-auto").addEventListener("click", () => resetHealth(form.elements.sensor_id.value));
  $("#health-battery").addEventListener("click", () => replaceBatteries([form.elements.sensor_id.value]));
  $("#health-signal").addEventListener("click", () => fixSignals([form.elements.sensor_id.value]));
  $("#health-all-auto").addEventListener("click", () => resetHealth(null));
}

/** A fresh battery: back to 100% and drains on its own again (a hand-set battery level is dropped, the signal setting stays). */
async function replaceBatteries(sensorIds) {
  await healthCall(async () => {
    for (const id of sensorIds) await api(`/api/sensors/${encodeURIComponent(id)}/battery`, { method: "POST" });
  });
  if (sensorIds.includes(state.healthPick)) $("#health-form").elements.battery_pct.value = "";
}

/** A technician re-seats the antenna: a strong signal that drifts on its own again (a hand-set signal goes, the battery setting stays). */
async function fixSignals(sensorIds) {
  await healthCall(async () => {
    for (const id of sensorIds) await api(`/api/sensors/${encodeURIComponent(id)}/signal`, { method: "POST" });
  });
  if (sensorIds.includes(state.healthPick)) $("#health-form").elements.signal_dbm.value = "";
}

/** Put one sensor's (or every sensor's) battery and signal back to automatic. */
async function resetHealth(sensorId) {
  const ids = sensorId ? [sensorId] : state.network.sensors.map((s) => s.sensor_id);
  await healthCall(async () => {
    if (sensorId) {
      await api(`/api/sensors/${encodeURIComponent(sensorId)}/health`, { method: "PUT", body: "{}" });
    } else {
      await api("/api/sensors/health", { method: "DELETE" });
    }
    let network = null;
    for (const id of ids) {
      if (state.sensors.get(id)?.status === "ok") continue;
      network = await api(`/api/sensors/${encodeURIComponent(id)}/status`, { method: "PUT", body: JSON.stringify({ status: "ok" }) });
    }
    if (network) setNetwork(network);
    const form = $("#health-form");
    form.elements.battery_pct.value = "";
    form.elements.signal_dbm.value = "";
    form.elements.status.value = "ok";
  });
}

/** Run a health API call, showing any error under the form. */
async function healthCall(work) {
  const error = $("#health-error");
  error.hidden = true;
  try {
    await work();
    await loadTelemetry();
  } catch (e) {
    error.textContent = e.message;
    error.hidden = false;
  }
}

/** Keep the health editor's sensor list in step with the building. */
function fillHealthSensors() {
  const select = $("#health-form").elements.sensor_id;
  const ids = state.network.sensors.map((s) => s.sensor_id);
  if ([...select.options].map((o) => o.value).join() === ids.join()) return;
  select.replaceChildren(...state.network.sensors.map((s) => new Option(`${s.sensor_id} · ${s.label}`, s.sensor_id)));
  pickHealthSensor(ids.includes(state.healthPick) ? state.healthPick : ids[0]);
}

/** Load a sensor's current battery and signal into the health editor. */
function pickHealthSensor(id) {
  const form = $("#health-form");
  state.healthPick = id;
  form.elements.sensor_id.value = id;
  const sensor = state.sensors.get(id);
  form.elements.status.value = sensor && ["ok", "offline", "fault"].includes(sensor.status) ? sensor.status : "ok";
  const reading = state.telemetry?.readings.find((r) => r.sensor_id === id);
  form.elements.battery_pct.value = reading?.health_manual ? Math.round(reading.battery_pct) : "";
  form.elements.signal_dbm.value = reading?.health_manual ? Math.round(reading.signal_dbm) : "";
  for (const row of document.querySelectorAll("#health-body tr")) row.classList.toggle("picked", row.dataset.sensor === id);
}

// ---- Building clock and resets ----

/** Wire up the building clock, Reset totals and Clear log. */
function setupClockAndResets() {
  const form = $("#clock-form");
  $("#clock-button").addEventListener("click", () => {
    form.hidden = !form.hidden;
    if (!form.hidden) {
      form.elements.time.value = clockText(state.telemetry?.clock_minute_of_day ?? 0);
      form.elements.time.focus();
    }
  });
  $("#clock-cancel").addEventListener("click", () => (form.hidden = true));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const [h, m] = form.elements.time.value.split(":").map(Number);
    try {
      await api("/api/clock", { method: "PUT", body: JSON.stringify({ minute_of_day: h * 60 + m }) });
      form.hidden = true;
      await loadTelemetry();
    } catch (error) {
      alertInPanel(`Could not set the clock: ${error.message}`);
    }
  });
  $("#btn-reset-totals").addEventListener("click", async () => {
    state.leaks = await api("/api/leaks/reset", { method: "POST" });
    state.leakCount = -1;
    loadLeaks();
  });
  $("#btn-clear-log").addEventListener("click", () => {
    state.log = [];
    $("#log-body").innerHTML = '<tr><td colspan="7" class="muted">Nothing yet.</td></tr>';
  });
}

// ---- Water use: daily profile and controls ----

const DEMAND_FIELDS = ["usage_percent", "morning_peak_hour", "evening_peak_hour", "peak_height"];

/** Wire up the Water use form (presets and custom values). */
function setupDemand() {
  const morning = $("#demand-form [name=morning_peak_hour]");
  const evening = $("#demand-form [name=evening_peak_hour]");
  for (let h = 4; h <= 12; h += 0.5) morning.add(new Option(clockText(h * 60), h));
  for (let h = 15; h <= 23.5; h += 0.5) evening.add(new Option(clockText(h * 60), h));
  $("#demand-form [name=preset]").addEventListener("change", (e) => saveDemand({ preset: e.target.value }));
  for (const name of DEMAND_FIELDS) {
    const field = $(`#demand-form [name=${name}]`);
    field.addEventListener("input", () => showDemandValues());
    field.addEventListener("pointerdown", () => (state.demandDragging = field));
    field.addEventListener("pointerup", () => (state.demandDragging = null));
    field.addEventListener("change", () => {
      const body = { preset: "custom" };
      for (const n of DEMAND_FIELDS) body[n] = Number($(`#demand-form [name=${n}]`).value);
      saveDemand(body);
    });
  }
}

/** Save new water-use settings through the API. */
async function saveDemand(body) {
  try {
    const settings = await api("/api/demand", { method: "PUT", body: JSON.stringify(body) });
    state.demandShown = null;
    fillDemand(settings);
  } catch (error) {
    alertInPanel(`Could not change water use: ${error.message}`);
  }
}

/** Show water-use settings in the form. */
function fillDemand(settings) {
  const form = $("#demand-form");
  form.preset.value = settings.preset;
  for (const n of DEMAND_FIELDS) {
    if (form[n] !== state.demandDragging) form[n].value = settings[n]; // don't fight a slider being dragged
  }
  showDemandValues();
}

/** Show the usage and peak-height slider values beside them. */
function showDemandValues() {
  const form = $("#demand-form");
  $("#usage-out").textContent = `${Math.round(form.usage_percent.value)}%`;
  $("#peak-out").textContent = `${Number(form.peak_height.value).toFixed(1)}×`;
}

/** Render the expected use per hour, refilling the form only when the settings changed. */
function renderDemand(telemetry) {
  const key = JSON.stringify(telemetry.demand);
  if (state.demandShown !== key) {
    state.demandShown = key;
    fillDemand(telemetry.demand);
  }
  const hourly = telemetry.demand_by_hour ?? [];
  const root = $("#demand-chart");
  if (!hourly.length || !root) return;
  root.replaceChildren();
  const W = 360, H = 90, bottom = 16, top = 6;
  const most = Math.max(...hourly, 1);
  const now = Math.floor(telemetry.clock_minute_of_day / 60);
  const bw = W / 24;
  hourly.forEach((v, h) => {
    const height = (v / most) * (H - top - bottom);
    const bar = svg("rect", { x: h * bw + 1, y: H - bottom - height, width: bw - 2, height: Math.max(height, 1), class: `demand-bar${h === now ? " now" : ""}${h >= 2 && h < 4 ? " night" : ""}` }, root);
    svg("title", {}, bar).textContent = `${clockText(h * 60)}: about ${v.toFixed(0)} L/min`;
    if (h % 6 === 0) svg("text", { x: h * bw + 1, y: H - 3, class: "chart-axis" }, root).textContent = clockText(h * 60);
  });
  const peakHour = hourly.indexOf(Math.max(...hourly));
  const openTaps = (telemetry.taps ?? []).filter((t) => t.open).length;
  $("#demand-note").textContent =
    `Expected now: about ${hourly[now].toFixed(0)} L/min. Busiest hour ${clockText(peakHour * 60)} (about ${hourly[peakHour].toFixed(0)} L/min). ` +
    (telemetry.taps?.length ? `${openTaps} of ${telemetry.taps.length} taps running.` : "");
}
