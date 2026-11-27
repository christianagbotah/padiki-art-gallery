#!/usr/bin/env node
/**
 * Real-browser checkout UX acceptance for the public Padiki art storefront.
 * No npm dependencies. Requires Chromium and Node.js >= 22.
 * Creates only a temporary anonymous collection bag session. Never submits
 * a checkout order, makes a real payment, or uploads visitor images.
 *
 * Usage: node scripts/check_collector_browser.cjs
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


async function until(cdp, description, test, attempts = 90) {
  for (let i=0; i<attempts; i++) {
    const result=await cdp.evaluate(test).catch(()=>false);
    if (result) return result;
    await sleep(150);
  }
  const debug = await cdp.evaluate(`(() => ({
    url:location.href, title:document.title,
    h1:document.querySelector("h1")?.textContent?.trim(),
    form:!!document.querySelector("[data-checkout-request]"),
    warning:document.querySelector(".messages,.alert,.errorlist")?.textContent?.trim()?.slice(0,200),
    body:document.body?.innerText?.slice(0,280)
  }))()`).catch(error => ({error:String(error)}));
  throw new Error("Timed out: "+description+"; "+JSON.stringify(debug));
}
async function openPage(cdp, path, selector) {
  await cdp.call("Page.navigate",{url:"https://padikiartgallery.com"+path});
  return await until(cdp,path, `(() => document.readyState==="complete" &&
    location.pathname===${JSON.stringify(path)} &&
    !!document.querySelector(${JSON.stringify(selector)}) &&
    !document.querySelector('[data-cf-challenge]'))()`);
}
async function metrics(cdp, label, width) {
  const info=await cdp.evaluate(`(() => {
    const elements=[...document.querySelectorAll("body *")];
    const visible = el => {
      const s=getComputedStyle(el);const r=el.getBoundingClientRect();
      return s.display!=="none"&&s.visibility!=="hidden"&&r.width>0&&r.height>0;
    };
    const bad=elements.filter(el => visible(el)&&(
      el.getBoundingClientRect().right>innerWidth+4 ||
      el.getBoundingClientRect().left< -4
    )).slice(0,8).map(el=>({
      tag:el.tagName,cls:typeof el.className==="string"?el.className.slice(0,85):"",
      right:Math.round(el.getBoundingClientRect().right),
      left:Math.round(el.getBoundingClientRect().left),
    }));
    return {path:location.pathname, viewport:innerWidth, document:document.documentElement.scrollWidth,
      bad, count:elements.length, heading:document.querySelector("h1")?.textContent?.trim().slice(0,100)};
  })()`);
  assert(info, "Missing page metrics: "+label);
  if (info.document>width+4) {
    console.log("OVERFLOW",JSON.stringify({label,width,...info}));
    throw new Error(label+" horizontal overflow "+(info.document-width)+"px at "+width+"px");
  }
  console.log("PASS",label,width+"px",info.heading||"", "(document "+info.document+"px)");
}
async function audit(cdp,width,height,mobile) {
  await cdp.call("Network.clearBrowserCookies");
  await cdp.call("Emulation.setDeviceMetricsOverride",{
    width,height,mobile,deviceScaleFactor:1});
  for (const [path,selector,label] of [
    ["/artworks/",".art-grid","Artwork archive"],
    ["/shop/",".art-grid","Shop"],
    ["/artwork/sweet-mother/",".detail-sidebar","Artwork detail"]]) {
    await openPage(cdp,path,selector);
    await metrics(cdp,label,width);
  }
  // The watermarked image opens in a browser-native dialog and must close
  // without exposing a direct original artwork URL.
  await cdp.click(".detail-main-trigger");
  const dlg=await cdp.evaluate(`(() => ({
    open:document.getElementById("artwork-lightbox").open,
    url:document.querySelector("#artwork-lightbox img")?.getAttribute("src")||""
  }))()`);
  assert(dlg.open,"Artwork preview dialog did not open");
  assert(dlg.url.includes("/art-preview-v2/"),"Lightbox must use protected image route");
  await cdp.click("[data-lightbox-close]");
  assert(await cdp.evaluate('!document.getElementById("artwork-lightbox").open'),
    "Lightbox did not close");

  // Add a single sample painting to anonymous *session* bag only.
  // Absolutely no order submission, payment API, provider session or real charge.
  await cdp.click(".cart-add button[type=submit]");
  await until(cdp,"add to bag navigation",`(() =>
    location.pathname==="/cart/"&&!!document.querySelector(".bag-table"))()`);
  await metrics(cdp,"Collection bag",width);
  const bag=await cdp.evaluate(`(() => {
    const qty=document.querySelector(".bag-quantity-form input[name=quantity]");
    const update=document.querySelector(".bag-update-button");
    const q=qty?.getBoundingClientRect(), b=update?.getBoundingClientRect();
    return {
      qtyVisible:!!q&&q.width>0&&q.height>0&&getComputedStyle(qty).display!=="none",
      buttonVisible:!!b&&b.width>0&&b.height>0&&getComputedStyle(update).display!=="none",
      qtyWidth:q?.width, buttonHeight:b?.height, max:qty?.max,
      total:document.querySelector(".summary-row.total")?.textContent?.trim(),
      requestLink:!!document.querySelector('a[href="/checkout/"]')
    };
  })()`);
  assert(bag.qtyVisible&&bag.buttonVisible,"Quantity editing unavailable in bag");
  assert(bag.buttonHeight>=40,"Quantity update target below 40px");
  assert(bag.requestLink,"Bag should link to checkout");
  assert(bag.total?.includes("₵"),"Subtotal must use cedi symbol");

  // Cross-document View Transitions can briefly cover pointer targets
  // even though document.readyState is complete; allow them to finish.
  await sleep(900);
  await cdp.click('a[href="/checkout/"]');
  await until(cdp,"checkout form navigation",`(() =>
    location.pathname==="/checkout/"&&!!document.querySelector("[data-checkout-request]"))()`);
  await metrics(cdp,"Checkout request",width);
  const checkout=await cdp.evaluate(`(() => ({
    hasForm:!!document.querySelector("[data-checkout-request]"),
    radios:[...document.querySelectorAll('input[name=fulfilment]')]
      .map(el=>({value:el.value,visible:!!el.getBoundingClientRect().width})),
    formPost:document.querySelector("[data-checkout-request]")?.method,
    method:document.querySelector("[data-checkout-request]")?.getAttribute("action"),
    addressHidden:document.querySelector("[data-delivery-field]")?.hidden,
    addressDisabled:document.querySelector("[data-delivery-field] textarea")?.disabled,
    metaNoIndex:!!document.querySelector('meta[name=robots][content*=noindex]'),
  }))()`);
  assert(checkout.hasForm && checkout.formPost==="post","Missing protected request form");
  assert(checkout.radios.some(x=>x.value==="pickup")&&
    checkout.radios.some(x=>x.value==="delivery"),"Fulfilment choices absent");
  assert(checkout.metaNoIndex,"Private checkout must be noindex");
  assert(checkout.addressHidden,"Delivery address should start hidden");
  await cdp.click('input[name=fulfilment][value=delivery]');
  const deliveryState = await cdp.evaluate(`(() => {
    const box=document.querySelector("[data-delivery-field]");
    const input=box?.querySelector("textarea,input");
    const radio=document.querySelector('input[name=fulfilment][value=delivery]');
    const r=radio?.getBoundingClientRect();
    const hit=r&&document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    return {hidden:box.hidden,disabled:input.disabled,required:input.required,
      checked:radio.checked,hit:hit?.outerHTML?.slice(0,220),
      hint:document.querySelector("[data-fulfilment-hint]")?.textContent,
      radios:[...document.querySelectorAll('input[name=fulfilment]')].map(x=>({value:x.value,checked:x.checked}))};
  })()`);
  assert(!deliveryState.hidden&&!deliveryState.disabled&&deliveryState.required&&deliveryState.checked,
    "Delivery address not enabled on delivery selection: "+JSON.stringify(deliveryState));
  await cdp.click('input[name=fulfilment][value=pickup]');
  assert(await cdp.evaluate(`(() => {
    const box=document.querySelector("[data-delivery-field]");
    const input=box?.querySelector("textarea,input");
    return box.hidden&&input.disabled&&!input.required&&
      document.querySelector('input[name=fulfilment][value=pickup]').checked;
  })()`),"Delivery address not disabled on pickup");
  console.log("PASS collector UX",width+"x"+height,
    "watermarked lightbox, bag quantity/subtotal, request-only checkout, pickup/delivery");
}
async function main(){
  let browser, socket;
  try{
    browser=await launchChrome();
    const tabs=await fetch("http://127.0.0.1:"+browser.port+"/json").then(r=>r.json());
    const target=tabs.find(x=>x.type==="page");
    assert(target?.webSocketDebuggerUrl,"No Chromium target");
    socket=new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
    const cdp=new CDP(socket);
    await cdp.call("Page.enable"); await cdp.call("Runtime.enable");
    await cdp.call("Network.enable");
    const viewports=[[360,780,true],[390,844,true],[768,1024,true],[1440,900,false]];
    for(const [w,h,mobile] of viewports.filter(v=>
      !process.env.PADIKI_AUDIT_WIDTH || String(v[0])===process.env.PADIKI_AUDIT_WIDTH))
      await audit(cdp,w,h,mobile);
  } finally {
    if(socket&&socket.readyState===WebSocket.OPEN)socket.close();
    if(browser){
      const closed=new Promise(resolve=>browser.child.once("close",resolve));
      browser.child.kill("SIGTERM");
      await Promise.race([closed,sleep(2500)]);
      if(browser.child.exitCode===null&&browser.child.signalCode===null)
        browser.child.kill("SIGKILL");
      try {fs.rmSync(browser.dir,{recursive:true,force:true,maxRetries:10,retryDelay:200});}
      catch(error){console.warn("Chromium profile cleanup:",error.message);}
    }
  }
}
main().catch(error=>{console.error("FAIL collector browser audit",error.message);process.exitCode=1;});
