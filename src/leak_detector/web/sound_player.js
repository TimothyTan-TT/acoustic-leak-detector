// Sound player for a pipe's page: a leak's sound, or a pipe's last ten seconds, one sensor per WAV channel.

/**
 * Plays a sound from a pipe's two sensors (one per WAV channel): a row per sensor with its waveform and a Play button,
 * a stereo button and a volume slider. Optional markers shade or label stretches of time on the waveforms. Only one
 * player on the page plays at a time.
 */
export class SoundPlayer {
  static current = null;
  static audio = null;

  /**
   * @param {HTMLElement} box the element the player draws itself in
   * @param {{loadSound: function(string): Promise<{data: ArrayBuffer, sensors: string[]}>, esc: function(string): string,
   *   sensorName: function(string): string, reducedMotion: boolean}} helpers how to fetch a sound and name its sensors
   */
  constructor(box, { loadSound, esc, sensorName, reducedMotion }) {
    this.box = box;
    this.loadSound = loadSound;
    this.esc = esc;
    this.sensorName = sensorName;
    this.reducedMotion = reducedMotion;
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
    SoundPlayer.audio ??= new AudioContext(); // one for the page, made on the first click (browsers only allow sound after one)
    return SoundPlayer.audio;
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
      const { data, sensors: names } = await this.loadSound(url);
      const ctx = SoundPlayer.context();
      const buffer = await ctx.decodeAudioData(data);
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
    return `<div class="pd-subhead"><h3 class="pd-h"${v.titleId ? ` id="${v.titleId}"` : ""}>${this.esc(v.title ?? "Sound")}</h3>` +
      `<div class="pd-player-actions">${v.actions ?? ""}${close}</div></div>${body}`;
  }

  /** Show a line of text in place of the waveforms (loading, or an error). */
  message(text, { error = false } = {}) {
    this.box.innerHTML = this.frameHtml(`<p class="${error ? "error" : "muted small"}">${this.esc(text)}</p>`);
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
        ? `<span class="pd-mark pd-mark-event" style="left:${(m.from * 100).toFixed(2)}%" title="${this.esc(m.label)}">${i === 0 ? `<span>${this.esc(m.label)}</span>` : ""}</span>`
        : `<span class="pd-mark pd-mark-${m.kind}" style="left:${(m.from * 100).toFixed(2)}%;width:${((m.to - m.from) * 100).toFixed(2)}%" title="${this.esc(m.label)}"></span>`)
      .join("");
    const rows = this.sensors.map((id, i) => {
      const note = v.rowNote?.(id, i, i === louder) ?? "";
      return `<div class="pd-listen-row">
        <button type="button" class="small" data-action="play-sound" data-channel="${i}" aria-pressed="false">▶ Play</button>
        <div class="pd-wave">
          <div class="wave-title"><span class="dot" style="background:${colour(i)}"></span>${this.esc(this.sensorName(id))}${note ? ` · ${this.esc(note)}` : ""}</div>
          <div class="pd-wave-box"><canvas data-channel="${i}"></canvas>${marks(i)}<span class="pd-playhead" data-channel="${i}" hidden></span></div>
        </div>
      </div>`;
    }).join("");
    const axis = v.axis
      ? `<div class="pd-listen-row pd-axis-row" aria-hidden="true"><span class="pd-axis-spacer"></span><div class="pd-wave"><div class="pd-axis">${v.axis
        .map((a) => `<span style="left:${a.at * 100}%;transform:translateX(${a.at === 0 ? 0 : a.at === 1 ? -100 : -50}%)">${this.esc(a.label)}</span>`)
        .join("")}</div></div></div>`
      : "";
    const stereo = this.sensors.length === 2
      ? `<button type="button" class="small" data-action="play-sound" data-channel="both" aria-pressed="false">${SoundPlayer.BOTH}</button>
         <span class="muted small">Left ear ${this.esc(this.sensors[0])}, right ear ${this.esc(this.sensors[1])}: use headphones.</span>`
      : "";
    this.box.innerHTML = this.frameHtml(`
      ${v.intro ? `<p class="muted small">${this.esc(v.intro)}</p>` : ""}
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
      head.hidden = this.reducedMotion || !(channel === "both" || head.dataset.channel === channel);
    }
    if (!this.reducedMotion) this.frame = requestAnimationFrame(() => this.movePlayheads());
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
    this.box.innerHTML = note ? `<p class="muted small">${this.esc(note)}</p>` : "";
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
