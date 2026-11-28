/* Regression for Padiki touch navigation accordion focus handling.
 * Run with: node scripts/test_site_navigation.cjs
 * Or PADIKI_NAV_JS=/path/to/candidate.js node scripts/test_site_navigation.cjs
 */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");

class Target {
  constructor(label="") {
    this.label=label;
    this.listeners=new Map();
    this.open=false;
    this.classList={contains:()=>false};
  }
  addEventListener(type,listener){this.listeners.set(type,listener);}
  dispatch(type,detail={}){this.listeners.get(type)?.(detail);}
  contains(child){return child===this||child===this.summary;}
  querySelector(selector){return selector==="summary"?this.summary:null;}
}
const discover=new Target("Discover"),stories=new Target("Stories"),connect=new Target("Connect");
const groups=[discover,stories,connect];
for(const group of groups){
  group.summary=new Target(group.label+" summary");
  group.summary.focus=()=>{};
}
const nav=new Target("nav");
nav.querySelectorAll=selector=>selector==="details[data-nav-group]"?groups:[];
nav.contains=child=>groups.some(g=>g.contains(child));
const menu=new Target("menu");
menu.getAttribute=()=>null;
const document={
  getElementById:id=>id==="site-nav"?nav:id==="menu-toggle"?menu:null,
  addEventListener(){},
};
const narrow={matches:true,addEventListener(){}};
const window={matchMedia:()=>narrow};
const source=process.env.PADIKI_NAV_JS||
  path.join(__dirname,"..","padiki","static","js","site-navigation.js");
vm.runInNewContext(fs.readFileSync(source,"utf8"),{document,window},{
  filename:"site-navigation.js",timeout:2000,
});

// A touch on Stories causes focus to leave Discover during pointerdown.
// Mobile must NOT collapse Discover before Stories has received touchend.
discover.open=true;
discover.dispatch("focusout",{relatedTarget:stories.summary});
assert.equal(discover.open,true,
  "Mobile focusout prematurely collapses Discover before Stories tap");

// After Stories opens, native <details> toggle should close Discover safely.
stories.open=true;
stories.dispatch("toggle");
assert.equal(discover.open,false,"A newly opened group should close other groups");
assert.equal(stories.open,true,"The newly opened group must remain visible");

// Desktop keyboard/pointer navigation should still close on focus leaving.
narrow.matches=false;
stories.open=true;
stories.dispatch("focusout",{relatedTarget:discover.summary});
assert.equal(stories.open,false,"Desktop focusout must still close old dropdown");

// Focus movement inside a desktop group must never close it.
stories.open=true;
stories.dispatch("focusout",{relatedTarget:stories.summary});
assert.equal(stories.open,true,"Internal focus transition must preserve open group");

// Enter must operate a native summary even when the browser omits the
// synthesized activation click. Repeated keyDown must not oscillate state.
discover.open=false;
let prevented=0;
const enter = {key:"Enter",repeat:false,altKey:false,ctrlKey:false,metaKey:false,
  preventDefault(){prevented++;}};
discover.summary.dispatch("keydown",enter);
assert.equal(discover.open,true,"Enter should expand a closed group");
assert.equal(prevented,1,"Enter default must be canceled to prevent double toggle");
discover.summary.dispatch("keydown",{...enter,repeat:true});
assert.equal(discover.open,true,"Autorepeat must not close a newly opened group");
discover.summary.dispatch("keydown",{key:" ",repeat:false,
  preventDefault(){throw Error("Space must keep native activation");}});
assert.equal(discover.open,true,"Leave native Space interaction untouched");
discover.summary.dispatch("keydown",enter);
assert.equal(discover.open,false,"Second Enter should collapse group");

console.log("PASS: mobile focus, native sibling toggle, desktop focusout, Enter and repeat safety");
