/* Regression tests for wall colour selection using a minimal DOM.
 * Run with: node scripts/test_wall_preview.cjs
 * Or set PADIKI_WALL_PREVIEW_JS to test a GitHub-sourced candidate on a VPS.
 * No npm install, browser automation, artwork image or payment access needed.
 */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor(id, options = {}) {
    this.id = id;
    this.dataset = options.dataset || {};
    this.value = options.value || "";
    this.hidden = options.hidden || false;
    this.textContent = options.textContent || "";
    this.attrs = new Map(Object.entries(options.attrs || {}));
    this.listeners = new Map();
    this.style = {};
    let classes = new Set((options.className || "").split(" ").filter(Boolean));
    this.classList = {
      contains: name => classes.has(name),
      add: (...names) => names.forEach(name => classes.add(name)),
      remove: (...names) => names.forEach(name => classes.delete(name)),
    };
    Object.defineProperty(this, "className", {
      get: () => [...classes].join(" "),
      set: value => { classes = new Set(value.split(" ").filter(Boolean)); },
    });
  }
  addEventListener(name, callback) {
    const handlers = this.listeners.get(name) || [];
    handlers.push(callback);
    this.listeners.set(name, handlers);
  }
  dispatch(name, details = {}) {
    const event = { preventDefault() {}, ...details };
    for (const fn of this.listeners.get(name) || []) fn(event);
  }
  setAttribute(key, value) { this.attrs.set(key, String(value)); }
  getAttribute(key) { return this.attrs.get(key) ?? null; }
  removeAttribute(key) { this.attrs.delete(key); if (key === "src") this.src = ""; }
  getBoundingClientRect() { return { width: 800, height: 600 }; }
  setPointerCapture() {}
}

function buildPage() {
  const elements = {
    "wall-stage": new Element("wall-stage", { className: "wall-stage theme-cream" }),
    "wall-art": new Element("wall-art", { className: "wall-art wall-frame-natural" }),
    "room-upload": new Element("room-upload"),
    "room-photo": new Element("room-photo", { hidden: true }),
    "room-status": new Element("room-status", { textContent: "Example gallery wall" }),
    "wall-size": new Element("wall-size", { value: "35" }),
    "wall-size-output": new Element("wall-size-output"),
    "wall-tilt": new Element("wall-tilt", { value: "0" }),
    "wall-tilt-output": new Element("wall-tilt-output"),
    "wall-reset": new Element("wall-reset"),
  };
  const themes = [
    ["cream", "Warm cream wall"], ["sand", "Sandstone wall"],
    ["grey", "Slate grey wall"], ["dark", "Dark green wall"],
  ];
  const swatches = themes.map(([theme, label]) =>
    new Element("swatch-" + theme, {
      dataset: { wallTheme: theme },
      attrs: { "aria-label": label, "aria-pressed": String(theme === "cream") },
    }));
  const frames = ["natural", "black", "none"].map(frame =>
    new Element("frame-" + frame, {
      dataset: { frame },
      attrs: { "aria-pressed": String(frame === "natural") },
    }));
  // Critical reproduction: the colour buttons are in the sidebar,
  // which is a SIBLING of the stage, not nested within it.
  elements["wall-stage"].querySelectorAll = () => [];
  const document = {
    getElementById(id) { return elements[id] || null; },
    querySelectorAll(selector) {
      if (selector === "[data-wall-theme]") return swatches;
      if (selector === "[data-frame]") return frames;
      return [];
    },
  };
  const window = new Element("window");
  const revoked = [];
  const URL = {
    createObjectURL() { return "blob:local-room-photo"; },
    revokeObjectURL(value) { revoked.push(value); },
  };
  return { elements, swatches, frames, document, window, URL, revoked };
}

