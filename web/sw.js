// Service worker: later visits start from cache, and the app works offline.
// Assets with a version in their URL (Pyodide, verovio, the wheels) are taken from the cache first and
// kept across releases while config.json still names them; the app's own files are fetched first and
// fall back to the cache when offline.
'use strict';
const ASSETS = 'ungrave-assets';
const APP = 'ungrave-app';

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', event => event.waitUntil((async () => {
  await self.clients.claim();
  // forget the assets the current release no longer uses
  try {
    const config = await (await fetch('config.json', {cache: 'no-store'})).json();
    const keep = [config.pyodide, config.verovio, config.pymupdf, ...config.wheels].map(u => new URL(u, self.registration.scope).href);
    const cache = await caches.open(ASSETS);
    for (const request of await cache.keys())
      if (!keep.some(k => request.url === k || (k.endsWith('/') && request.url.startsWith(k)))) await cache.delete(request);
  } catch (e) { /* offline: keep everything */ }
})()));

function versioned(url) {
  return url.origin !== self.location.origin || url.pathname.includes('/wheels/');
}

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.protocol !== 'https:' && !['localhost', '127.0.0.1'].includes(url.hostname)) return;
  if (versioned(url)) {
    event.respondWith((async () => {
      const cache = await caches.open(ASSETS);
      const hit = await cache.match(request);
      if (hit) return hit;
      const response = await fetch(request);
      if (response.ok && response.type !== 'opaque') cache.put(request, response.clone());
      return response;
    })());
  } else {
    event.respondWith((async () => {
      const cache = await caches.open(APP);
      try {
        const response = await fetch(request, {cache: 'no-cache'});
        if (response.ok) cache.put(request, response.clone());
        return response;
      } catch (e) {
        const hit = await cache.match(request, {ignoreSearch: true});
        if (hit) return hit;
        throw e;
      }
    })());
  }
});
