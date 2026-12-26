/* 車遊香港 — app.js
   純前端靜態地圖遊戲：OSM 地圖磚 + Leaflet，官方開放數據（spots.json），
   打卡進度存 localStorage，離線由 sw.js 提供 app shell / 地圖磚快取。 */
(() => {
  'use strict';

  const VERSION = '0.1.0';
  const STORE_KEY = 'cartrip.progress.v1';
  const HK_BOUNDS = [[22.14, 113.82], [22.58, 114.47]];
  const HKO_RHR = 'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=rhrread&lang=tc';
  const HKO_WARNSUM = 'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=warnsum&lang=tc';
  const HKO_WARNINFO = 'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=warningInfo&lang=tc';
  const TD_VACANCY = 'https://resource.data.one.gov.hk/td/carpark/vacancy_all.json';

  const CATS = {
    camp: { label: '露營', emoji: '⛺' },
    bbq: { label: '燒烤', emoji: '🔥' },
    fishing: { label: '釣魚', emoji: '🎣' },
    beach: { label: '沙灘', emoji: '🏖️' },
  };
  const CAT_ORDER = ['camp', 'bbq', 'fishing', 'beach'];
  const TYPE_LABEL = { P: '私家車／客貨車', M: '電單車', L: '輕型貨車', H: '重型貨車', C: '旅遊巴／巴士', T: '貨櫃車', B: '小型巴士' };

  const BADGES = [
    { id: 'first', icon: '🚗', name: '首次出發', desc: '完成第一次打卡', goal: 1, cur: st => Math.min(st.total, 1) },
    { id: 'camp1', icon: '⛺', name: '露營新手', desc: '打卡 1 個營地', goal: 1, cur: st => st.byCat.camp },
    { id: 'camp5', icon: '🌲', name: '露營達人', desc: '打卡 5 個營地', goal: 5, cur: st => st.byCat.camp },
    { id: 'bbq3', icon: '🍢', name: '燒烤常客', desc: '打卡 3 個燒烤場', goal: 3, cur: st => st.byCat.bbq },
    { id: 'bbq10', icon: '🍖', name: '燒烤之王', desc: '打卡 10 個燒烤場', goal: 10, cur: st => st.byCat.bbq },
    { id: 'fish1', icon: '🎣', name: '釣魚新丁', desc: '打卡 1 個釣點', goal: 1, cur: st => st.byCat.fishing },
    { id: 'fish3', icon: '🐟', name: '釣魚高手', desc: '打卡 3 個釣點', goal: 3, cur: st => st.byCat.fishing },
    { id: 'beach3', icon: '🏖️', name: '沙灘之友', desc: '打卡 3 個泳灘', goal: 3, cur: st => st.byCat.beach },
    { id: 'total10', icon: '🧭', name: '探索新星', desc: '累積 10 個打卡點', goal: 10, cur: st => st.total },
    { id: 'total25', icon: '🗺️', name: '探索達人', desc: '累積 25 個打卡點', goal: 25, cur: st => st.total },
    { id: 'total50', icon: '🚙', name: '車遊狂熱', desc: '累積 50 個打卡點', goal: 50, cur: st => st.total },
    { id: 'parks3', icon: '🌳', name: '郊野公園粉絲', desc: '喺 3 個唔同郊野公園打卡', goal: 3, cur: st => st.parks },
    { id: 'parks8', icon: '🏞️', name: '郊野公園通', desc: '喺 8 個唔同郊野公園打卡', goal: 8, cur: st => st.parks },
    { id: 'gps3', icon: '📍', name: '實地打卡', desc: 'GPS 驗證 3 個地點', goal: 3, cur: st => st.gps },
    { id: 'gps10', icon: '📡', name: '實地達人', desc: 'GPS 驗證 10 個地點', goal: 10, cur: st => st.gps },
    { id: 'allcat', icon: '🏆', name: '四項全能', desc: '露營、燒烤、釣魚、沙灘各打卡至少 1 次', goal: 4, cur: st => CAT_ORDER.filter(k => st.byCat[k] >= 1).length },
  ];

  const state = {
    spots: [], byId: {}, meta: null, basemap: null, catCounts: {},
    filter: { cat: 'all', drive: false, district: 'all' },
    filtered: [],
    progress: { v: 1, checkins: {} },
    map: null, tiles: null, markerLayer: null, markers: new Map(),
    hover: false,
    fallbackOn: false, fallbackLayer: null, tileErr: 0,
    detailId: null,
    weather: null, weatherErr: false, warnsum: [], warnInfo: null,
    vacancy: null, vacancyAt: 0, vacancyPromise: null,
    locateLayer: null,
    checkinBusy: false,
  };

  const els = {};
  let sheetObserver = null;

  // ---------- tiny utils ----------
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const pad2 = n => String(n).padStart(2, '0');

  function safeGet(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function safeSet(key, val) { try { localStorage.setItem(key, val); return true; } catch (e) { return false; } }
  function safeDel(key) { try { localStorage.removeItem(key); } catch (e) { /* ignore */ } }

  function loadProgress() {
    const raw = safeGet(STORE_KEY);
    if (!raw) return { v: 1, checkins: {} };
    try {
      const p = JSON.parse(raw);
      if (p && typeof p === 'object' && p.checkins && typeof p.checkins === 'object') {
        const clean = {};
        for (const id of Object.keys(p.checkins)) {
          const r = p.checkins[id];
          if (r && typeof r === 'object' && typeof r.t === 'number') clean[id] = r;
        }
        return { v: 1, checkins: clean };
      }
    } catch (e) { /* 壞資料當空 */ }
    return { v: 1, checkins: {} };
  }
  function saveProgress() { return safeSet(STORE_KEY, JSON.stringify(state.progress)); }

  function hav(lat1, lng1, lat2, lng2) {
    const R = 6371000, rad = Math.PI / 180;
    const p1 = lat1 * rad, p2 = lat2 * rad, dp = (lat2 - lat1) * rad, dl = (lng2 - lng1) * rad;
    const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
  }
  function fmtDist(m) { m = Math.round(m); return m < 1000 ? `${m} 米` : `${(m / 1000).toFixed(1)} 公里`; }
  function fmtShort(m) { return m < 1000 ? `${Math.round(m)}米` : `${(m / 1000).toFixed(1)}公里`; }
  function fmtWhen(ms) {
    try {
      const d = new Date(ms);
      return d.toLocaleString('zh-HK', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Hong_Kong' });
    } catch (e) { return String(ms); }
  }
  function fmtDateTimeStr(s) {
    if (!s) return '';
    const d = new Date(s);
    if (isNaN(d.getTime())) return String(s);
    try {
      return d.toLocaleString('zh-HK', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Hong_Kong' });
    } catch (e) { return String(s); }
  }
  function fmtHM(s) {
    if (!s) return '';
    const m = String(s).match(/(\d{1,2}):(\d{2})/);
    return m ? `${pad2(m[1])}:${m[2]}` : '';
  }
  function fetchJSON(url, opts) {
    return fetch(url, Object.assign({ cache: 'no-store' }, opts || {})).then(r => {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }

  // ---------- drive accessibility ----------
  function driveInfo(s) {
    const m = s.pk ? s.pk.m : null;
    if (m == null) return { k: 'unknown', short: '冇泊車資料', long: '未有泊車資料', walk: null };
    const walk = Math.max(1, Math.round(m * 1.35 / 75));
    if (m <= 250) return { k: 'door', short: '泊車 5 分鐘內', long: `泊車後行約 ${walk} 分鐘（最近停車場 ≤250 米）`, walk };
    if (m <= 800) return { k: 'near', short: '泊車 15 分鐘內', long: `泊車後行約 ${walk} 分鐘（最近停車場 ≤800 米）`, walk };
    if (m <= 2000) return { k: 'far', short: '泊車 40 分鐘內', long: `泊車後行約 ${walk} 分鐘（最近停車場 ≤2 公里）`, walk };
    return { k: 'transit', short: '泊車 >2 公里', long: '最近車位超過 2 公里，建議公共交通／行山', walk: null };
  }
  function srcLabel(s) {
    if (s.cat === 'camp') return '漁護署 郊野公園露營地點';
    if (s.cat === 'bbq') return s.grp === 'lcsd' ? '康文署 燒烤場' : '漁護署 郊野公園燒烤地點';
    if (s.cat === 'beach') return '康文署 泳灘';
    return 'OpenStreetMap 釣點標記（非官方）';
  }
  function grpLabel(s) {
    if (s.cat === 'camp') return '漁護署';
    if (s.cat === 'bbq') return s.grp === 'lcsd' ? '康文署' : '漁護署';
    if (s.cat === 'beach') return '康文署';
    return 'OpenStreetMap';
  }

  // ---------- stats & badges ----------
  function checkinStats() {
    const c = state.progress.checkins;
    const byCat = { camp: 0, bbq: 0, fishing: 0, beach: 0 };
    const parks = new Set();
    let total = 0, gps = 0, manual = 0;
    for (const id of Object.keys(c)) {
      const s = state.byId[id];
      if (!s) continue;
      const rec = c[id];
      total++;
      if (byCat[s.cat] != null) byCat[s.cat]++;
      if (s.p) parks.add(s.p);
      if (rec && rec.m === 'gps') gps++; else manual++;
    }
    return { total, gps, manual, byCat, parks: parks.size };
  }
  function unlockedBadges(st) { return BADGES.filter(b => b.cur(st) >= b.goal); }
  function parkList() {
    const m = new Map();
    for (const s of state.spots) {
      if (!s.p) continue;
      if (!m.has(s.p)) m.set(s.p, { name: s.p, total: 0, done: 0 });
      m.get(s.p).total++;
    }
    const c = state.progress.checkins;
    for (const s of state.spots) {
      if (s.p && c[s.id] && m.has(s.p)) m.get(s.p).done++;
    }
    return Array.from(m.values()).sort((a, b) => b.done - a.done || b.total - a.total || a.name.localeCompare(b.name, 'zh-Hant'));
  }

  // ---------- filtering ----------
  function filteredSpots() {
    const f = state.filter;
    return state.spots.filter(s => {
      if (f.cat !== 'all' && s.cat !== f.cat) return false;
      if (f.district !== 'all' && s.d !== f.district) return false;
      if (f.drive && !(s.pk && s.pk.m <= 1000)) return false;
      return true;
    });
  }

  // ---------- map ----------
  function initMap() {
    const map = L.map('map', {
      zoomControl: false, attributionControl: false, preferCanvas: true,
      minZoom: 9, maxZoom: 19,
    });
    state.map = map;
    map.createPane('base');
    map.getPane('base').style.zIndex = 250;
    map.getPane('base').style.pointerEvents = 'none';
    L.control.zoom({ position: 'topleft' }).addTo(map);
    const attr = L.control.attribution({ position: 'bottomleft', prefix: false }).addTo(map);
    state.tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, crossOrigin: true,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
    });
    state.tiles.on('tileerror', () => {
      state.tileErr++;
      if (state.tileErr >= 4) enableFallback();
    });
    state.tiles.addTo(map);
    attr.addAttribution('地點資料：漁護署、康文署、運輸署、香港天文台');
    state.markerLayer = L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 42,
      spiderfyOnMaxZoom: true,
      disableClusteringAtZoom: 16,
      zoomToBoundsOnClick: true,
      iconCreateFunction: cluster => {
        const n = cluster.getChildCount();
        const size = n < 10 ? 38 : n < 50 ? 46 : 54;
        return L.divIcon({ html: `<div class="cluster"><span>${n}</span></div>`, className: 'cluster-wrap', iconSize: [size, size] });
      },
    }).addTo(map);
    state.hover = window.matchMedia('(hover: hover)').matches;

    map.on('click', () => { /* 點地圖空白位唔做嘢住 */ });
    if (!navigator.onLine) enableFallback();
  }

  function enableFallback() {
    if (state.fallbackOn || !state.basemap || !state.map) return;
    state.fallbackOn = true;
    state.fallbackLayer = L.geoJSON(state.basemap, {
      pane: 'base',
      style: { color: '#cbbf9f', weight: 1, fillColor: '#efe7d1', fillOpacity: 1 },
      interactive: false,
    }).addTo(state.map);
    if (state.map.hasLayer(state.tiles)) state.map.removeLayer(state.tiles);
    document.getElementById('map').classList.add('map-offline');
    toast('連唔到地圖磚，已轉用離線區界底圖', 'info', 3000);
  }
  function restoreTiles() {
    if (!state.fallbackOn || !state.map) return;
    if (state.fallbackLayer) state.map.removeLayer(state.fallbackLayer);
    state.fallbackLayer = null;
    state.fallbackOn = false;
    state.tileErr = 0;
    document.getElementById('map').classList.remove('map-offline');
    state.tiles.addTo(state.map);
  }

  function mobileBottomCover() {
    return Math.min(els.sheet.offsetHeight, Math.round(window.innerHeight * 0.5));
  }

  function fitSpots(list) {
    if (!list.length || !state.map) return;
    const mobile = window.innerWidth < 960;
    if (list.length === 1) {
      centerOn(list[0].lat, list[0].lng, { minZoom: 14, bottom: mobile ? mobileBottomCover() : 0, right: mobile ? 0 : 416 });
      return;
    }
    const b = L.latLngBounds(list.map(s => [s.lat, s.lng]));
    state.map.fitBounds(b, mobile
      ? { paddingTopLeft: [16, 98], paddingBottomRight: [16, mobileBottomCover() + 24], maxZoom: 13 }
      : { paddingTopLeft: [20, 100], paddingBottomRight: [436, 24], maxZoom: 13 });
  }
  function fitHome() {
    if (!state.map) return;
    const mobile = window.innerWidth < 960;
    // 預設睇維港兩岸（市區），唔係全港——全港要 zoom 到好細先裝得落手機
    state.map.setView([22.30, 114.17], 11, { animate: false });
    if (mobile) state.map.panBy([0, Math.round(mobileBottomCover() / 2)], { animate: false });
    else state.map.panBy([208, 0], { animate: false });
  }
  function centerOn(lat, lng, opts) {
    if (!state.map) return;
    opts = opts || {};
    const map = state.map;
    const cur = map.getZoom();
    const base = (typeof cur === 'number' && isFinite(cur)) ? cur : 1;
    const z = Math.max(base, opts.minZoom || 13);
    map.setView([lat, lng], z, { animate: false });
    // Leaflet panBy(+x,+y) 會令內容向左／上移，剛好將目標移去「未被面板遮住」嘅中間
    const dx = (opts.right || 0) / 2, dy = (opts.bottom || 0) / 2;
    if (dx || dy) map.panBy([Math.round(dx), Math.round(dy)], { animate: true, duration: 0.28 });
  }

  function markerIcon(s) {
    const done = !!state.progress.checkins[s.id];
    return L.divIcon({
      className: 'pin-wrap',
      html: `<div class="pin ${s.cat}${done ? ' done' : ''}" aria-hidden="true"><span>${CATS[s.cat].emoji}</span>${done ? '<i>✓</i>' : ''}</div>`,
      iconSize: [30, 30], iconAnchor: [15, 15],
    });
  }
  function rebuildMarkers() {
    if (!state.markerLayer) return;
    state.markerLayer.clearLayers();
    state.markers.clear();
    const batch = [];
    for (const s of state.filtered) {
      const m = L.marker([s.lat, s.lng], { icon: markerIcon(s), title: s.n, alt: `${CATS[s.cat].label}：${s.n}`, riseOnHover: true });
      m.on('click', () => openDetail(s.id));
      if (state.hover) m.bindTooltip(esc(s.n), { direction: 'top', offset: [0, -16], opacity: 1, className: 'pin-tip' });
      batch.push(m);
      state.markers.set(s.id, m);
    }
    state.markerLayer.addLayers(batch);
  }

  // ---------- chips / list ----------
  function renderChips() {
    const items = [{ k: 'all', emoji: '🧭', label: '全部', n: state.spots.length }]
      .concat(CAT_ORDER.map(k => ({ k, emoji: CATS[k].emoji, label: CATS[k].label, n: state.catCounts[k] || 0 })));
    els.catChips.innerHTML = items.map(it =>
      `<button type="button" class="chip${state.filter.cat === it.k ? ' active' : ''}" data-cat="${it.k}" aria-pressed="${state.filter.cat === it.k}">${it.emoji} ${it.label}<span class="n">${it.n}</span></button>`
    ).join('');
  }
  function buildDistrictSelect() {
    const counts = {};
    for (const s of state.spots) if (s.d) counts[s.d] = (counts[s.d] || 0) + 1;
    const names = Object.keys(counts).sort((a, b) => counts[b] - counts[a] || a.localeCompare(b, 'zh-Hant'));
    els.districtSel.innerHTML = `<option value="all">全港（${state.spots.length}）</option>` +
      names.map(d => `<option value="${esc(d)}">${esc(d)}（${counts[d]}）</option>`).join('');
  }

  function renderList() {
    const list = state.filtered;
    if (!list.length) {
      els.spotList.innerHTML = `<div class="list-empty"><b>冇符合篩選嘅地點</b><br>試下揀「全部」、取消「泊車 ≤1 公里」，或者轉個地區。</div>`;
    } else {
      els.spotList.innerHTML = list.map(s => {
        const tier = driveInfo(s);
        const done = !!state.progress.checkins[s.id];
        const sub = (s.p || s.d || '香港') + ' · 泊車 ' + (s.pk ? fmtShort(s.pk.m) : '—');
        return `<button type="button" class="card${done ? ' done' : ''}${state.detailId === s.id ? ' active' : ''}" data-id="${esc(s.id)}" role="listitem">
          <span class="card-ico ${s.cat}" aria-hidden="true">${CATS[s.cat].emoji}</span>
          <span class="card-main"><span class="card-name">${esc(s.n)}</span><span class="card-sub">${esc(sub)}</span></span>
          <span class="card-meta"><span class="tag ${tier.k}" title="${esc(tier.long)}">${esc(tier.short)}</span>${done ? '<span class="done-chip">✓ 已打卡</span>' : ''}</span>
        </button>`;
      }).join('');
    }
    updateCount();
  }
  function updateCount() {
    if (!els.countText) return;
    const st = checkinStats();
    const inView = state.filtered.filter(s => state.progress.checkins[s.id]).length;
    els.countText.textContent = `顯示 ${state.filtered.length} 個地點` + (st.total ? ` · 已打卡 ${inView}` : '');
  }
  function markActiveCard() {
    $$('.card', els.spotList).forEach(c => c.classList.toggle('active', c.dataset.id === state.detailId));
  }

  function applyFilters(opts) {
    opts = opts || {};
    state.filtered = filteredSpots();
    if (state.markerLayer) rebuildMarkers();
    renderList();
    if (state.detailId && !state.filtered.some(s => s.id === state.detailId)) closeDetail();
    if (opts.fit && state.filtered.length) fitSpots(state.filtered);
  }

  // ---------- detail ----------
  function openDetail(id) {
    const s = state.byId[id];
    if (!s) return;
    state.detailId = id;
    els.detail.hidden = false;
    els.detail.innerHTML = detailHTML(s);
    bindDetailEvents(s);
    markActiveCard();
    requestAnimationFrame(() => {
      const mobile = window.innerWidth < 960;
      centerOn(s.lat, s.lng, {
        minZoom: 13,
        bottom: mobile ? Math.min(window.innerHeight * 0.72, 760) : 0,
        right: mobile ? 0 : 416,
      });
    });
    const cb = els.detail.querySelector('.detail-close');
    if (cb) cb.focus({ preventScroll: true });
  }
  function closeDetail() {
    if (!state.detailId) { els.detail.hidden = true; return; }
    state.detailId = null;
    els.detail.hidden = true;
    els.detail.innerHTML = '';
    markActiveCard();
  }
  function refreshDetail() {
    if (!state.detailId) return;
    const s = state.byId[state.detailId];
    if (!s) return;
    const sc = els.detail.querySelector('.detail-scroll');
    const top = sc ? sc.scrollTop : 0;
    els.detail.innerHTML = detailHTML(s);
    bindDetailEvents(s);
    const sc2 = els.detail.querySelector('.detail-scroll');
    if (sc2) sc2.scrollTop = top;
  }

  function detailHTML(s) {
    const cat = CATS[s.cat];
    const tier = driveInfo(s);
    const pk = s.pk;
    const rec = state.progress.checkins[s.id];
    const rows = [];
    (s.x || []).forEach(([k, v]) => rows.push(`<div class="info-row"><span class="info-k">${esc(k)}</span><span class="info-v">${esc(v)}</span></div>`));
    if (s.a) rows.push(`<div class="info-row"><span class="info-k">地址</span><span class="info-v">${esc(s.a)}</span></div>`);
    if (s.ph && /\d/.test(s.ph)) rows.push(`<div class="info-row"><span class="info-k">電話</span><span class="info-v"><a href="tel:${esc(s.ph.replace(/[^\d+]/g, ''))}">${esc(s.ph)}</a></span></div>`);
    if (s.w) rows.push(`<div class="info-row"><span class="info-k">網頁</span><span class="info-v"><a href="${esc(s.w)}" target="_blank" rel="noopener noreferrer">官方資料 ↗</a></span></div>`);
    const sites = s.sites && s.sites.length > 1
      ? `<details class="sites"><summary>場地清單（${s.sites.length} 個）</summary><ul>${s.sites.map(p => `<li>${esc(p.zh || '')}</li>`).join('')}</ul></details>`
      : '';
    const ft = s.f ? s.f.t : 0, fs = s.f ? s.f.s : 0;
    const fac = [];
    fac.push(`<span class="fac ${ft ? 'on' : ''}" title="漁護署郊野公園廁所，400 米直線範圍內">🚻 廁所 ${ft} 個 <span class="fac-n">400 米內</span></span>`);
    fac.push(`<span class="fac ${fs ? 'on' : ''}" title="漁護署郊野公園涼亭，300 米直線範圍內">⛱️ 涼亭 ${fs} 個 <span class="fac-n">300 米內</span></span>`);
    if (s.vc != null) fac.push(`<span class="fac" title="最近嘅漁護署郊野公園遊客中心（直線距離）">🏠 遊客中心 ${fmtDist(s.vc)}</span>`);
    const pkLine = pk
      ? `最近停車場：${pk.n ? esc(pk.n) : '未命名停車場'} · 直線 ${fmtDist(pk.m)}${pk.s === 'td' ? '（運輸署停車場）' : ''}`
      : '附近未有停車場資料';
    const walkLine = tier.walk != null ? `步行約 ${tier.walk} 分鐘（估算：直線 ×1.35 ÷ 75 米／分鐘，未計實際山路）` : '';
    const checked = rec ? `<div class="checked-box">✓ 已打卡：${esc(fmtWhen(rec.t))} · ${rec.m === 'gps' ? 'GPS 實地驗證' : '手動打卡（未經 GPS 驗證）'}</div>` : '';
    const tdBlock = s.td
      ? `<div class="live-park" id="livePark"><div class="lp-head"><span>🅿️ 即時車位</span><span class="lp-name">${esc(s.td.n)}</span><span class="lp-dist">${fmtDist(s.td.d)}</span></div><div class="lp-body" id="lpBody"><span class="lp-err">查緊運輸署即時空位…</span></div></div>`
      : '';
    const dir = `https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lng}`;
    const btn = rec
      ? `<button class="btn primary done" id="checkinBtn" type="button">✓ 已打卡 · 睇收集</button>`
      : `<button class="btn primary" id="checkinBtn" type="button">📍 我到咗 · 打卡</button>`;
    return `<div class="detail-inner">
      <div class="detail-head">
        <div class="detail-badges">
          <span class="cat-badge ${s.cat}">${cat.emoji} ${cat.label}</span>
          <span class="grp-badge">${grpLabel(s)}</span>
          ${s.d ? `<span class="grp-badge">${esc(s.d)}</span>` : ''}
        </div>
        <button class="icon-btn detail-close" type="button" aria-label="閂返詳情">✕</button>
      </div>
      <h2 id="detailTitle">${esc(s.n)}</h2>
      ${s.ne ? `<p class="detail-en">${esc(s.ne)}</p>` : ''}
      <p class="detail-sub">${esc(s.p || s.d || '香港')}</p>
      <div class="detail-scroll">
        <div class="drive-card tier-${tier.k}">
          <div class="drive-big">🚗 ${esc(tier.long)}</div>
          <div class="drive-line">${pkLine}</div>
          ${walkLine ? `<div class="drive-hint">${walkLine}</div>` : ''}
        </div>
        ${tdBlock}
        <div class="fac-row">${fac.join('')}</div>
        ${rows.join('')}
        ${sites}
        ${checked}
        <div class="detail-actions">${btn}<a class="btn ghost" href="${dir}" target="_blank" rel="noopener noreferrer">🧭 帶我去</a></div>
        <p class="hint">打卡會用你部機嘅定位核對（約 300 米內）；定位唔到可以手動打卡，會標明「手動」，唔計 GPS 驗證。記錄只存喺呢部機，唔會上傳。</p>
        <p class="detail-foot">資料：${esc(srcLabel(s))}。只供參考，出發前請查官方最新公告同現場資料。</p>
      </div>
    </div>`;
  }
  function bindDetailEvents(s) {
    const close = els.detail.querySelector('.detail-close');
    if (close) close.addEventListener('click', closeDetail);
    const ci = els.detail.querySelector('#checkinBtn');
    if (ci) ci.addEventListener('click', () => {
      if (state.progress.checkins[s.id]) openCollect();
      else startCheckin(s, ci);
    });
    if (s.td) fillVacancy(s);
  }

  // ---------- check-in ----------
  function startCheckin(spot, btn) {
    if (state.checkinBusy) return;
    state.checkinBusy = true;
    btn.disabled = true;
    btn.textContent = '📡 定位中…';
    const restore = () => {
      state.checkinBusy = false;
      if (btn.isConnected) { btn.disabled = false; btn.textContent = '📍 我到咗 · 打卡'; }
    };
    if (!('geolocation' in navigator)) { restore(); askManual(spot, '呢個瀏覽器唔支援定位'); return; }
    navigator.geolocation.getCurrentPosition(pos => {
      const la = pos.coords.latitude, lo = pos.coords.longitude;
      const acc = pos.coords.accuracy || 0;
      const d = hav(la, lo, spot.lat, spot.lng);
      const tol = Math.min(800, Math.max(350, acc));
      if (d <= tol) {
        state.checkinBusy = false;
        doCheckIn(spot, { m: 'gps', lat: +la.toFixed(6), lng: +lo.toFixed(6), acc: Math.round(acc), dist: Math.round(d) });
      } else {
        restore();
        showModal({
          title: '仲未去到呢度',
          body: `<p>你而家距離「${esc(spot.n)}」約 <b>${fmtDist(d)}</b>（直線，定位誤差約 ±${Math.round(acc)} 米）。去到再打卡啦！</p>`,
          actions: [{ label: '知道', primary: true, onClick: closeModal }],
        });
      }
    }, err => {
      const reason = err && err.code === 1 ? '你未允許定位權限' : err && err.code === 2 ? '暫時定位唔到' : '定位逾時';
      restore();
      askManual(spot, reason);
    }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
  }
  function askManual(spot, reason) {
    showModal({
      title: '定位唔到',
      body: `<p>${esc(reason)}。如果你真係已經去到「${esc(spot.n)}」，可以手動打卡——會標明「手動」，唔計 GPS 實地驗證。</p>`,
      actions: [
        { label: '取消', onClick: closeModal },
        { label: '手動打卡', primary: true, onClick: () => { closeModal(); doCheckIn(spot, { m: 'manual' }); } },
      ],
    });
  }
  function doCheckIn(spot, rec) {
    const before = checkinStats();
    const prev = unlockedBadges(before).map(b => b.id);
    state.progress.checkins[spot.id] = {
      t: Date.now(), m: rec.m === 'gps' ? 'gps' : 'manual',
      lat: rec.lat != null ? rec.lat : null, lng: rec.lng != null ? rec.lng : null, acc: rec.acc != null ? rec.acc : null,
    };
    if (!saveProgress()) toast('⚠️ 儲存唔到進度（瀏覽器可能禁咗本機儲存）', 'info', 3200);
    const after = checkinStats();
    const newly = unlockedBadges(after).filter(b => !prev.includes(b.id));
    updateProgressPill();
    applyFilters({ fit: false });
    refreshDetail();
    if (newly.length) toast(`🎉 解鎖徽章：${newly.map(b => b.name).join('、')}`, 'gold', 4200);
    toast(`✅ 已喺「${spot.n}」打卡${rec.m === 'gps' ? '（GPS 實地驗證）' : '（手動）'}！`, '', 3000);
    if (navigator.vibrate) { try { navigator.vibrate(50); } catch (e) { /* ignore */ } }
  }
  function updateProgressPill() {
    const st = checkinStats();
    els.progressCount.textContent = String(st.total);
    els.progressTotal.textContent = '/' + state.spots.length;
    els.progressBtn.setAttribute('aria-label', `我的收集：已打卡 ${st.total} / ${state.spots.length}，解鎖 ${unlockedBadges(st).length} 個徽章`);
  }

  // ---------- live parking vacancy ----------
  function getVacancy() {
    const now = Date.now();
    if (state.vacancy && now - state.vacancyAt < 120000) return Promise.resolve(state.vacancy);
    if (state.vacancyPromise) return state.vacancyPromise;
    state.vacancyPromise = fetchJSON(TD_VACANCY).then(j => {
      const map = new Map();
      for (const cp of (j.car_park || [])) if (cp && cp.park_id) map.set(cp.park_id, cp);
      state.vacancy = map;
      state.vacancyAt = Date.now();
      return map;
    }).finally(() => { state.vacancyPromise = null; });
    return state.vacancyPromise;
  }
  function vacText(sc) {
    if (!sc) return '未有資料';
    if (sc.vacancy_type === 'C') return '已關閉';
    if (sc.vacancy_type === 'B') return '有位（唔提供數目）';
    if (sc.vacancy_type === 'A') {
      const v = Number(sc.vacancy);
      if (!isFinite(v)) return '未有資料';
      if (v < 0) return '經營者未有提供';
      if (v === 0) return '滿咗';
      return `${v} 個空位`;
    }
    return '未有資料';
  }
  function vacancyHTML(cp) {
    if (!cp) return `<span class="lp-err">呢個停車場暫時冇運輸署即時空位資料。</span>`;
    const hourly = [];
    for (const vt of (cp.vehicle_type || [])) {
      for (const sc of (vt.service_category || [])) {
        if (sc.category !== 'HOURLY') continue;
        hourly.push({ type: vt.type, sc });
      }
    }
    if (!hourly.length) return `<span class="lp-err">呢個停車場暫時只有月租／日租資料。</span>`;
    const main = hourly.find(x => x.type === 'P') || hourly[0];
    const text = vacText(main.sc);
    const cls = text === '滿咗' ? 'full' : (text === '未有資料' || text.startsWith('經營者') ? 'none' : '');
    const time = fmtHM(main.sc.lastupdate);
    const others = hourly.filter(x => x !== main && Number.isFinite(Number(x.sc.vacancy)) && (x.sc.vacancy_type === 'A' || x.sc.vacancy_type === 'B'))
      .map(x => `${TYPE_LABEL[x.type] || x.type}：${vacText(x.sc)}`);
    return `<div class="lp-vac ${cls}">${esc(TYPE_LABEL[main.type] || main.type)}時租：${esc(text)}</div>` +
      (others.length ? `<div class="lp-other">${esc(others.join(' · '))}</div>` : '') +
      `<div class="lp-src">運輸署實時數據（參與停車場）${time ? ' · 更新 ' + esc(time) : ''}</div>`;
  }
  function fillVacancy(spot) {
    const el = document.getElementById('lpBody');
    if (!el) return;
    el.innerHTML = '<span class="lp-err">查緊運輸署即時空位…</span>';
    getVacancy().then(map => {
      const cur = document.getElementById('lpBody');
      if (!cur || state.detailId !== spot.id) return;
      cur.innerHTML = vacancyHTML(map.get(spot.td.i));
    }).catch(() => {
      const cur = document.getElementById('lpBody');
      if (cur && state.detailId === spot.id) cur.innerHTML = '<span class="lp-err">即時車位暫時攞唔到（可能離線）。</span>';
    });
  }

  // ---------- weather ----------
  function initWeather() {
    Promise.all([
      fetchJSON(HKO_RHR),
      fetchJSON(HKO_WARNSUM).catch(() => ({})),
    ]).then(([rhr, warn]) => {
      const temps = (rhr.temperature && rhr.temperature.data) || [];
      const t = temps.find(x => x.place === '香港天文台') || temps[0] || null;
      const hum = ((rhr.humidity && rhr.humidity.data) || [])[0] || null;
      state.weather = {
        temp: t ? Number(t.value) : null, place: t ? t.place : '',
        humidity: hum ? Number(hum.value) : null, time: rhr.updateTime || null,
      };
      state.warnsum = Object.values(warn || {}).filter(w => w && w.name && w.actionCode);
      renderWeatherPill();
    }).catch(() => {
      state.weatherErr = true;
      els.weatherBtn.textContent = '🌤 天氣';
      els.weatherBtn.setAttribute('aria-label', '香港天氣（暫時未能更新）');
    });
  }
  function renderWeatherPill() {
    const w = state.weather;
    if (!w) return;
    const n = state.warnsum.length;
    const tv = Number(w.temp);
    const tempTxt = isFinite(tv) ? `🌡️ ${Math.round(tv)}°C` : '🌤 天氣';
    els.weatherBtn.innerHTML = `${tempTxt}${n ? '<span class="w-dot" aria-hidden="true"></span>' : ''}`;
    els.weatherBtn.setAttribute('aria-label', `香港天氣：${isFinite(tv) ? Math.round(tv) + ' 度' : '未知'}${n ? '，生效警告：' + state.warnsum.map(x => x.name).join('、') : '，冇生效警告'}`);
  }
  function showWeather() {
    const w = state.weather;
    let body = '';
    if (w) {
      const tv = Number(w.temp);
      body += `<p class="w-temp">${isFinite(tv) ? '🌡️ ' + Math.round(tv) + '°C' : ''}${w.humidity != null && isFinite(Number(w.humidity)) ? `<span>相對濕度 ${Math.round(Number(w.humidity))}%</span>` : ''}</p>`;
      body += `<p class="w-time">香港天文台${w.time ? ' 更新：' + esc(fmtDateTimeStr(w.time)) : ''}</p>`;
      body += `<div id="warnBox">${state.warnsum.length ? '<p>載入警告詳情中…</p>' : '<p class="warn-ok">✅ 現時冇生效嘅天氣警告。</p>'}</div>`;
    } else {
      body += `<p>天氣資料暫時攞唔到（可能離線）。未能連接香港天文台，暫時唔知有冇生效警告，請以天文台最新公布為準。</p>`;
    }
    showModal({ title: '香港天氣', body, actions: [{ label: '閂返', primary: true, onClick: closeModal }] });
    if (!w || !state.warnsum.length) return;
    const putDetails = () => {
      const box = document.getElementById('warnBox');
      if (!box) return;
      const byCode = {};
      ((state.warnInfo && state.warnInfo.details) || []).forEach(d => { byCode[d.warningStatementCode] = d; });
      const items = state.warnsum.map(warn => {
        const d = byCode[warn.code] || byCode[String(warn.code || '').replace(/R$/, '')] || null;
        const paras = d && d.contents ? d.contents.map(p => `<p>${esc(p)}</p>`).join('') : '';
        return `<div class="warn"><b>⚠️ ${esc(warn.name)}${warn.type ? '（' + esc(warn.type) + '）' : ''}</b>${paras}</div>`;
      }).join('');
      box.innerHTML = items + (state.warnInfo ? '' : '<p class="lp-err">詳細內容暫時攞唔到。</p>');
    };
    if (state.warnInfo) { putDetails(); return; }
    fetchJSON(HKO_WARNINFO).then(j => { state.warnInfo = j; putDetails(); }).catch(() => {
      const box = document.getElementById('warnBox');
      if (box) box.innerHTML = state.warnsum.map(w => `<div class="warn"><b>⚠️ ${esc(w.name)}${w.type ? '（' + esc(w.type) + '）' : ''}</b></div>`).join('') + '<p class="lp-err">詳細內容暫時攞唔到。</p>';
    });
  }

  // ---------- collect page ----------
  function collectHTML() {
    const st = checkinStats();
    const total = state.spots.length;
    const pct = total ? Math.round(st.total / total * 100) : 0;
    const un = unlockedBadges(st);
    const cats = CAT_ORDER.map(k => {
      const tot = state.catCounts[k] || 0, n = st.byCat[k] || 0;
      const p = tot ? Math.round(n / tot * 100) : 0;
      return `<div class="cat-bar-row"><span class="cb-ico" aria-hidden="true">${CATS[k].emoji}</span><span class="cb-name">${CATS[k].label}</span><div class="cb-bar"><i style="width:${p}%"></i></div><b class="cb-n">${n}/${tot}</b></div>`;
    }).join('');
    const badges = BADGES.map(b => {
      const cur = Math.min(b.cur(st), b.goal), ok = cur >= b.goal;
      return `<div class="badge ${ok ? 'unlocked' : 'locked'}"><div class="b-ico" aria-hidden="true">${b.icon}</div><div class="b-name">${esc(b.name)}</div><div class="b-desc">${esc(b.desc)}</div><div class="b-prog">${ok ? '✓ 已解鎖' : `${cur} / ${b.goal}`}</div></div>`;
    }).join('');
    const parks = parkList().map(p => `<span class="stamp ${p.done ? 'on' : ''}">${p.done ? '✓ ' : ''}${esc(p.name)}<b>${p.done}/${p.total}</b></span>`).join('');
    const entries = Object.entries(state.progress.checkins).filter(([id]) => !!state.byId[id]).sort((a, b) => b[1].t - a[1].t).slice(0, 40);
    const logs = entries.length
      ? `<ul class="log">${entries.map(([id, rec]) => {
          const s = state.byId[id];
          return `<li><button type="button" class="log-btn" data-id="${esc(id)}"><span class="log-ico" aria-hidden="true">${CATS[s.cat].emoji}</span><span class="log-main"><b>${esc(s.n)}</b><span>${esc(fmtWhen(rec.t))} · ${rec.m === 'gps' ? 'GPS 實地驗證' : '手動打卡'}</span></span><span class="log-arrow" aria-hidden="true">›</span></button></li>`;
        }).join('')}</ul>`
      : `<div class="empty-collect">仲未打卡！<br>去地圖揀個地方，去到撳「📍 我到咗 · 打卡」啦。</div>`;
    const standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone;
    const installTip = standalone ? '' : `<div class="install-tip"><span aria-hidden="true">📲</span><div><b>加到主畫面：</b>用瀏覽器嘅分享／選單揀「加至主畫面」，就可以好似 App 咁由圖示開，並且離線用返已載入嘅地圖。</div></div>`;
    const meta = state.meta || { sources: [], notes: [] };
    const sources = (meta.sources || []).map(x => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.name)}</a> — ${esc(x.licence || '')}</li>`).join('');
    const notes = (meta.notes || []).map(n => `<li>${esc(n)}</li>`).join('');
    const dropped = (meta.dropped || []).map(d => `<li>${esc(d.name)}（${esc(d.source)}）：${esc(d.reason)}</li>`).join('');
    const about = `<div class="about">
      <h4>資料來源</h4>
      <ul class="src-list">${sources}</ul>
      <h4>數據說明</h4>
      <ul>${notes}</ul>
      ${dropped ? `<h4>已剔除資料</h4><ul>${dropped}</ul>` : ''}
      <p>本程式非官方，唔代表漁護署、康文署、運輸署或香港天文台。資料建置：${esc(meta.builtAt || '—')} · 版本 v${VERSION}。</p>
    </div>`;
    return `<div class="page-inner">
      <div class="page-head">
        <button class="icon-btn" id="collectBack" type="button" aria-label="返去地圖">←</button>
        <h2>我的收集</h2>
        <span class="grp-badge">v${VERSION}</span>
      </div>
      <div class="hero">
        <div class="big-num">${st.total}<small>/ ${total} 個地點</small></div>
        <div class="sub">解鎖 ${un.length} / ${BADGES.length} 個徽章 · GPS 實地驗證 ${st.gps} 次${st.manual ? ` · 手動 ${st.manual} 次` : ''}</div>
        <div class="hero-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${st.total}" aria-label="打卡進度"><i style="width:${pct}%"></i></div>
      </div>
      <div class="cat-bars">${cats}</div>
      ${installTip}
      <h3 class="sec">徽章 <span>${un.length} / ${BADGES.length}</span></h3>
      <div class="badge-grid">${badges}</div>
      <h3 class="sec">郊野公園印章 <span>${parkList().filter(p => p.done).length} / ${parkList().length}</span></h3>
      <div class="stamps">${parks || '<span class="stamp">冇郊野公園資料</span>'}</div>
      <h3 class="sec">最近打卡 <span>${st.total ? st.total + ' 次' : ''}</span></h3>
      ${logs}
      <h3 class="sec">關於</h3>
      ${about}
      <button class="reset-link" id="resetBtn" type="button">清空所有打卡記錄</button>
    </div>`;
  }
  function renderCollect() {
    els.collectPage.innerHTML = collectHTML();
    const back = $('#collectBack', els.collectPage);
    if (back) back.addEventListener('click', closeCollect);
    const reset = $('#resetBtn', els.collectPage);
    if (reset) reset.addEventListener('click', askReset);
    $$('.log-btn', els.collectPage).forEach(b => b.addEventListener('click', () => {
      closeCollect();
      openDetail(b.dataset.id);
    }));
  }
  function openCollect() {
    els.toastWrap.innerHTML = '';
    renderCollect();
    els.collectPage.hidden = false;
    els.collectPage.scrollTop = 0;
    const back = $('#collectBack', els.collectPage);
    if (back) back.focus({ preventScroll: true });
  }
  function closeCollect() {
    els.collectPage.hidden = true;
    if (state.detailId) refreshDetail();
    else if (els.progressBtn) els.progressBtn.focus({ preventScroll: true });
  }
  function askReset() {
    showModal({
      title: '清空打卡記錄？',
      body: '<p>所有已儲存嘅打卡同徽章進度會刪走，無法復原。</p>',
      actions: [
        { label: '取消', primary: true, onClick: closeModal },
        { label: '清空', danger: true, onClick: () => { closeModal(); resetProgress(); } },
      ],
    });
  }
  function resetProgress() {
    state.progress = { v: 1, checkins: {} };
    safeDel(STORE_KEY);
    updateProgressPill();
    applyFilters({ fit: false });
    refreshDetail();
    renderCollect();
    toast('已清空打卡記錄', 'info');
  }

  // ---------- modal / toast ----------
  function showModal(opts) {
    const actions = opts.actions || [{ label: '閂返', primary: true, onClick: closeModal }];
    els.modal.hidden = false;
    els.modal.innerHTML = `<div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
      <h3 id="modalTitle">${esc(opts.title || '')}</h3>
      <div class="modal-body">${opts.body || ''}</div>
      <div class="modal-actions">${actions.map((a, i) => `<button type="button" class="btn ${a.primary ? 'primary' : a.danger ? 'danger' : 'ghost'}" data-i="${i}">${esc(a.label)}</button>`).join('')}</div>
    </div>`;
    $$('[data-i]', els.modal).forEach(b => b.addEventListener('click', () => actions[Number(b.dataset.i)].onClick()));
    const f = els.modal.querySelector('.btn.primary') || els.modal.querySelector('button');
    if (f) f.focus({ preventScroll: true });
  }
  function closeModal() { els.modal.hidden = true; els.modal.innerHTML = ''; }

  function toast(msg, cls, ms) {
    const el = document.createElement('div');
    el.className = 'toast' + (cls ? ' ' + cls : '');
    el.textContent = msg;
    els.toastWrap.appendChild(el);
    while (els.toastWrap.children.length > 2) els.toastWrap.firstChild.remove();
    setTimeout(() => {
      el.style.transition = 'opacity .3s';
      el.style.opacity = '0';
      setTimeout(() => el.remove(), 320);
    }, ms || 2600);
  }

  // ---------- locate me ----------
  function locateMe() {
    if (!('geolocation' in navigator)) { toast('呢個瀏覽器唔支援定位', 'info'); return; }
    els.locateBtn.disabled = true;
    navigator.geolocation.getCurrentPosition(pos => {
      els.locateBtn.disabled = false;
      const la = pos.coords.latitude, lo = pos.coords.longitude, acc = pos.coords.accuracy || 0;
      if (state.locateLayer) state.locateLayer.remove();
      const g = L.layerGroup();
      L.circle([la, lo], { radius: Math.min(Math.max(acc, 30), 2000), color: '#2a6f9e', weight: 1, fillColor: '#2a6f9e', fillOpacity: 0.08, interactive: false }).addTo(g);
      L.marker([la, lo], {
        icon: L.divIcon({ className: '', html: '<div class="you-dot"></div>', iconSize: [16, 16], iconAnchor: [8, 8] }),
        interactive: false, keyboard: false,
      }).addTo(g);
      g.addTo(state.map);
      state.locateLayer = g;
      const mobile = window.innerWidth < 960;
      centerOn(la, lo, { minZoom: 14, bottom: mobile ? (state.detailId ? Math.min(window.innerHeight * 0.72, 760) : mobileBottomCover()) : 0, right: mobile ? 0 : 416 });
      toast(`📍 你而家喺呢度（誤差約 ±${Math.round(acc)} 米）`, 'info', 2800);
    }, err => {
      els.locateBtn.disabled = false;
      toast('◎ ' + (err && err.code === 1 ? '你未允許定位權限' : '暫時定位唔到'), 'info', 2800);
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }

  // ---------- random ----------
  function randomPick() {
    const list = state.filtered.length ? state.filtered : filteredSpots();
    if (!list.length) { toast('冇符合篩選嘅地點，試下改篩選。', 'info'); return; }
    const unchecked = list.filter(s => !state.progress.checkins[s.id]);
    const pool = unchecked.length ? unchecked : list;
    const near = pool.filter(s => s.pk && s.pk.m <= 1000);
    const use = near.length ? near : pool;
    const s = use[Math.floor(Math.random() * use.length)];
    openDetail(s.id);
    toast(`🎲 今晚去「${s.n}」？要去再撳「我到咗」打卡。`, 'info', 2800);
  }

  // ---------- sheet expand ----------
  function setSheetExpanded(on) {
    state.sheetExpanded = !!on;
    els.sheet.classList.toggle('expanded', state.sheetExpanded);
    els.expandBtn.textContent = state.sheetExpanded ? '收起清單' : '展開清單';
    els.expandBtn.setAttribute('aria-expanded', String(state.sheetExpanded));
    els.sheetHandle.setAttribute('aria-label', state.sheetExpanded ? '收起清單' : '展開清單');
  }

  // ---------- events ----------
  function bindStatic() {
    els.map = document.getElementById('map');
    els.sheet = document.getElementById('sheet');
    els.sheetHandle = document.getElementById('sheetHandle');
    els.expandBtn = document.getElementById('expandBtn');
    els.countText = document.getElementById('countText');
    els.spotList = document.getElementById('spotList');
    els.catChips = document.getElementById('catChips');
    els.driveChip = document.getElementById('driveChip');
    els.districtSel = document.getElementById('districtSel');
    els.randomBtn = document.getElementById('randomBtn');
    els.detail = document.getElementById('detail');
    els.collectPage = document.getElementById('collectPage');
    els.modal = document.getElementById('modal');
    els.toastWrap = document.getElementById('toastWrap');
    els.weatherBtn = document.getElementById('weatherBtn');
    els.progressBtn = document.getElementById('progressBtn');
    els.progressCount = document.getElementById('progressCount');
    els.progressTotal = document.getElementById('progressTotal');
    els.locateBtn = document.getElementById('locateBtn');

    const toggleSheet = () => setSheetExpanded(!state.sheetExpanded);
    els.sheetHandle.addEventListener('click', toggleSheet);
    els.expandBtn.addEventListener('click', toggleSheet);

    els.catChips.addEventListener('click', e => {
      const b = e.target.closest('button[data-cat]');
      if (!b) return;
      state.filter.cat = b.dataset.cat;
      renderChips();
      applyFilters({ fit: true });
    });
    els.driveChip.addEventListener('click', () => {
      state.filter.drive = !state.filter.drive;
      els.driveChip.setAttribute('aria-pressed', String(state.filter.drive));
      applyFilters({ fit: true });
    });
    els.districtSel.addEventListener('change', () => {
      state.filter.district = els.districtSel.value;
      applyFilters({ fit: true });
    });
    els.randomBtn.addEventListener('click', randomPick);
    els.spotList.addEventListener('click', e => {
      const b = e.target.closest('.card[data-id]');
      if (b) openDetail(b.dataset.id);
    });
    els.progressBtn.addEventListener('click', openCollect);
    els.weatherBtn.addEventListener('click', showWeather);
    els.locateBtn.addEventListener('click', locateMe);
    els.modal.addEventListener('click', e => { if (e.target === els.modal) closeModal(); });

    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      if (!els.modal.hidden) { closeModal(); return; }
      if (!els.collectPage.hidden) { closeCollect(); return; }
      if (!els.detail.hidden) { closeDetail(); return; }
      if (state.sheetExpanded) setSheetExpanded(false);
    });

    window.addEventListener('online', restoreTiles);
    window.addEventListener('offline', () => { if (state.basemap) enableFallback(); });

    if ('ResizeObserver' in window) {
      sheetObserver = new ResizeObserver(() => {
        document.documentElement.style.setProperty('--sheet-h', els.sheet.offsetHeight + 'px');
      });
      sheetObserver.observe(els.sheet);
    }
    const setVar = () => document.documentElement.style.setProperty('--sheet-h', els.sheet.offsetHeight + 'px');
    setVar();
    let rt = null;
    window.addEventListener('resize', () => {
      clearTimeout(rt);
      rt = setTimeout(() => {
        if (state.map) state.map.invalidateSize();
        setVar();
      }, 120);
    });
  }

  function registerSW() {
    if (!('serviceWorker' in navigator)) return;
    if (!/^https?:$/.test(location.protocol)) return;
    const go = () => navigator.serviceWorker.register('./sw.js').catch(() => { /* 離線功能失效但 app 照用 */ });
    // 注意：init() 係 async（等完 fetch 可能已經過咗 load 事件），所以要分情況
    if (document.readyState === 'complete') go();
    else window.addEventListener('load', go, { once: true });
  }

  function showLoadError(err) {
    if (window.console) console.error('[cartrip] load failed', err);
    els.countText.textContent = '載入失敗';
    els.spotList.innerHTML = `<div class="load-error">載入地點資料失敗。<br>${esc(String(err && err.message || err))}<br>請確認用 http(s) 伺服器開（唔可以雙擊 index.html 用 file:// 開），或者檢查網絡後再試。<br><button type="button" id="retryBtn">再試一次</button></div>`;
    const b = document.getElementById('retryBtn');
    if (b) b.addEventListener('click', () => location.reload());
  }

  async function init() {
    state.progress = loadProgress();
    bindStatic();
    try {
      const [spots, basemap, meta] = await Promise.all([
        fetchJSON('./data/spots.json'), fetchJSON('./data/basemap.json'), fetchJSON('./data/meta.json'),
      ]);
      if (!Array.isArray(spots) || !spots.length) throw new Error('spots.json 係空');
      state.spots = spots;
      state.byId = {};
      state.catCounts = {};
      for (const s of spots) {
        state.byId[s.id] = s;
        state.catCounts[s.cat] = (state.catCounts[s.cat] || 0) + 1;
      }
      state.basemap = basemap;
      state.meta = meta;
      buildDistrictSelect();
      renderChips();
      initMap();
      applyFilters({ fit: false });
      fitHome();
      updateProgressPill();
      initWeather();
      registerSW();
    } catch (e) {
      showLoadError(e);
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
