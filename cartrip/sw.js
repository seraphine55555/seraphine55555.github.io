/* 車遊香港 service worker
   - app shell + data：cache-first（更新時改 VERSION，舊 core cache 會喺 activate 清走）
   - OSM 地圖磚：只快取用戶睇過嘅磚，上限 450 張，唔會 bulk pre-fetch
   - 天文台 / 運輸署 API：network-only（app 本身有離線 fallback） */
const VERSION = 'cartrip-v0.6.0';
const CORE_CACHE = VERSION + '-core';
const TILE_CACHE = 'cartrip-tiles-v1';
const CORE = [
  './', './index.html', './style.css', './app.js',
  './vendor/leaflet.js', './vendor/leaflet.css',
  './vendor/leaflet.markercluster.js', './vendor/MarkerCluster.css', './vendor/MarkerCluster.Default.css',
  './manifest.webmanifest',
  './data/spots.json', './data/basemap.json', './data/meta.json',
  './data/carparks.json', './data/meters.json', './data/sensors.json',
  './data/countryparks.json', './data/trails.json', './data/sports.json', './data/cycletracks.json',
  './icons/icon-192.png', './icons/icon-512.png', './icons/icon-180.png',
];
const MAX_TILES = 450;

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CORE_CACHE).then(cache => cache.addAll(CORE)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k.startsWith('cartrip-') && k !== CORE_CACHE && k !== TILE_CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

async function trimTiles(cache) {
  const keys = await cache.keys();
  if (keys.length > MAX_TILES) {
    await Promise.all(keys.slice(0, keys.length - MAX_TILES).map(k => cache.delete(k)));
  }
}

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  if (url.origin === self.location.origin) {
    event.respondWith((async () => {
      const cache = await caches.open(CORE_CACHE);
      const cached = await cache.match(req, { ignoreSearch: true });
      if (cached) {
        // stale-while-revalidate：背景更新，唔阻回應
        fetch(req).then(res => { if (res && res.ok) cache.put(req, res.clone()); }).catch(() => {});
        return cached;
      }
      try {
        const res = await fetch(req);
        if (res && res.ok) cache.put(req, res.clone());
        return res;
      } catch (err) {
        if (req.mode === 'navigate') {
          const idx = await cache.match('./index.html');
          if (idx) return idx;
        }
        return new Response('Offline', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
      }
    })());
    return;
  }

  if (url.hostname === 'tile.openstreetmap.org') {
    event.respondWith((async () => {
      const cache = await caches.open(TILE_CACHE);
      const cached = await cache.match(req);
      if (cached) return cached;
      try {
        const res = await fetch(req);
        if (res && (res.ok || res.type === 'opaque')) {
          cache.put(req, res.clone());
          trimTiles(cache);
        }
        return res;
      } catch (err) {
        return new Response('', { status: 504 });
      }
    })());
    return;
  }
  // 其他（天文台、運輸署即時資料）：照常上網，唔快取
});
