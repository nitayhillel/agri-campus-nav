// Service worker: precaches the app shell and campus data; runtime-caches the
// Next.js bundles and basemap tiles the user has already loaded.
const VERSION = 'campus-nav-v11';  // v11: imagery-gated walkable ground (lawns are not crossable)
const SHELL = ['/', '/click', '/manifest.webmanifest', '/poster-northup.png', '/poster-northup-he.png', '/data/destinations.json',
  '/data/graph.json', '/data/overlay.json', '/data/walkable.json', '/data/groundcover.png',
  '/icons/icon-192.png', '/icons/icon-512.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const isTile = url.hostname.endsWith('server.arcgisonline.com') || url.hostname.endsWith('tile.openstreetmap.org') || url.hostname.endsWith('basemaps.cartocdn.com');
  const isSameOrigin = url.origin === self.location.origin;
  if (!isTile && !isSameOrigin) return;

  event.respondWith((async () => {
    const cache = await caches.open(VERSION);
    const cached = await cache.match(req);
    if (cached && !isTile) {
      // stale-while-revalidate for app assets
      fetch(req).then((res) => { if (res.ok) cache.put(req, res.clone()); }).catch(() => {});
      return cached;
    }
    if (cached) return cached;
    try {
      const res = await fetch(req);
      if (res.ok && (isTile || isSameOrigin)) cache.put(req, res.clone());
      return res;
    } catch (err) {
      if (req.mode === 'navigate') {
        const shell = await cache.match('/');
        if (shell) return shell;
      }
      return new Response('offline', { status: 503, statusText: 'offline' });
    }
  })());
});
