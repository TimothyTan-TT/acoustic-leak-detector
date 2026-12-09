// Quick start guide and remembered layout preferences for first-time visitors.
// Self-contained (no imports) so the browser demo can inline it next to app.js.

/** Quick start guide and the Map key's open/closed state, remembered in localStorage. */
class QuickStartGuide {
  static GUIDE_KEY = "leak-detector.guide-dismissed";
  static LEGEND_KEY = "leak-detector.legend-open";

  /** @param {Document} doc the page holding the guide, help button and map key. */
  constructor(doc) {
    this.guide = doc.getElementById("guide");
    this.helpButton = doc.getElementById("btn-help");
    this.closeButton = doc.getElementById("btn-guide-close");
    this.legend = doc.getElementById("map-legend");
  }

  /** Show the guide on a first visit and wire up the help, close and map-key toggles. */
  start() {
    if (!this.guide) return;
    this.setOpen(this.read(QuickStartGuide.GUIDE_KEY) !== "1");
    this.closeButton?.addEventListener("click", () => {
      this.setOpen(false);
      this.write(QuickStartGuide.GUIDE_KEY, "1");
      this.helpButton?.focus();
    });
    this.helpButton?.addEventListener("click", () => {
      const open = this.guide.hidden;
      this.setOpen(open);
      this.write(QuickStartGuide.GUIDE_KEY, open ? "0" : "1");
      if (open) this.guide.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
    if (this.legend) {
      const saved = this.read(QuickStartGuide.LEGEND_KEY);
      if (saved !== null) this.legend.open = saved === "1";
      this.legend.addEventListener("toggle", () => this.write(QuickStartGuide.LEGEND_KEY, this.legend.open ? "1" : "0"));
    }
  }

  /** Show or hide the guide. */
  setOpen(open) {
    this.guide.hidden = !open;
    this.helpButton?.setAttribute("aria-expanded", String(open));
  }

  /** Storage can be blocked (private mode, sandboxed demo page): the guide then simply shows each visit. */
  read(key) {
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  }

  /** Remember a value; ignored where storage is blocked. */
  write(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch {
      /* not remembered, which is fine */
    }
  }
}

new QuickStartGuide(document).start();
