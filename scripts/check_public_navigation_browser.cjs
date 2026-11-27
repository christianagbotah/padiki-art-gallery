#!/usr/bin/env node
/**
 * Real-browser navigation and public enquiry UX acceptance.
 * No npm dependencies. Requires Chromium and Node.js >= 22.
 * Runs read-only on the public site: no form submissions, user accounts,
 * merchant operations, image uploads, or private customer data.
 *
 * Usage: node scripts/check_public_navigation_browser.cjs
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



async function until(cdp, description, test, attempts=110) {
  for(let i=0;i<attempts;i++){
    const result=await cdp.evaluate(test).catch(()=>false);
    if(result)return result;
    await sleep(130);
  }
  const url=await cdp.evaluate("location.href").catch(()=>"unknown");
  throw new Error("Timed out: "+description+" at "+url);
}
async function openPage(cdp,path){
  await cdp.call("Page.navigate",{url:"https://padikiartgallery.com"+path});
  await until(cdp,"load "+path,`(()=>
    document.readyState==="complete" && location.pathname===${JSON.stringify(path)} &&
    !!document.querySelector("main") && !!document.querySelector("h1"))()`);
}
async function measure(cdp,label,width){
  const info=await cdp.evaluate(`(() => ({
    scrollWidth:document.documentElement.scrollWidth,
    viewport:innerWidth,
    heading:document.querySelector("h1")?.textContent?.trim()?.slice(0,90),
    inputCount:[...document.querySelectorAll("main input,main textarea,main select")]
      .filter(el=>getComputedStyle(el).display!=="none").length,
    formCount:document.querySelectorAll("main form").length,
    navVisible:getComputedStyle(document.querySelector("#site-nav")).display,
  }))()`);
  assert(info.heading, label+": missing accessible H1");
  assert(info.scrollWidth<=width+4,
    label+" horizontal overflow: "+JSON.stringify(info));
  console.log("PASS",label,width+"px","width="+info.scrollWidth,
    "fields="+info.inputCount,"forms="+info.formCount);
  return info;
}
async function touchTap(cdp,selector) {
  // Mobile nav scrolls inside a fixed overlay. Send genuine CDP touch
  // events rather than emulated mouse clicks to test the touch path.
  await cdp.evaluate(`(() => {
    document.querySelector(${JSON.stringify(selector)})?.scrollIntoView({
      block:"center",inline:"nearest",behavior:"instant"});
  })()`);
  await sleep(350);
  const point=await cdp.evaluate(`(() => {
    const el=document.querySelector(${JSON.stringify(selector)});
    if(!el)return null;
    const r=el.getBoundingClientRect();
    return {x:r.left+r.width/2,y:r.top+r.height/2,
      hit:document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)
        ?.outerHTML?.slice(0,120),height:innerHeight,scrollY,
      navScroll:document.querySelector("#site-nav")?.scrollTop};
  })()`);
  assert(point,"Missing touch target: "+selector);
  console.log("TOUCH POINT",selector,JSON.stringify(point));
  await cdp.call("Input.dispatchTouchEvent",{
    type:"touchStart",touchPoints:[{x:point.x,y:point.y}]});
  await sleep(80);
  await cdp.call("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
  await sleep(350);
}
async function navAudit(cdp,width) {
  await openPage(cdp,"/collections/");
  await measure(cdp,"Collections/navigation",width);
  const narrow=width<=1024;
  const defaultStatus=await cdp.evaluate(`(() => ({
    menu:getComputedStyle(document.querySelector("#menu-toggle")).display,
    nav:getComputedStyle(document.querySelector("#site-nav")).display,
    groupTitles:[...document.querySelectorAll("#site-nav details.nav-group > summary")]
      .map(x=>x.textContent.trim()),
    active:document.querySelector('#site-nav a[href="/collections/"]')?.getAttribute("aria-current"),
    discover:document.querySelector("#site-nav details.has-active-child")?.open || false
  }))()`);
  assert(defaultStatus.groupTitles.some(x=>x.includes("Discover")));
  assert(defaultStatus.groupTitles.some(x=>x.includes("Stories")));
  assert(defaultStatus.groupTitles.some(x=>x.includes("Connect")));
  assert.equal(defaultStatus.active,"page","Collection link should be active");
  if(narrow){
    assert.equal(defaultStatus.nav,"none","Nav should collapse to mobile toggle");
    await cdp.click("#menu-toggle");
    const state=await until(cdp,"mobile menu opens",`(() => {
      const nav=document.querySelector("#site-nav");
      const toggle=document.querySelector("#menu-toggle");
      const active=nav.querySelector("details.has-active-child");
      return nav.classList.contains("open")&&
        getComputedStyle(nav).display!=="none"&&
        toggle.getAttribute("aria-expanded")==="true"&&active?.open;
    })()`);
    assert(state,"Mobile nav did not open and reveal active parent");
    await touchTap(cdp,'#site-nav details[data-nav-group] > summary');
    // Toggling the active group should be reversible by the native details.
    await sleep(100);
    await touchTap(cdp,'#site-nav details[data-nav-group] > summary');
    await sleep(100);
    const shouldBeOpen=await cdp.evaluate('document.querySelector("#site-nav details[data-nav-group]").open');
    assert(shouldBeOpen,"Discover accordion failed to reopen");
    await cdp.evaluate(`(() => {
      window.__navTimeline=[];
      const states=()=>[...document.querySelectorAll("#site-nav details[data-nav-group]")]
        .map(x=>x.querySelector("summary").textContent.trim()+":"+x.open).join("|");
      document.querySelectorAll("#site-nav details[data-nav-group]").forEach(g=>{
        g.addEventListener("toggle",()=>window.__navTimeline.push(
          "toggle "+g.querySelector("summary").textContent.trim()+" "+states()));
      });
      document.addEventListener("pointerdown",event=>window.__navTimeline.push(
        "pointerdown "+event.target.tagName+" "+(event.target.textContent||"").slice(0,35)+
        " x:"+event.clientX+" y:"+event.clientY),true);
      document.querySelector("#site-nav").addEventListener("click",event=>
        window.__navTimeline.push("click "+event.target.tagName+" "+states()),true);
    })()`);
    console.log("NAV BEFORE STORIES", await cdp.evaluate(`([...document.querySelectorAll("#site-nav details[data-nav-group]")].map(x=>({label:x.querySelector("summary")?.textContent.trim(),open:x.open})))`));
    await touchTap(cdp,'#site-nav details[data-nav-group]:nth-of-type(2) > summary');
    await sleep(450);
    const groups=await cdp.evaluate(`(() => [...document.querySelectorAll("#site-nav details[data-nav-group]")]
      .map(x=>({label:x.querySelector("summary")?.textContent?.trim(),open:x.open})))()`);
    console.log("NAV AFTER STORIES",JSON.stringify(groups));
    console.log("NAV TIMELINE",await cdp.evaluate("window.__navTimeline"));
    assert(groups.filter(x=>x.open).length===1,
      "Only one nav accordion should remain open: "+JSON.stringify(groups));
    await cdp.click("#menu-toggle");
    assert(await cdp.evaluate(`(() =>
      document.querySelector("#menu-toggle").getAttribute("aria-expanded")==="false"&&
      !document.querySelector("#site-nav").classList.contains("open"))()`),
      "Mobile menu did not close");
  }else{
    assert.notEqual(defaultStatus.nav,"none","Desktop navigation should be visible");
    // Native HTML <details> must be keyboard accessible even if JS is missing.
    const group=await cdp.evaluate(`(() => {
      const el=document.querySelector("#site-nav details[data-nav-group]");
      const summary=el.querySelector("summary");
      return {role:summary.tagName,visible:!!summary.getBoundingClientRect().width}
    })()`);
    assert.equal(group.role,"SUMMARY");
    assert(group.visible);
  }
  console.log("PASS",width+"px","Discover/Stories/Connect hierarchy, active route and nav mode");
}
async function audit(cdp,width,height,mobile) {
  await cdp.call("Emulation.setDeviceMetricsOverride",{
    width,height,mobile,deviceScaleFactor:1
  });
  await navAudit(cdp,width);
  for(const [path,label,selector] of [
    ["/exhibitions/","Viewing rooms","h1"],
    ["/journal/","Journal","h1"],
    ["/events/","Events","h1"],
    ["/viewing/","Private viewing request","form"],
    ["/commission/","Commission enquiry","form"],
    ["/contact/","Contact form","form"],
    ["/collector/join/","Collector signup","h1"],
    ["/collector/sign-in/","Collector sign-in","form"],
  ]){
    await openPage(cdp,path);
    const info=await measure(cdp,label,width);
    if(["Private viewing request","Commission enquiry","Contact form"].includes(label)){
      assert(info.formCount>0,label+": missing form");
      const safe=await cdp.evaluate(`(() => {
        const form=document.querySelector("main form");
        const names=[...form.querySelectorAll("input,textarea,select")]
          .map(x=>x.name);
        return {method:form.method.toLowerCase(),
          hasCsrf:!!form.querySelector('input[name="csrfmiddlewaretoken"]'),
          names, buttons:[...form.querySelectorAll('button[type=submit],input[type=submit]')]
            .map(x=>x.textContent?.trim().slice(0,50))}
      })()`);
      assert(safe.method==="post"&&safe.hasCsrf,label+" must be CSRF-protected POST");
      assert(safe.buttons.length>0,label+" must have a submit action");
      // Read-only: never click submit or send user data.
    }
  }
  console.log("PASS public navigation + enquiry audit",width+"x"+height);
}
async function main(){
  let browser,socket;
  try{
    browser=await launchChrome();
    const tabs=await fetch("http://127.0.0.1:"+browser.port+"/json").then(r=>r.json());
    const target=tabs.find(x=>x.type==="page");
    assert(target?.webSocketDebuggerUrl,"No Chromium target");
    socket=new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
    const cdp=new CDP(socket);
    await cdp.call("Page.enable");
    await cdp.call("Runtime.enable");
    await cdp.call("Network.enable");
    const sizes=[[360,780,true],[390,844,true],[768,1024,true],[1440,900,false]];
    for(const [w,h,mobile] of sizes.filter(x=>
      !process.env.PADIKI_AUDIT_WIDTH || String(x[0])===process.env.PADIKI_AUDIT_WIDTH))
      await audit(cdp,w,h,mobile);
  }finally{
    if(socket && socket.readyState===WebSocket.OPEN)socket.close();
    if(browser){
      const closed=new Promise(resolve=>browser.child.once("close",resolve));
      browser.child.kill("SIGTERM");
      await Promise.race([closed,sleep(2500)]);
      if(browser.child.exitCode===null&&browser.child.signalCode===null)
        browser.child.kill("SIGKILL");
      try{fs.rmSync(browser.dir,{recursive:true,force:true,maxRetries:10,retryDelay:200});}
      catch(error){console.warn("Chromium profile cleanup:",error.message);}
    }
  }
}
main().catch(error=>{console.error("FAIL public nav audit",error.message);process.exitCode=1;});
