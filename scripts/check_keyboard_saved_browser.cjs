#!/usr/bin/env node
/**
 * Read-only keyboard navigation and private collector saved-page audit.
 * No npm dependencies. Requires Chromium and Node.js >= 22.
 * Runs read-only on the public site: no form submissions, user accounts,
 * merchant operations, image uploads, or private customer data.
 *
 * Usage: node scripts/check_keyboard_saved_browser.cjs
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
    let point = null;
    for(let attempt=0;attempt<15;attempt++) {
      point = await this.evaluate(`(() => {
        const el = document.querySelector(${JSON.stringify(selector)});
        if(!el)return null;
        el.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});
        const rect=el.getBoundingClientRect();
        const left=Math.max(0,rect.left),right=Math.min(innerWidth,rect.right);
        const top=Math.max(0,rect.top),bottom=Math.min(innerHeight,rect.bottom);
        // Accept the visible intersection for artwork images taller than
        // the viewport. CSS View Transitions can mask pointer targets for
        // a brief period after navigation despite document.readyState.
        const x=(left+right)/2,y=(top+bottom)/2;
        const hit=document.elementFromPoint(x,y);
        return {x,y,visible:right-left>5&&bottom-top>5,
          hittable:!!hit&&(hit===el||el.contains(hit)||
            !!hit.closest("label")?.contains(el)),
          hitTag:hit?.tagName,hitClass:typeof hit?.className==="string"?
            hit.className.slice(0,70):"",
          path:location.pathname};
      })()`);
      if(point?.visible&&point?.hittable)break;
      await sleep(125);
    }
    assert(point,"Missing clickable element: "+selector);
    assert(point.visible,"Control not visible in viewport: "+selector);
    assert(point.hittable,"Control obscured by overlay / transition: "+
      selector+" "+JSON.stringify(point));
    for(const type of ["mousePressed","mouseReleased"]) {
      await this.call("Input.dispatchMouseEvent", {
        type,x:point.x,y:point.y,button:"left",clickCount:1});
    }
    await sleep(75);
  }}




async function waitFor(cdp,label,predicate){
  for(let i=0;i<90;i++){
    const value=await cdp.evaluate(predicate).catch(()=>null);
    if(value)return value;
    await sleep(140);
  }
  throw new Error("Timed out: "+label);
}
async function key(cdp,name,code,numeric) {
  await cdp.call("Input.dispatchKeyEvent",{
    type:name==="Enter"?"rawKeyDown":"keyDown",
    key:name,code,windowsVirtualKeyCode:numeric,
    nativeVirtualKeyCode:numeric
  });
  if(name==="Enter"){
    // Chromium's CDP requires a character event for native summary
    // activation; ordinary rawKeyDown alone does not synthesize keypress.
    await cdp.call("Input.dispatchKeyEvent",{
      type:"char",text:"\\r",key:name,code,
      windowsVirtualKeyCode:numeric,nativeVirtualKeyCode:numeric
    });
  }
  await cdp.call("Input.dispatchKeyEvent",{
    type:"keyUp",key:name,code,windowsVirtualKeyCode:numeric,
    nativeVirtualKeyCode:numeric
  });
  await sleep(110);
}
async function navigate(cdp,path){
  await cdp.call("Page.navigate",{url:"https://padikiartgallery.com"+path});
  await waitFor(cdp,"page "+path,`(()=>
    document.readyState==="complete" && location.pathname===${JSON.stringify(path)} &&
    !!document.querySelector("main") && !!document.querySelector("#site-nav"))()`);
}
async function audit(cdp,width,height,mobile){
  await cdp.call("Emulation.setDeviceMetricsOverride",{
    width,height,deviceScaleFactor:1,mobile
  });
  await navigate(cdp,"/collections/");
  const summary="#site-nav details[data-nav-group] > summary";
  const focusInfo=await cdp.evaluate(`(() => {
    const s=document.querySelector(${JSON.stringify(summary)});
    s.focus();
    return {focused:document.activeElement===s,tag:s.tagName,
      visible:s.getBoundingClientRect().width>0};
  })()`);
  if(mobile) {
    // Open the mobile menu from an actual keyboard press.
    await cdp.evaluate('document.querySelector("#menu-toggle").focus()');
    await key(cdp," ","Space",32);
    const opened=await cdp.evaluate(`(()=>
      document.querySelector("#menu-toggle").getAttribute("aria-expanded")==="true" &&
      document.querySelector("#site-nav").classList.contains("open"))()`);
    assert(opened,"Space must open the mobile menu");
    // An active Collections child makes Discover open automatically.
    const pre=await cdp.evaluate('document.querySelector("#site-nav details[data-nav-group]").open');
    assert(pre,"The active Discover group must be expanded after opening mobile nav");
  } else {
    assert(focusInfo.focused&&focusInfo.visible,"Desktop summary must be keyboard-focusable");
    const initialOpen=await cdp.evaluate(
      'document.querySelector("#site-nav details[data-nav-group]").open');
    console.log("DESKTOP_BEFORE_ENTER",initialOpen,focusInfo);
    await key(cdp,"Enter","Enter",13);
    const afterEnter=await cdp.evaluate(
      'document.querySelector("#site-nav details[data-nav-group]").open');
    console.log("DESKTOP_AFTER_ENTER",afterEnter);
    assert(afterEnter,"Enter must expand Discover on desktop");
  }
  await cdp.evaluate('document.querySelector("#site-nav details[data-nav-group] > summary").focus()');
  await key(cdp,"Tab","Tab",9);
  const tab=await cdp.evaluate(`(() => ({
    tag:document.activeElement?.tagName,
    href:document.activeElement?.getAttribute("href")||"",
    label:document.activeElement?.textContent?.trim()?.slice(0,45)
  }))()`);
  assert(tab.tag==="A"&&tab.href.includes("/collections/"),
    "Tab from opened summary must reach Collections child: "+JSON.stringify(tab));

  await key(cdp,"Escape","Escape",27);
  const afterEscape=await cdp.evaluate(`(() => ({
    groupOpen:document.querySelector("#site-nav details[data-nav-group]").open,
    focusedSummary:document.activeElement===
      document.querySelector("#site-nav details[data-nav-group] > summary"),
    menuExpanded:document.querySelector("#menu-toggle").getAttribute("aria-expanded"),
  }))()`);
  assert(!afterEscape.groupOpen,"Escape must collapse the current dropdown");
  if(!mobile){
    assert(afterEscape.focusedSummary,"Escape must restore focus to summary");
  }else{
    // Nested escape semantics: first closes the active submenu and moves
    // focus back to its summary; second closes the parent mobile menu.
    assert(afterEscape.focusedSummary,"First Escape must focus submenu summary");
    assert(afterEscape.menuExpanded==="true",
      "First Escape should only dismiss the submenu, not the entire menu");
    await key(cdp,"Escape","Escape",27);
    assert(await cdp.evaluate(`(() =>
      document.querySelector("#menu-toggle").getAttribute("aria-expanded")==="false" &&
      !document.querySelector("#site-nav").classList.contains("open") &&
      document.activeElement===document.querySelector("#menu-toggle"))()`),
      "Second Escape must close mobile navigation and restore focus to menu toggle");
  }

  // On a clean anonymous browser, saved artwork pages are private and
  // explicitly non-indexable despite returning a public 200.
  await navigate(cdp,"/collector/saved/");
  const page=await cdp.evaluate(`(() => ({
    empty:document.body.textContent.includes("Nothing saved just yet."),
    robots:document.querySelector('meta[name="robots"]')?.content||"",
    overflow:document.documentElement.scrollWidth-window.innerWidth
  }))()`);
  assert(page.empty,"Anonymous saved collection must start empty");
  assert(page.robots.includes("noindex"),"Saved artwork HTML needs noindex");
  assert(page.overflow<=4,"Saved artwork page overflows at "+width+"px");

  console.log("PASS keyboard and saved privacy",width+"x"+height,
    "Enter/Space, Tab to child, Escape restored focus, empty/noindex/fit");
}
async function main(){
  const response=await fetch("https://padikiartgallery.com/collector/saved/",{
    redirect:"manual",
    headers:{"User-Agent":"PadikiReadOnlyQA/1.0"}
  });
  assert.equal(response.status,200,"Collector saved page should be reachable anonymously");
  assert(response.headers.get("cache-control")?.includes("no-store"),
    "Saved artwork response must prohibit caching");
  assert(response.headers.get("x-robots-tag")?.includes("noindex"),
    "Saved artwork response needs X-Robots-Tag noindex at HTTP level");
  let browser,socket;
  try {
    browser=await launchChrome();
    const tabs=await fetch("http://127.0.0.1:"+browser.port+"/json").then(r=>r.json());
    const target=tabs.find(x=>x.type==="page");
    assert(target?.webSocketDebuggerUrl,"No Chromium page target");
    socket=new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
    const cdp=new CDP(socket);
    await cdp.call("Page.enable");
    await cdp.call("Runtime.enable");
    for(const [width,height,mobile] of [[390,844,true],[1440,900,false]]){
      await audit(cdp,width,height,mobile);
    }
  } finally {
    if(socket&&socket.readyState===WebSocket.OPEN)socket.close();
    if(browser) {
      const closed=new Promise(resolve=>browser.child.once("close",resolve));
      browser.child.kill("SIGTERM");
      await Promise.race([closed,sleep(2500)]);
      if(browser.child.exitCode===null&&browser.child.signalCode===null)
        browser.child.kill("SIGKILL");
      try {fs.rmSync(browser.dir,{recursive:true,force:true,maxRetries:10,retryDelay:200});}
      catch(e){console.warn("Chromium profile cleanup:",e.message);}
    }
  }
}
main().catch(error=>{
  console.error("FAIL keyboard/collector audit",error.message);
  process.exitCode=1;
});