function run() {
  const app = buildPage();
  const sourcePath = process.env.PADIKI_WALL_PREVIEW_JS ||
    path.join(__dirname, "..", "padiki", "static", "js", "wall-preview.js");
  vm.runInNewContext(fs.readFileSync(sourcePath, "utf8"), app, {
    filename: "wall-preview.js", timeout: 2000,
  });
  const stage = app.elements["wall-stage"];
  const photo = app.elements["room-photo"];
  const roomInput = app.elements["room-upload"];
  const status = app.elements["room-status"];
  const wallThemes = ["cream", "sand", "grey", "dark"];

  assert.equal(app.swatches.every(s => (s.listeners.get("click") || []).length === 1),
    true, "Each sidebar colour control must get a click handler");
  for (const theme of ["sand", "grey", "dark", "cream"]) {
    const selected = app.swatches.find(s => s.dataset.wallTheme === theme);
    selected.dispatch("click");
    assert(stage.classList.contains("theme-" + theme),
      "Wall must adopt " + theme);
    assert.equal(
      wallThemes.filter(t => stage.classList.contains("theme-" + t)).length,
      1, "Only one wall theme should be active");
    assert(app.swatches.every(s =>
      s.getAttribute("aria-pressed") === String(s === selected)),
      "aria-pressed must identify the selected swatch");
    assert.equal(status.textContent, selected.getAttribute("aria-label"),
      "Selected wall colour should be announced to assistive technologies");
  }

  // Critical race: selecting a colour before a large local photo finishes
  // decoding must cancel its pending onload/error and revoke its blob URL.
  roomInput.files = [{ size: 12345, type: "image/jpeg" }];
  roomInput.dispatch("change");
  const staleLoad = photo.onload;
  const staleError = photo.onerror;
  assert.equal(photo.hidden, true, "Photo must stay hidden while loading");
  app.swatches[2].dispatch("click");
  staleLoad();
  staleError();
  assert.equal(photo.hidden, true, "Old photo load must not cover new wall");
  assert(!stage.classList.contains("has-photo"), "No old photo overlay");
  assert.equal(status.textContent, "Slate grey wall", "Stale upload must not overwrite wall label");
  assert.equal(roomInput.value, "", "File input must be cleared");
  assert.equal(photo.onload, null, "Pending event handlers must be removed");

  // Reset must also invalidate a photo still decoding.
  roomInput.files = [{ size: 12345, type: "image/jpeg" }];
  roomInput.dispatch("change");
  const staleResetLoad = photo.onload;
  app.elements["wall-reset"].dispatch("click");
  staleResetLoad();
  assert.equal(photo.hidden, true, "Reset must prevent late photo reappearance");
  assert(stage.classList.contains("theme-cream"));

  // A fully displayed private uploaded photograph must be removed when
  // a preset colour is chosen, without transmitting the photo anywhere.
  roomInput.files = [{ size: 12345, type: "image/jpeg" }];
  roomInput.dispatch("change");
  photo.onload();
  assert(stage.classList.contains("has-photo"), "Upload should show room photo");
  assert.equal(photo.hidden, false);
  app.swatches[1].dispatch("click");
  assert.equal(photo.hidden, true, "Preset colour should hide room photo");
  assert(!stage.classList.contains("has-photo"));
  assert.equal(roomInput.value, "");
  assert(app.revoked.includes("blob:local-room-photo"), "Revoke local photo URL");

  // Existing sliders, frames and reset should still work.
  app.elements["wall-size"].value = "53";
  app.elements["wall-size"].dispatch("input");
  assert.equal(app.elements["wall-art"].style.width, "53%");
  app.frames[1].dispatch("click");
  assert(app.elements["wall-art"].classList.contains("wall-frame-black"));
  app.elements["wall-reset"].dispatch("click");
  assert(stage.classList.contains("theme-cream"));
  assert.equal(app.elements["wall-size"].value, 35);
  assert.equal(photo.hidden, true);
  assert(app.swatches.every(s =>
    s.getAttribute("aria-pressed") === String(s.dataset.wallTheme === "cream")));

  console.log("PASS: sidebar colours, room-photo loading cancellation, upload and reset");
}
run();
