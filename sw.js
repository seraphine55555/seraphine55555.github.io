/*
 * 門戶 Service Worker（2026-12-26）
 *
 * 目的：門戶自己都可以「加入主畫面」＋離線開返 app 清單同連結。
 * 門戶 SW 嘅 scope 係站根，會覆蓋子 app 路徑（/reading/、/dictalab/ …），
 * 所以呢度嘅 fetch handler **只會**處理門戶 shell 清單，其餘一律 passthrough：
 *   - 導航：只處理門戶根路徑（./ 或 index.html），network-first，失敗先用 cache；
 *     子 app 導航唔 respondWith，交返瀏覽器／子 app 自己嘅 SW。
 *   - 靜態檔：只處理 PRECACHE 入面嘅門戶檔案，cache-first。
 *   - 其他同源路徑（子 app、parent、privacy、shots…）同跨源請求：唔攔截、唔寫入門戶 cache。
 *
 * 版本化 CACHE：加／改 precache 清單時要升版本（hub-shell-vN），
 * activate 會清走舊嘅 hub- 前綴 cache，但唔會郁子 app 嘅 cache（reading-v4 等）。
 * 2026-12-26 card 4：v1 → v2，加入 backup.js（備份／匯入 UI 都係門戶 shell）。
 */
const CACHE = 'hub-shell-v2';

const PRECACHE = [
  './',
  'index.html',
  'hub.css',
  'social.config.js',
  'social.js',
  'progress.js',
  'backup.js',
  'apps.json',
  'manifest.webmanifest',
  'icons/hub-192.png',
  'icons/hub-512.png',
  'icons/dictalab.png',
  'icons/mathslab.png',
  'icons/reading.png',
  'icons/sentence.png',
  'icons/wordlab.png',
];

const SCOPE = self.registration.scope;
const INDEX_URL = new URL('index.html', SCOPE).href;
const ROOT_URL = new URL('./', SCOPE).href;
const SHELL_PATHS = new Set(PRECACHE.map((path) => new URL(path, SCOPE).pathname));
const PORTAL_PATHS = new Set([new URL('./', SCOPE).pathname, new URL('index.html', SCOPE).pathname]);

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith('hub-') && key !== CACHE)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

async function networkFirstNavigation(req) {
  try {
    const res = await fetch(req);
    if (res && res.ok) {
      const cache = await caches.open(CACHE);
      await Promise.all([
        cache.put(INDEX_URL, res.clone()),
        cache.put(ROOT_URL, res.clone()),
      ]);
    }
    return res;
  } catch (err) {
    const cache = await caches.open(CACHE);
    const hit = (await cache.match(INDEX_URL)) || (await cache.match(ROOT_URL));
    if (hit) return hit;
    throw err;
  }
}

async function cacheFirst(req) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res && res.ok) {
    await cache.put(req, res.clone());
  }
  return res;
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate') {
    if (!PORTAL_PATHS.has(url.pathname)) return;
    event.respondWith(networkFirstNavigation(req));
    return;
  }

  if (!SHELL_PATHS.has(url.pathname)) return;
  event.respondWith(cacheFirst(req));
});
