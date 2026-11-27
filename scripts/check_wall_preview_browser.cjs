#!/usr/bin/env node
/**
 * Real-browser smoke check of the public Padiki virtual wall.
 * No npm dependencies. Requires Chromium and Node.js >= 22.
 * No uploads leave the visitor's browser; the optional test image is generated
 * in-memory and used exclusively on the public wall-preview page.
 *
 * Usage: node scripts/check_wall_preview_browser.cjs
 * Options: PADIKI_CHROMIUM_BIN=/usr/bin/chromium-browser
 *          PADIKI_WALL_PREVIEW_URL=https://padikiartgallery.com/preview-on-wall/sweet-mother/
 */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");

const PAGE_URL = process.env.PADIKI_WALL_PREVIEW_URL ||
  "https://padikiartgallery.com/preview-on-wall/sweet-mother/";
const CHROMIUM = process.env.PADIKI_CHROMIUM_BIN || "chromium-browser";
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function launchChrome() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "padiki-wall-browser-"));
  const child = spawn(CHROMIUM, [
    "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
    "--disable-extensions", "--no-first-run", "--no-default-browser-check",
    "--disable-background-networking", "--disable-sync",
    "--remote-allow-origins=*",
    "--remote-debugging-port=0",
    "--user-data-dir=" + dir,
    "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });
  let error = "";
  child.stderr.on("data", chunk => { error = (error + chunk.toString()).slice(-5000); });
  let port = 0;
  for (let attempt = 0; attempt < 150; attempt++) {
    if (child.exitCode !== null) break;
    const active = path.join(dir, "DevToolsActivePort");
    if (fs.existsSync(active)) {
      port = Number(fs.readFileSync(active, "utf8").split("\n")[0]);
      break;
    }
    await sleep(100);
  }
  if (!port) {
    child.kill("SIGTERM");
    throw new Error("Chromium DevTools did not start: " + error.slice(-1200));
  }
  return { dir, child, port };
}

class CDP {
  constructor(socket) {
    this.socket = socket;
    this.serial = 0;
    this.pending = new Map();
    socket.onmessage = message => {
      const info = JSON.parse(message.data);
      if (!info.id || !this.pending.has(info.id)) return;
      const [resolve, reject, timeout] = this.pending.get(info.id);
      clearTimeout(timeout);
      this.pending.delete(info.id);
      if (info.error) reject(new Error(JSON.stringify(info.error)));
      else resolve(info.result || {});
    };
  }
  call(method, params = {}) {
    const id = ++this.serial;
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error("CDP timeout: " + method));
      }, 12000);
      this.pending.set(id, [resolve, reject, timeout]);
      this.socket.send(JSON.stringify({ id, method, params }));
    });
  }
  async evaluate(expression) {
    const response = await this.call("Runtime.evaluate", {
      expression, returnByValue: true, awaitPromise: true,
    });
    if (response.exceptionDetails) {
      throw new Error("Browser JavaScript exception: " +
        (response.exceptionDetails.text || JSON.stringify(response.exceptionDetails)));
    }
    return response.result?.value;
  }
  async click(selector) {
    const point = await this.evaluate(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return null;
      el.scrollIntoView({block:"center", inline:"nearest", behavior:"instant"});
      const rect = el.getBoundingClientRect();
      return {x: rect.left + rect.width/2, y: rect.top + rect.height/2,
        visible: rect.width>0 && rect.height>0 &&
          rect.top>=0 && rect.bottom<=window.innerHeight};
    })()`);
    assert(point, "Missing clickable element: " + selector);
    assert(point.visible, "Control not visible in viewport: " + selector);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await this.call("Input.dispatchMouseEvent", {
        type, x: point.x, y: point.y, button: "left", clickCount: 1,
      });
    }
    await sleep(75);
  }
}

async function browserTest(cdp, width, height, mobile) {
  await cdp.call("Emulation.setDeviceMetricsOverride", {
    width, height, deviceScaleFactor: 1, mobile,
  });
  await cdp.call("Page.navigate", { url: PAGE_URL });
  let ready = false;
  for (let attempt = 0; attempt < 100; attempt++) {
    ready = await cdp.evaluate(`(() => {
      const stage = document.getElementById("wall-stage");
      const art = document.getElementById("wall-art");
      return document.readyState === "complete" &&
        !!stage && !!art && art.style.width === "35%" &&
        document.querySelectorAll("[data-wall-theme]").length === 4;
    })()`).catch(() => false);
    if (ready) break;
    await sleep(150);
  }
  assert(ready, "Public wall page did not initialize: " + width);
  const initial = await cdp.evaluate(`(() => ({
    stage: document.getElementById("wall-stage").className,
    overflow: document.documentElement.scrollWidth - window.innerWidth,
    imageSrc: document.querySelector("#wall-art img")?.getAttribute("src") || "",
    paint: getComputedStyle(document.getElementById("wall-stage")).backgroundImage,
  }))()`);
  assert(initial.stage.includes("theme-cream"), "Wall should start cream");
  assert(initial.imageSrc.includes("/art-preview-v2/"),
    "Artwork must use the protected preview rendition");
  assert(initial.overflow <= 3, "Horizontal layout overflow at " + width +
    "px: " + initial.overflow + "px");

  const colours = ["sand", "grey", "dark", "cream"];
  const paints = new Set([initial.paint]);
  for (const colour of colours) {
    await cdp.click('[data-wall-theme="' + colour + '"]');
    const state = await cdp.evaluate(`(() => {
      const stage = document.getElementById("wall-stage");
      return {
        className: stage.className,
        paint: getComputedStyle(stage).backgroundImage,
        pressed: [...document.querySelectorAll("[data-wall-theme]")]
          .filter(b => b.getAttribute("aria-pressed") === "true")
          .map(b => b.dataset.wallTheme),
      };
    })()`);
    assert(state.className.includes("theme-" + colour),
      "Click did not select " + colour + " at " + width + "px");
    assert.deepEqual(state.pressed, [colour], "Incorrect pressed swatch");
    paints.add(state.paint);
  }
  assert.equal(paints.size, 4, "All four colour options need distinct wall backgrounds");

  // Upload a synthetic PNG through the actual browser File API. No network upload.
  const uploaded = await cdp.evaluate(`(() => {
    const raw = atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScL/nwAAAABJRU5ErkJggg==");
    const bytes = Uint8Array.from(raw, c => c.charCodeAt(0));
    const file = new File([bytes], "test-room.png", {type:"image/png"});
    const data = new DataTransfer();
    data.items.add(file);
    const input = document.getElementById("room-upload");
    input.files = data.files;
    input.dispatchEvent(new Event("change", {bubbles:true}));
    return input.files.length === 1;
  })()`);
  assert(uploaded, "Could not simulate client-side file input");
  let showedPhoto = false;
  for (let attempt = 0; attempt < 30; attempt++) {
    showedPhoto = await cdp.evaluate(`(() => {
      const photo = document.getElementById("room-photo");
      return !photo.hidden && document.getElementById("wall-stage")
        .classList.contains("has-photo");
    })()`);
    if (showedPhoto) break;
    await sleep(100);
  }
  assert(showedPhoto, "Locally uploaded room photo was not displayed");
  await cdp.click('[data-wall-theme="grey"]');
  assert(await cdp.evaluate(`(() => {
    const photo = document.getElementById("room-photo");
    const stage = document.getElementById("wall-stage");
    return photo.hidden && !stage.classList.contains("has-photo") &&
      stage.classList.contains("theme-grey") &&
      document.getElementById("room-upload").value === "";
  })()`), "Switching from private photo to wall colour failed");

  // Force a delayed image onload in an actual browser. Switching to a
  // preset during that pending load must invalidate the stale callback.
  const race = await cdp.evaluate(`(() => {
    const photo = document.getElementById("room-photo");
    const input = document.getElementById("room-upload");
    const oldSetter = Object.getOwnPropertyDescriptor(photo, "src");
    Object.defineProperty(photo, "src", {
      configurable: true,
      get() { return this.__delayedSrc || ""; },
      set(value) { this.__delayedSrc = value; },
    });
    const files = new DataTransfer();
    files.items.add(new File(["local only"], "slow.jpg", {type:"image/jpeg"}));
    input.files = files.files;
    input.dispatchEvent(new Event("change", {bubbles:true}));
    const staleCallback = photo.onload;
    const wasLoading = photo.hidden && typeof staleCallback === "function";
    document.querySelector('[data-wall-theme="sand"]').click();
    if (staleCallback) staleCallback();
    const stage = document.getElementById("wall-stage");
    const result = {wasLoading, hidden:photo.hidden, hasPhoto:stage.classList.contains("has-photo"),
      wallSand:stage.classList.contains("theme-sand"),
      currentStatus:document.getElementById("room-status").textContent};
    if (oldSetter) Object.defineProperty(photo, "src", oldSetter);
    else delete photo.src;
    return result;
  })()`);
  assert(race.wasLoading, "Delayed local photo did not enter loading state");
  assert(race.hidden && !race.hasPhoto && race.wallSand &&
    race.currentStatus === "Sandstone wall",
    "Late photo load must not override a chosen wall at " + width + "px");

  await cdp.click('[data-frame="black"]');
  assert(await cdp.evaluate(
    'document.getElementById("wall-art").classList.contains("wall-frame-black")'),
    "Black frame selection failed");

  await cdp.click("#wall-reset");
  assert(await cdp.evaluate(`(() => {
    const stage = document.getElementById("wall-stage");
    return stage.classList.contains("theme-cream") &&
      document.getElementById("wall-art").classList.contains("wall-frame-natural") &&
      document.getElementById("wall-size").value === "35";
  })()`), "Wall reset failed");

  console.log("PASS: real Chromium " + width + "x" + height +
    " (all four paint colours, photo-load cancellation, private photo, frame, reset, no overflow)");
}

async function main() {
  let browser;
  let socket;
  try {
    browser = await launchChrome();
    const list = await fetch("http://127.0.0.1:" + browser.port + "/json")
      .then(response => response.json());
    const target = list.find(entry => entry.type === "page");
    assert(target?.webSocketDebuggerUrl, "No Chrome page target");
    socket = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.onopen = resolve;
      socket.onerror = reject;
    });
    const cdp = new CDP(socket);
    await cdp.call("Page.enable");
    await cdp.call("Runtime.enable");
    await browserTest(cdp, 1440, 900, false);
    await browserTest(cdp, 390, 844, true);
  } finally {
    if (socket && socket.readyState === WebSocket.OPEN) socket.close();
    if (browser) {
      if (browser.child.exitCode === null && browser.child.signalCode === null) {
        const closed = new Promise(resolve => browser.child.once("close", resolve));
        browser.child.kill("SIGTERM");
        await Promise.race([closed, sleep(2500)]);
        if (browser.child.exitCode === null && browser.child.signalCode === null) {
          browser.child.kill("SIGKILL");
          await Promise.race([closed, sleep(1500)]);
        }
      }
      // Chromium may still be flushing profile files when its parent exits.
      // Retry harmless ENOTEMPTY/EBUSY during cleanup instead of masking a
      // meaningful test assertion with a teardown-only error.
      try {
        fs.rmSync(browser.dir, {
          recursive:true, force:true, maxRetries:10, retryDelay:200,
        });
      } catch (cleanupError) {
        console.warn("QA profile cleanup warning:", cleanupError.message);
      }
    }
  }
}

main().catch(error => {
  console.error("FAIL: Padiki real-browser wall check:", error.message);
  process.exitCode = 1;
});
