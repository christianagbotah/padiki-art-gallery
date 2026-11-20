from django.http import HttpResponse
from django.shortcuts import render

WORKER = r"""
"use strict";
const VERSION = "padiki-offline-shell-20261120-v2";
const OFFLINE = "/offline/";
self.addEventListener("install", event => {
  event.waitUntil(caches.open(VERSION).then(cache => cache.add(OFFLINE))
    .then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
      .filter(key => key.startsWith("padiki-offline-shell-") && key !== VERSION)
      .map(key => caches.delete(key))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET" || req.mode !== "navigate") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (/^\/(admin|ops|collector|commission|viewing|payments|checkout|cart|order|account|art-preview|media|wp-content|static|sw\.js)(\/|\b)/.test(url.pathname)) return;
  event.respondWith(fetch(req).catch(() =>
      caches.match(OFFLINE).then(result => result || Response.error())
  ));
});
"""

def service_worker(request):
    response=HttpResponse(WORKER,content_type="text/javascript; charset=utf-8")
    response["Cache-Control"]="no-cache, no-store, must-revalidate"
    response["Service-Worker-Allowed"]="/"
    return response

def offline(request):
    response=render(request,"gallery/offline.html")
    response["Cache-Control"]="public, max-age=300"
    return response
