/* Bookhoard service worker: makes the app installable, keeps the app files and covers cached
   (they load instantly and work on a flaky connection) and shows a friendly page when offline.
   Data (books, progress, settings) always comes from the server. */
const VERSION = "__VERSION__";
const STATIC = `bookhoard-static-${VERSION}`;
const COVERS = "bookhoard-covers";
const OFFLINE = "/static/offline.html";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(STATIC).then((c) => c.addAll([OFFLINE, "/static/logo-mark.png", "/static/icon-192.png"])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("bookhoard-static-") && k !== STATIC).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function cacheFirst(req, name) {
  const hit = await caches.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) (await caches.open(name)).put(req, res.clone());
  return res;
}

async function staleWhileRevalidate(req) {
  const cache = await caches.open(COVERS);
  const hit = await cache.match(req);
  const fresh = fetch(req).then((res) => { if (res.ok) cache.put(req, res.clone()); return res; }).catch(() => hit);
  return hit || fresh;
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (req.mode === "navigate") {
    e.respondWith(fetch(req).catch(() => caches.match(OFFLINE)));
    return;
  }
  if (url.pathname.startsWith("/static/") && url.searchParams.has("v")) {
    e.respondWith(cacheFirst(req, STATIC));  // versioned: never changes
    return;
  }
  if (/^\/api\/books\/\d+\/cover$/.test(url.pathname) || /^\/api\/authors\/\d+\/photo$/.test(url.pathname)) {
    e.respondWith(staleWhileRevalidate(req));
  }
});
