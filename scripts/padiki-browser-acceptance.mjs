#!/usr/bin/env node
// Read-only real-browser acceptance checks for the public Padiki gallery.
// Uses Chrome DevTools Protocol, no external npm package required.
// Does not log in, create orders, send messages, or modify content.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const dir = mkdtempSync(join(tmpdir(), "padiki-browser-smoke-"));
const port = 9247;
const chrome = spawn("/usr/bin/chromium-browser", [
  "--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
  "--disable-gpu", "--no-first-run", "--disable-background-networking",
  "--remote-allow-origins=*", "--remote-debugging-port=" + port,
  "--user-data-dir=" + dir, "about:blank",
], { stdio: "ignore" });
const sleep = n => new Promise(r => setTimeout(r, n));
const deadline = ms => Date.now() + ms;
let ws;
let request = 1;
const awaiting = new Map();
function check(ok, message) { if (!ok) throw Error(message); }
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = request++;
    awaiting.set(id, {resolve, reject});
    ws.send(JSON.stringify({id, method, params}));
  });
}
async function evaluate(expression) {
  const answer = await send("Runtime.evaluate", {
    expression, awaitPromise: true, returnByValue: true,
  });
  if (answer.error || answer.result?.exceptionDetails) {
    throw Error("Browser evaluation failed: " + JSON.stringify(answer).slice(0, 400));
  }
  return answer.result?.result?.value;
}
async function viewport(width) {
  await send("Emulation.setDeviceMetricsOverride", {
    width, height: 850, deviceScaleFactor: 1, mobile: width <= 900,
  });
}
async function navigate(path) {
  await send("Page.navigate", { url:"https://padikiartgallery.com" + path });
  const until = deadline(18000);
  while (Date.now() < until) {
    const ok = await evaluate('document.readyState === "complete" && !!document.querySelector("header")').catch(() => false);
    if (ok) {await sleep(350); return;}
    await sleep(225);
  }
  throw Error("Page never loaded: " + path);
}
const routes = [
  "/", "/artworks/", "/shop/", "/collections/", "/journal/",
  "/events/", "/exhibitions/", "/art-finder/", "/viewing/",
  "/commission/", "/contact/", "/cart/",
  "/artwork/the-journey-to-freedom/",
  "/journal/unveiling-the-worlds-largest-leaf-print-painting/",
];
const problems = [];
try {
  let target;
  for (let i = 0; i < 60; i++) {
    try {
      const targets = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
      target = targets.find(x => x.type === "page");
      if (target) break;
    } catch {}
    await sleep(200);
  }
  check(target, "Chrome did not launch");
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, {once:true});
    ws.addEventListener("error", reject, {once:true});
  });
  ws.addEventListener("message", e => {
    const msg = JSON.parse(e.data);
    if (msg.id && awaiting.has(msg.id)) {
      const p = awaiting.get(msg.id); awaiting.delete(msg.id);
      msg.error ? p.reject(Error(msg.error.message)) : p.resolve(msg);
    }
  });
  await send("Page.enable");
  await send("Runtime.enable");
  for (const width of [1440, 900, 390, 360]) {
    await viewport(width);
    for (const path of routes) {
      await navigate(path);
      const result = await evaluate(`(()=>({
        path:location.pathname,
        title:document.title?.slice(0,80),
        heading:document.querySelector("h1")?.textContent.trim().replace(/\\s+/g," ").slice(0,80),
        htmlWidth:document.documentElement.scrollWidth,
        bodyWidth:document.body.scrollWidth,
        viewport:innerWidth,
        nav:!!document.querySelector("#site-nav"),
        canonical:document.querySelector('link[rel="canonical"]')?.href||"",
        images:[...document.querySelectorAll("main img")].length,
        brokenVisible:[...document.querySelectorAll("main img")].filter(i=>i.loading!=="lazy" && !i.matches(".lightbox-image:not([src])") && i.complete && !i.naturalWidth).slice(0,5).map(i=>i.src.slice(0,75) || "(missing source)"),
        menuToggle:!!document.querySelector("#menu-toggle"),
      }))()`);
      console.log(width, path, JSON.stringify(result));
      if (!result.heading) problems.push(width + " " + path + ": no H1");
      if (result.htmlWidth > width + 4 || result.bodyWidth > width + 4) {
        problems.push(width + " " + path + ": horizontal page overflow "
          + Math.max(result.htmlWidth, result.bodyWidth) + " > " + width);
      }
      if (!result.nav) problems.push(width + " " + path + ": missing navigation");
      if (!result.menuToggle) problems.push(width + " " + path + ": missing responsive nav button");
      if (result.brokenVisible.length) {
        problems.push(width + " " + path + ": broken eager images "
          + result.brokenVisible.join(", "));
      }
      if (result.canonical && !result.canonical.startsWith("https://padikiartgallery.com/")) {
        problems.push(width + " " + path + ": incorrect canonical host");
      }
    }
  }
  await viewport(390);
  await navigate("/");
  const menu = await evaluate(`(()=>{
    const button=document.querySelector("#menu-toggle");
    button?.click();
    const nav=document.querySelector("#site-nav");
    const group=nav?.querySelector("details[data-nav-group]");
    group?.querySelector("summary")?.click();
    return {open:group?.open,expanded:button?.getAttribute("aria-expanded"),
      visible:nav?getComputedStyle(nav).display:"none"};
  })()`);
  check(menu.open && menu.expanded === "true" && menu.visible !== "none",
    "Mobile navigation accordion failed");
  if (problems.length) {
    for (const item of problems) console.error("FAIL", item);
    throw Error(problems.length + " acceptance findings");
  }
  console.log("PADIKI PUBLIC BROWSER ACCEPTANCE PASS: "
    + (routes.length * 4) + " responsive route/viewport checks and nav interaction");
} catch (error) {
  console.error("PADIKI PUBLIC BROWSER ACCEPTANCE FAILED:", error?.stack || error);
  process.exitCode = 1;
} finally {
  try {ws?.close();} catch {}
  try {chrome.kill("SIGTERM");} catch {}
  await sleep(500);
  try {rmSync(dir, {recursive:true, force:true});} catch {}
}
