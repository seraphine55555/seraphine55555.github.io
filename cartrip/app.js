/* 車遊香港 — app.js
   純前端靜態地圖遊戲：OSM 地圖磚 + Leaflet，官方開放數據（spots.json），
   打卡進度存 localStorage，離線由 sw.js 提供 app shell / 地圖磚快取。 */
(() => {
  'use strict';

  const VERSION = '0.3.0';
  const STORE_KEY = 'cartrip.progress.v1';
  const HK_BOUNDS = [[22.14, 113.82], [22.58, 114.47]];
  const HKO_RHR = 'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=rhrread&lang=tc';
  const HKO_WARNSUM = 'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=warnsum&lang=tc';
  const HKO_WARNINFO = 'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=warningInfo&lang=tc';
  const TD_VACANCY = 'https://resource.data.one.gov.hk/td/carpark/vacancy_all.json';
  // 泊車：一站式停車場 API（基本資料同即時空位；CORS *）＋ 運輸署新咪錶佔用狀態 CSV（CORS *）
  const DPO_VACANCY = 'https://api.data.gov.hk/v1/carpark-info-vacancy?data=vacancy&lang=zh_TW';
  const METER_OCC = 'https://resource.data.one.gov.hk/td/psiparkingspaces/occupancystatus/occupancystatus.csv';
  const PARK_LIST_LIMIT = 60;
  const CP_VEH = [['privateCar', '私家車／客貨車'], ['LGV', '輕型貨車'], ['HGV', '重型貨車'], ['coach', '旅遊巴'], ['motorCycle', '電單車'], ['CV', '貨櫃車']];
  const METER_VT_LABEL = { A: '任何車輛（中型及重型貨車、巴士、電單車、單車除外）', G: '貨車', C: '旅遊巴' };
  const METER_OP_TEXT = {
    A: '星期一至六 08:00–24:00（星期日及公眾假期除外）',
    B: '星期一至六 08:00–20:00（星期日及公眾假期除外）',
    D: '星期一至六 08:00–24:00；星期日及公眾假期 10:00–22:00',
    E: '每日 07:00–20:00',
    F: '每日 08:00–21:00',
    G: '每日 07:00–19:00',
    H: '每日 08:00–20:00',
    J: '每日 08:00–24:00',
    N: '每日 19:00–24:00',
    P: '星期一至六 08:00–20:00（星期日不准泊車）',
    Q: '星期一至六 08:00–20:00；星期日及公眾假期 10:00–22:00',
    S: '星期一至五 08:00–17:00 不准泊車、17:00–24:00 可泊；星期六 08:00–24:00；星期日及公眾假期 10:00–22:00',
    T: '星期一至五 17:30–24:00；星期六 08:00–24:00；星期日及公眾假期 10:00–22:00',
  };
  const FAC_LABEL = { evCharger: '電動車充電', disabilities: '殘疾人士車位', unloading: '上落貨位' };
  const OSM_PK_LABEL = { surface: '露天', 'multi-storey': '多層', underground: '地庫', street_side: '路邊', lane: '巷', carports: '車棚', sheds: '棚' };
  const COMM_PARKING_LABEL = { 'multi-storey': '多層', underground: '地庫', surface: '露天', street_side: '路邊', roof_top: '天台' };
  const OSM_ACCESS_LABEL = { yes: '公眾', permissive: '容許公眾', customers: '只限顧客', private: '私人／只限住戶或職員', permit: '只限許可證／月租', no: '不開放公眾', delivery: '只限送貨' };
  const PRIVATE_ACCESS = ['private', 'no', 'permit', 'delivery'];
  const PARK_SRC_LABEL = { official: '一站式停車場 API（運輸署＋東九龍）', gpa: '政府產業署', osm: 'OpenStreetMap 社區資料', curated: '商場官網資料（建置時）', index: '官網索引（收費未核實）' };
  // 郊野公園模式：官方設施統計欄位
  const CP_FAC = [
    ['camp', '⛺', '營地'], ['bbq', '🔥', '燒烤區'], ['toilet', '🚻', '廁所'], ['shelter', '⛱️', '涼亭'],
    ['vc', '🏠', '遊客中心'], ['view', '🌅', '觀景台'], ['water', '💧', '加水站'], ['mw', '🌳', '晨運園地'],
    ['kiosk', '☕', '茶水亭'], ['tree', '🌲', '樹木研習徑牌'], ['post', '📐', '距離柱'], ['bike', '🚵', '越野單車徑'],
  ];

  const CATS = {
    camp: { label: '露營', emoji: '⛺' },
    bbq: { label: '燒烤', emoji: '🔥' },
    fishing: { label: '釣魚', emoji: '🎣' },
    beach: { label: '沙灘', emoji: '🏖️' },
  };
  const CAT_ORDER = ['camp', 'bbq', 'fishing', 'beach'];
  const SPORT_KINDS = {
    pool: { emoji: '🏊', label: '游泳池' },
    sports: { emoji: '🏋️', label: '體育館' },
    cycling: { emoji: '🚴', label: '單車徑／場' },
  };
  const SPORT_KIND_ORDER = ['pool', 'sports', 'cycling'];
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
    detailKind: null, detailId: null,
    weather: null, weatherErr: false, warnsum: [], warnInfo: null,
    vacancy: null, vacancyAt: 0, vacancyPromise: null,
    locateLayer: null,
    checkinBusy: false,
    // 泊車模式
    mode: 'explore',
    pfilter: { type: 'all', live: false, district: 'all' },
    park: {
      loaded: false, loading: null,
      carparks: [], cpById: new Map(),
      meters: [], meterById: new Map(), meterGroups: [], meterGroupsById: new Map(),
      sensors: [], sensorById: new Map(),
      counts: { carpark: 0, meter: 0, sensor: 0, all: 0 },
    },
    parkLive: { at: 0, loading: null, vac: null, meter: null, errors: {}, updatedAt: null },
    parkLayer: null,
    parkCenter: null, parkCenterLabel: '地圖中心',
    suppressCenterUntil: 0, centerTimer: null,
    sheetExpanded: false, sheetDragAt: 0,
    // 郊野公園模式
    cfilter: { type: 'all', district: 'all' },
    cp: { loaded: false, loading: null, items: [], byId: new Map(), counts: { park: 0, special: 0, all: 0 }, meta: null },
    cpLayer: null, cpPolys: null,
    cpCenter: null, cpCenterLabel: '地圖中心',
    // 搜尋（喺目前模式內篩選；清空就復原）
    squery: '',
    // 行山路線模式
    tfilter: { type: 'all', diff: 'all' },
    tr: { loaded: false, loading: null, items: [], byId: new Map(), counts: {} },
    trailLayer: null, trailPolys: null,
    trailCenter: null, trailCenterLabel: '地圖中心',
    // 運動模式（游泳池／體育館／單車徑）
    sfilter: { kind: 'all', district: 'all' },
    sport: { loaded: false, loading: null, items: [], byId: new Map(), counts: { pool: 0, sports: 0, cycling: 0, all: 0 }, meta: null },
    sportLayer: null,
    sportCenter: null, sportCenterLabel: '地圖中心',
    // 全港單車徑網絡（運輸署 Cycle Tracks；運動模式揀「單車徑」chip 時顯示）
    cyc: { loaded: false, loading: null, items: [], byId: new Map(), doc: null },
    cycleLayer: null,
    // 導航 App／出行方式選擇（v0.4.1）
    navChoice: null,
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
  function fetchText(url, opts) {
    return fetch(url, Object.assign({ cache: 'no-store' }, opts || {})).then(r => {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.text();
    });
  }

  // 香港時間字串 → epoch ms（唔靠瀏覽器本地時區）
  function hkEpoch(y, mo, d, hh, mm, ss) { return Date.UTC(y, mo - 1, d, hh, mm, ss || 0) - 8 * 3600 * 1000; }
  function parseHKDateTime(s) {
    if (!s) return null;
    let m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/);
    if (m) return hkEpoch(+m[1], +m[2], +m[3], +m[4], +m[5], +(m[6] || 0));
    m = String(s).match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*(AM|PM))?/i);
    if (m) {
      let hh = +m[4];
      const ap = (m[7] || '').toUpperCase();
      if (ap === 'PM' && hh !== 12) hh += 12;
      if (ap === 'AM' && hh === 12) hh = 0;
      return hkEpoch(+m[3], +m[1], +m[2], hh, +m[5], +(m[6] || 0));
    }
    return null;
  }
  function ageText(ms) {
    if (!ms) return '';
    const diff = Date.now() - ms;
    if (diff < 0) return '剛剛';
    const min = Math.round(diff / 60000);
    if (min < 1) return '啱啱';
    if (min < 60) return `約 ${min} 分鐘前`;
    const h = Math.round(min / 60);
    if (h < 24) return `約 ${h} 小時前`;
    const d = Math.round(h / 24);
    return `約 ${d} 日前`;
  }
  function fmtShortTime(ms) {
    if (!ms) return '';
    try {
      return new Date(ms).toLocaleString('zh-HK', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Hong_Kong' });
    } catch (e) { return ''; }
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

  // ---------- filtering / search ----------
  // 搜尋：去空白、細楷；中文查詢同欄位都一樣 normalize，避免「大帽山 郊野公園」搵唔到
  function qNorm(v) { return String(v == null ? '' : v).toLowerCase().replace(/\s+/g, ''); }
  function qNow() { return qNorm(state.squery); }
  function hitQ(parts) {
    const q = qNow();
    if (!q) return true;
    return qNorm(parts.join(' ')).includes(q);
  }
  function catWord(cat) {
    return ({ camp: '露營 營地', bbq: '燒烤 燒烤場', beach: '沙灘 泳灘', fishing: '釣魚 釣點' })[cat] || '';
  }
  function searchPlaceholder() {
    if (state.mode === 'park') return '搜尋停車場／咪錶區／街道…';
    if (state.mode === 'country') return '搜尋郊野公園／特別地區…';
    if (state.mode === 'trail') return '搜尋路線／起點／公園…';
    if (state.mode === 'sport') return '搜尋游泳池／體育館／單車徑…';
    return '搜尋地點／地區／郊野公園…';
  }
  function syncSearchUI() {
    if (!els.searchInput) return;
    const q = state.squery;
    if (els.searchInput.value !== q) els.searchInput.value = q;
    els.searchInput.placeholder = searchPlaceholder();
    els.searchInput.setAttribute('aria-label', searchPlaceholder().replace('…', ''));
    els.searchClear.hidden = !q;
  }
  function resetFiltersForSearch() {
    if (state.mode === 'park') {
      state.pfilter.type = 'all'; state.pfilter.district = 'all'; state.pfilter.live = false;
    } else if (state.mode === 'country') {
      state.cfilter.type = 'all'; state.cfilter.district = 'all';
    } else if (state.mode === 'trail') {
      state.tfilter.type = 'all'; state.tfilter.diff = 'all';
    } else if (state.mode === 'sport') {
      state.sfilter.kind = 'all'; state.sfilter.district = 'all';
    } else {
      state.filter.cat = 'all'; state.filter.district = 'all'; state.filter.drive = false;
    }
  }
  function refreshModeView(opts) {
    opts = opts || {};
    if (state.mode === 'park') { rebuildParkMarkers(); renderParkList(); }
    else if (state.mode === 'country') { renderCpList(); }
    else if (state.mode === 'trail') { renderTrailLayer(); renderTrailList(); }
    else if (state.mode === 'sport') {
      rebuildSportMarkers(); renderSportList();
      if (state.sfilter.kind !== 'cycling' && state.cycleLayer && state.map && state.map.hasLayer(state.cycleLayer)) state.map.removeLayer(state.cycleLayer);
    }
    else { applyFilters({ fit: !!opts.fit }); }
  }
  function extSearchUrl(app, q) {
    const kw = encodeURIComponent((String(q || '').trim() + ' 停車場').trim());
    if (app === 'amap') return `https://uri.amap.com/search?keyword=${kw}&city=810000&view=map&src=cartrip-hk&callnative=1`;
    return `https://www.google.com/maps/search/?api=1&query=${kw}`;
  }
  function searchEmptyHTML(mode) {
    const q = state.squery.trim();
    const all = [['explore', '🎒 去玩'], ['park', '🅿️ 泊車'], ['country', '🌳 郊野公園'], ['trail', '🥾 行山'], ['sport', '🏊 運動']];
    const others = all.filter(x => x[0] !== mode);
    const ext = mode === 'park' ? `<div class="search-ext"><span class="search-hint">商場／屋苑停車場未必收錄，可以直接去地圖搵：</span>
      <div class="search-modes"><button type="button" class="chip" data-ext-search="google">🗺️ Google 地圖</button><button type="button" class="chip" data-ext-search="amap">🧭 高德地圖</button><a class="chip" href="https://hkfreeparking.com/" target="_blank" rel="noopener noreferrer">🅿️ HK泊車優惠</a></div></div>` : '';
    return `<div class="list-empty search-empty"><b>呢個模式搵唔到「${esc(q)}」</b><br>
      ${ext}
      <span class="search-hint">可以試下去其他模式搵：</span>
      <div class="search-modes">${others.map(([m, l]) => `<button type="button" class="chip" data-search-mode="${m}">${l}</button>`).join('')}</div>
      <div class="search-actions"><button type="button" class="chip" data-search-clear="1">✕ 清除搜尋</button></div></div>`;
  }
  function onSearchInput() {
    const val = els.searchInput.value;
    const wasEmpty = !state.squery.trim();
    state.squery = val;
    els.searchClear.hidden = !val;
    if (wasEmpty && val.trim()) {
      resetFiltersForSearch();
      if (state.mode === 'park') {
        renderChips(); buildDistrictSelect();
        els.driveChip.setAttribute('aria-pressed', 'false');
      } else if (state.mode === 'country' || state.mode === 'trail' || state.mode === 'sport') {
        renderChips(); buildDistrictSelect();
      } else {
        renderChips(); buildDistrictSelect();
        els.driveChip.setAttribute('aria-pressed', 'false');
      }
    }
    refreshModeView();
  }
  function clearSearch(opts) {
    opts = opts || {};
    state.squery = '';
    if (els.searchInput) els.searchInput.value = '';
    if (els.searchClear) els.searchClear.hidden = true;
    if (!opts.silent) refreshModeView();
  }
  function filteredSpots() {
    const f = state.filter;
    return state.spots.filter(s => {
      if (f.cat !== 'all' && s.cat !== f.cat) return false;
      if (f.district !== 'all' && s.d !== f.district) return false;
      if (f.drive && !(s.pk && s.pk.m <= 1000)) return false;
      if (!hitQ([s.n, s.ne, s.p, s.pe, s.cp, s.sa, s.a, s.d, catWord(s.cat)])) return false;
      return true;
    });
  }

  // ---------- parking mode: data / live ----------
  function meterOpText(code) {
    const k = String(code || '').replace(/^\d+/, '');
    return METER_OP_TEXT[k] || (code ? `代碼 ${code}` : '未提供');
  }

  function loadParkingData() {
    if (state.park.loaded) return Promise.resolve(state.park);
    if (state.park.loading) return state.park.loading;
    state.park.loading = Promise.all([
      fetchJSON('./data/carparks.json'), fetchJSON('./data/meters.json'), fetchJSON('./data/sensors.json'),
    ]).then(([cps, mm, sensors]) => {
      const streets = mm.streets || [], districts = mm.districts || [];
      const meters = (mm.poles || []).map(row => {
        const st = streets[row[3]] || ['', ''];
        const a = row[6] || [];
        return {
          id: String(row[0]), la: row[1], ln: row[2], si: row[3], di: row[4],
          st: st[0] || '', se: st[1] || '', d: districts[row[4]] || '',
          ids: row[5] || [], vt: a[0], lpp: a[1], op: a[2], tu: a[3], pu: a[4],
        };
      });
      // 咪錶分區：同一個（街道／路段 × 地區）group 成一個「咪錶區」，地圖同列表都只顯示區
      const gmap = new Map();
      for (const m of meters) {
        const key = m.si + '|' + m.di;
        let g = gmap.get(key);
        if (!g) {
          g = {
            id: 'mg' + m.si + '-' + m.di, si: m.si, di: m.di, st: m.st, se: m.se, d: m.d,
            la: 0, ln: 0, poles: [], ids: [], nPoles: 0, nSpaces: 0, _sla: 0, _sln: 0, _attrs: new Map(),
          };
          gmap.set(key, g);
        }
        g.poles.push(m);
        for (const sid of m.ids) g.ids.push(sid);
        g.nPoles++;
        g.nSpaces += m.ids.length;
        g._sla += m.la;
        g._sln += m.ln;
        const ak = [m.vt, m.lpp, m.op, m.tu, m.pu].join('|');
        g._attrs.set(ak, (g._attrs.get(ak) || 0) + 1);
      }
      const meterGroups = Array.from(gmap.values()).map(g => {
        g.la = g._sla / g.nPoles;
        g.ln = g._sln / g.nPoles;
        g.attrs = Array.from(g._attrs.entries()).map(([ak, n]) => {
          const [vt, lpp, op, tu, pu] = ak.split('|');
          return { vt, lpp: Number(lpp), op, tu: Number(tu), pu: Number(pu), n };
        });
        delete g._sla; delete g._sln; delete g._attrs;
        return g;
      });
      state.park.carparks = cps;
      state.park.cpById = new Map(cps.map(c => [c.id, c]));
      state.park.meters = meters;
      state.park.meterById = new Map(meters.map(m => [m.id, m]));
      state.park.meterGroups = meterGroups;
      state.park.meterGroupsById = new Map(meterGroups.map(g => [g.id, g]));
      state.park.sensors = sensors;
      state.park.sensorById = new Map(sensors.map(s => [s.id, s]));
      state.park.counts = { carpark: cps.length, meter: meterGroups.length, sensor: sensors.length, all: cps.length + meterGroups.length + sensors.length };
      state.park.loaded = true;
      return state.park;
    }).finally(() => { state.park.loading = null; });
    return state.park.loading;
  }

  function getParkLive(force) {
    const now = Date.now();
    if (!force && state.parkLive.at && now - state.parkLive.at < 120000) return Promise.resolve(state.parkLive);
    if (state.parkLive.loading) return state.parkLive.loading;
    const p = (async () => {
      const errors = {};
      try {
        const [vr, or] = await Promise.allSettled([fetchJSON(DPO_VACANCY), fetchText(METER_OCC)]);
        if (vr.status === 'fulfilled') {
          const map = new Map();
          for (const r of (vr.value.results || [])) if (r && r.park_Id != null) map.set(String(r.park_Id), r);
          state.parkLive.vac = map;
        } else { errors.vac = true; state.parkLive.vac = null; }
        if (or.status === 'fulfilled') {
          const map = new Map();
          const lines = String(or.value).split(/\r?\n/);
          for (let i = 1; i < lines.length; i++) {
            const ln = lines[i];
            if (!ln) continue;
            const parts = ln.split(',');
            if (parts.length < 4) continue;
            map.set(parts[0].trim(), { st: parts[1].trim(), occ: parts[2].trim(), t: parseHKDateTime(parts[3].trim()) });
          }
          state.parkLive.meter = map;
        } else { errors.meter = true; state.parkLive.meter = null; }
      } catch (e) { errors.failed = true; }
      state.parkLive.errors = errors;
      state.parkLive.at = Date.now();
      state.parkLive.updatedAt = Date.now();
      return state.parkLive;
    })();
    state.parkLive.loading = p;
    p.then(() => { if (state.parkLive.loading === p) state.parkLive.loading = null; });
    return p;
  }

  function isPrivateCp(cp) {
    return !!(cp && cp.src === 'osm' && PRIVATE_ACCESS.includes(String(cp.acc || '')));
  }
  function cpEntries(cp) {
    if (!state.parkLive.vac) return null;
    const r = state.parkLive.vac.get(String(cp.pid));
    if (!r) return [];
    const out = [];
    for (const [key, label] of CP_VEH) {
      const arr = r[key];
      if (!Array.isArray(arr) || !arr.length) continue;
      const e = arr.find(x => !x.category || x.category === 'HOURLY') || arr[0];
      out.push({ key, label, e });
    }
    return out;
  }
  function vacStateOf(e) {
    if (!e) return { cls: 'none', text: '未有資料', pos: false };
    const t = e.vacancy_type;
    if (t === 'A') {
      const v = Number(e.vacancy);
      if (!isFinite(v) || v < 0) return { cls: 'none', text: '經營者未有提供', pos: false };
      if (v === 0) return { cls: 'full', text: '滿咗', pos: false };
      return { cls: 'pos', text: `${v} 個空位`, pos: true, v };
    }
    if (t === 'B') return { cls: 'pos', text: '有位（唔提供數目）', pos: true };
    if (t === 'C') return { cls: 'closed', text: '已關閉', pos: false };
    return { cls: 'none', text: '未有資料', pos: false };
  }
  function cpLiveSummary(cp) {
    if (!state.parkLive.vac) return { state: 'unavailable' };
    const entries = cpEntries(cp) || [];
    if (!entries.length) return { state: 'none', entries };
    const pe = entries.find(x => x.key === 'privateCar') || entries[0];
    const pv = vacStateOf(pe.e);
    return { state: 'ok', entries, primary: Object.assign({}, pe, pv) };
  }
  function cpHasLive(cp) {
    if (!cp || cp.src === 'curated' || cp.src === 'osm' || cp.src === 'index') return false;
    const s = cpLiveSummary(cp);
    return s.state === 'ok' && s.primary.pos;
  }
  function meterLiveOfIds(ids) {
    if (!state.parkLive.meter) return { state: 'unavailable' };
    let vac = 0, occ = 0, nu = 0, missing = 0, last = 0;
    for (const id of ids) {
      const r = state.parkLive.meter.get(id);
      if (!r) { missing++; continue; }
      if (r.t && r.t > last) last = r.t;
      if (r.st === 'NU') { nu++; continue; }
      if (r.occ === 'V') vac++;
      else if (r.occ === 'O') occ++;
    }
    const total = ids.length;
    if (missing === total) return { state: 'none', total };
    return { state: 'ok', vac, occ, nu, missing, total, last };
  }
  function meterLiveInfo(pole) { return meterLiveOfIds(pole.ids); }
  function meterGroupInfo(g) { return meterLiveOfIds(g.ids); }
  function meterSpaceState(id) {
    if (!state.parkLive.meter) return null;
    const r = state.parkLive.meter.get(id);
    if (!r) return { cls: 'none', text: '未有資料' };
    if (r.st === 'NU') return { cls: 'none', text: '未能使用' };
    if (r.occ === 'V') return { cls: 'pos', text: '空' };
    if (r.occ === 'O') return { cls: 'full', text: '佔' };
    return { cls: 'none', text: '未有資料' };
  }
  function sensorOcc(occ) {
    if (occ === 'V') return { cls: 'pos', text: '空置' };
    if (occ === 'O') return { cls: 'full', text: '佔用' };
    return { cls: 'none', text: '未能使用／未有資料' };
  }
  function liveLoadingPark() { return state.parkLive.loading && !state.parkLive.at; }

  function filteredPark() {
    const out = [];
    if (!state.park.loaded) return out;
    const f = state.pfilter;
    const dOk = d => f.district === 'all' || d === f.district;
    const tOk = k => f.type === 'all' || f.type === k;
    if (tOk('carpark')) for (const cp of state.park.carparks) {
      if (!dOk(cp.d)) continue;
      if (f.live && !cpHasLive(cp)) continue;
      const extra = cp.src === 'curated'
        ? [cp.mall, cp.alias, cp.kw, cp.mc === 'user' ? '人手收集 用戶提供 商場 停車場 泊車' : '商場 官網 停車場 泊車']
        : cp.src === 'index' ? [cp.kw, cp.web, cp.community ? '網上民間資料 OpenStreetMap 社群 泊車 停車場' : cp.third ? '第三方索引 泊車 停車場' : '官網索引 泊車 停車場', ...(cp.ha ? ['房委會 泊車管理 查詢電話', cp.ha.management, cp.ha.phone] : []), ...(cp.haFramework ? ['房委會 收費框架 時租 日泊 24小時'] : [])]
        : isPrivateCp(cp) ? [OSM_ACCESS_LABEL[cp.acc] || cp.acc, '私人 月租 住戶 職員 停車場 泊車'] : ['停車場 泊車 車場'];
      if (!hitQ([cp.n, cp.ne, cp.a, cp.d, PARK_SRC_LABEL[cp.src], ...extra])) continue;
      out.push({ k: 'carpark', o: cp, la: cp.la, ln: cp.ln });
    }
    if (tOk('meter')) for (const g of state.park.meterGroups) {
      if (!dOk(g.d)) continue;
      if (f.live) { const li = meterGroupInfo(g); if (!(li.state === 'ok' && li.vac > 0)) continue; }
      if (!hitQ([g.st, g.se, g.d, '街邊咪錶 咪錶 泊車 咪錶區'])) continue;
      out.push({ k: 'meter', o: g, la: g.la, ln: g.ln });
    }
    if (tOk('sensor')) for (const s of state.park.sensors) {
      if (!dOk(s.d)) continue;
      if (f.live) continue; // 感應車位只有建置時快照，唔計入「即時有位」
      if (!hitQ([s.st, s.se, s.d, '感應車位 感應 泊車'])) continue;
      out.push({ k: 'sensor', o: s, la: s.la, ln: s.ln });
    }
    return out;
  }

  function parkDisplayName(kind, o) {
    if (kind === 'carpark') {
      if (o.n) return o.n;
      const tl = OSM_PK_LABEL[String(o.pk || o.ct || '').toLowerCase()] || '';
      return '未命名停車場' + (tl ? `（${tl}）` : '');
    }
    return o.st || '未命名路段';
  }
  function cpTag(cp) {
    if (cp.src === 'index' && cp.community) return { cls: 'community', text: '網上民間資料', title: 'OpenStreetMap 社群資料（ODbL）＋索引連結；未經官方核實、非即時' };
    if (cp.src === 'index') return cp.third
      ? { cls: 'index', text: '第三方索引', title: '只確認場名同第三方泊車資料頁連結；未找到官方頁，收費／優惠未核實，非即時' }
      : { cls: 'index', text: '官網索引', title: '只確認場名同官方泊車頁連結；收費／優惠未由官網核實，非即時' };
    if (cp.src === 'curated') return cp.mc === 'user'
      ? { cls: 'user', text: '人手收集', title: '用戶人手收集（自稱來源：官網）；未經我們獨立核實、非即時；收費以現場及官方最新公布為準' }
      : { cls: 'curated', text: '官網資料', title: '商場官網建置時資料，非即時空位；收費以商場最新公布為準' };
    if (isPrivateCp(cp)) return { cls: 'private', text: '私人／月租', title: `${OSM_ACCESS_LABEL[cp.acc] || '私人／受限'}；通常只限住戶／職員／月租用戶，未必對外開放（OSM）` };
    const s = cpLiveSummary(cp);
    if (s.state === 'unavailable') {
      if (state.parkLive.errors && state.parkLive.errors.vac) return { cls: 'none', text: '即時攞唔到', title: '即時車位資料暫時攞唔到（可能離線）' };
      return { cls: 'loading', text: '即時…', title: '載入即時車位中' };
    }
    if (s.state === 'none') return { cls: 'none', text: '冇即時資料', title: '呢個停車場冇參與即時空位，或者營運者未提供' };
    const p = s.primary;
    return { cls: p.cls, text: p.text, title: `${p.label}：${p.text}` };
  }
  function meterTag(g) {
    const li = meterGroupInfo(g);
    if (li.state === 'unavailable') {
      if (state.parkLive.errors && state.parkLive.errors.meter) return { cls: 'none', text: '攞唔到', title: '咪錶佔用狀態暫時攞唔到（可能離線）' };
      return { cls: 'loading', text: '即時…', title: '載入咪錶佔用狀態中' };
    }
    if (li.state === 'none') return { cls: 'none', text: '冇佔用資料', title: '呢個咪錶區未有運輸署佔用資料' };
    if (li.vac > 0) return { cls: 'pos', text: `空 ${li.vac}/${li.total} 格`, title: `空位 ${li.vac}，佔用 ${li.occ}` };
    if (li.occ > 0) return { cls: 'full', text: (li.total === 1 ? '已佔用' : '冇空位'), title: `佔用 ${li.occ}/${li.total}` };
    return { cls: 'none', text: '未能使用', title: '車位未能使用或未有資料' };
  }
  function sensorTag(s) {
    const st = sensorOcc(s.occ);
    return { cls: st.cls, text: st.cls === 'none' ? st.text : `${st.text}（建置時）`, title: '建置時快照；感應車位即時資料唔支援瀏覽器直接讀取' };
  }

  // ---------- parking mode: markers / list / mode switch ----------
  function clusterIcon(cluster) {
    const n = cluster.getChildCount();
    const size = n < 10 ? 38 : n < 50 ? 46 : n < 500 ? 54 : 62;
    return L.divIcon({ html: `<div class="cluster"><span>${n}</span></div>`, className: 'cluster-wrap', iconSize: [size, size] });
  }
  function initParkLayer() {
    state.parkLayer = L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 45,
      spiderfyOnMaxZoom: true,
      disableClusteringAtZoom: 17,
      zoomToBoundsOnClick: true,
      chunkedLoading: true,
      chunkDelay: 60,
      chunkInterval: 160,
      iconCreateFunction: cluster => {
        const n = cluster.getChildCount();
        const size = n < 10 ? 38 : n < 50 ? 46 : n < 500 ? 54 : 62;
        return L.divIcon({ html: `<div class="cluster pk"><span>${n}</span></div>`, className: 'cluster-wrap', iconSize: [size, size] });
      },
    });
  }
  function parkMarkerIcon(kind, o) {
    if (kind === 'carpark') {
      const cls = o.src === 'curated' ? (o.mc === 'user' ? ' user' : ' curated') : o.src === 'index' ? (o.community ? ' community' : ' index') : o.src === 'osm' ? (isPrivateCp(o) ? ' private' : ' osm') : ' official';
      return L.divIcon({ className: 'pk-wrap', html: `<div class="pkp${cls}">P</div>`, iconSize: [24, 24], iconAnchor: [12, 12] });
    }
    if (kind === 'meter') return L.divIcon({ className: 'pk-wrap', html: '<div class="pkm">⏱</div>', iconSize: [20, 20], iconAnchor: [10, 10] });
    return L.divIcon({ className: 'pk-wrap', html: '<div class="pks">📡</div>', iconSize: [20, 20], iconAnchor: [10, 10] });
  }
  function rebuildParkMarkers() {
    if (!state.parkLayer) return;
    state.parkLayer.clearLayers();
    const items = filteredPark();
    const batch = [];
    for (const p of items) {
      const title = p.k === 'meter'
        ? `${parkDisplayName(p.k, p.o)}${p.o.se && p.o.se !== p.o.st ? '（' + p.o.se + '）' : ''} · ${p.o.nPoles} 支／${p.o.nSpaces} 格`
        : parkDisplayName(p.k, p.o);
      const m = L.marker([p.la, p.ln], { icon: parkMarkerIcon(p.k, p.o), title });
      m.on('click', () => openParkDetail(p.k, p.o.id));
      if (p.k === 'carpark' && state.hover) m.bindTooltip(esc(parkDisplayName(p.k, p.o)), { direction: 'top', offset: [0, -14], opacity: 1, className: 'pin-tip' });
      batch.push(m);
    }
    state.parkLayer.addLayers(batch);
  }
  function parkCardHTML(p) {
    const k = p.k, o = p.o, dist = p.dist;
    const key = k + '|' + o.id;
    const tag = k === 'carpark' ? cpTag(o) : k === 'meter' ? meterTag(o) : sensorTag(o);
    let sub;
    if (k === 'carpark') sub = (o.d || '香港') + ' · ' + fmtShort(dist) + (o.src === 'curated' ? (o.mc === 'user' ? ' · 人手收集' : ' · 商場官網') : o.src === 'index' ? (o.community ? ' · 網上民間資料' : o.third ? ' · 第三方索引' : ' · 官網索引') : isPrivateCp(o) ? ' · 私人／月租' : o.src === 'osm' ? ' · 社區資料' : '');
    else {
      const bits = [];
      if (o.se && o.se !== o.st) bits.push(o.se);
      bits.push(o.d || '香港');
      if (k === 'meter') bits.push(`${o.nPoles} 支／${o.nSpaces} 格`);
      bits.push(fmtShort(dist));
      sub = bits.join(' · ');
    }
    const ico = k === 'carpark' ? (o.src === 'curated' ? (o.mc === 'user' ? '📝' : '🏬') : o.src === 'index' ? (o.community ? '🌐' : '🔗') : isPrivateCp(o) ? '🔒' : o.src === 'osm' ? '🅿️' : '🏢') : k === 'meter' ? '⏱️' : '📡';
    const icoCls = k === 'carpark' ? (o.src === 'curated' ? (o.mc === 'user' ? ' user' : ' curated') : o.src === 'index' ? (o.community ? ' community' : ' index') : isPrivateCp(o) ? ' private' : o.src === 'osm' ? ' osm' : '') : '';
    const active = state.detailKind === 'park' && state.detailId === key ? ' active' : '';
    return `<button type="button" class="card park-card${active}" data-park="${esc(key)}" role="listitem">
      <span class="card-ico pk-${k}${icoCls}" aria-hidden="true">${ico}</span>
      <span class="card-main"><span class="card-name">${esc(parkDisplayName(k, o))}</span><span class="card-sub">${esc(sub)}</span></span>
      <span class="card-meta"><span class="tag ${tag.cls}"${tag.title ? ` title="${esc(tag.title)}"` : ''}>${esc(tag.text)}</span></span>
    </button>`;
  }
  function renderParkList() {
    if (state.mode !== 'park' || !state.park.loaded) return;
    const all = filteredPark();
    const center = state.parkCenter || (state.map ? state.map.getCenter() : { lat: 22.3, lng: 114.17 });
    const withD = all.map(p => Object.assign({}, p, { dist: hav(center.lat, center.lng, p.la, p.ln) }));
    withD.sort((a, b) => a.dist - b.dist);
    const shown = withD.slice(0, PARK_LIST_LIMIT);
    state.parkShown = shown;
    state.parkAllCount = all.length;
    if (!shown.length) {
      const liveOn = state.pfilter.live;
      if (qNow()) {
        els.spotList.innerHTML = searchEmptyHTML('park');
      } else if (liveOn && liveLoadingPark()) {
        els.spotList.innerHTML = '<div class="list-empty">載入即時資料中…</div>';
      } else if (liveOn && state.parkLive.errors && (state.parkLive.errors.vac || state.parkLive.errors.meter) && !state.parkLive.vac && !state.parkLive.meter) {
        els.spotList.innerHTML = '<div class="list-empty"><b>即時資料暫時攞唔到</b><br>可能離線；取消「即時有位」可以睇全部泊車點。</div>';
      } else {
        els.spotList.innerHTML = '<div class="list-empty"><b>冇符合篩選嘅泊車點</b><br>試下揀「全部」、取消「即時有位」，或者轉個地區。</div>';
      }
    } else {
      els.spotList.innerHTML = shown.map(parkCardHTML).join('') +
        (all.length > PARK_LIST_LIMIT ? `<div class="list-note">只列最近 ${PARK_LIST_LIMIT} 個，按「${esc(state.parkCenterLabel || '地圖中心')}」距離排序；收窄篩選或用地圖揀更準。</div>` : '');
    }
    let txt = (all.length > PARK_LIST_LIMIT ? `最近 ${shown.length} / 共 ${all.length} 個` : `共 ${all.length} 個`) + ` · ${state.parkCenterLabel || '地圖中心'}`;
    if (liveLoadingPark()) txt += ' · 即時載入中';
    else if (state.parkLive.errors && (state.parkLive.errors.vac || state.parkLive.errors.meter) && !state.parkLive.vac && !state.parkLive.meter) txt += ' · 即時攞唔到';
    els.countText.textContent = txt;
    markActiveCard();
  }


  // ---------- country parks mode ----------
  function loadCountryData() {
    if (state.cp.loaded) return Promise.resolve(state.cp);
    if (state.cp.loading) return state.cp.loading;
    state.cp.loading = fetchJSON('./data/countryparks.json').then(js => {
      const items = js.items || [];
      state.cp.items = items;
      state.cp.byId = new Map(items.map(x => [x.id, x]));
      state.cp.counts = {
        park: items.filter(x => x.k === 'park').length,
        special: items.filter(x => x.k === 'special').length,
        all: items.length,
      };
      state.cp.meta = { builtAt: js.builtAt, officialPage: js.officialPage };
      state.cp.loaded = true;
      return state.cp;
    }).finally(() => { state.cp.loading = null; });
    return state.cp.loading;
  }
  function fmtArea(n) {
    if (typeof n !== 'number' || !isFinite(n)) return '';
    return n.toLocaleString('zh-HK', { maximumFractionDigits: 2 });
  }
  function filteredCountry() {
    const f = state.cfilter;
    return state.cp.items.filter(it =>
      (f.type === 'all' || it.k === f.type) && (f.district === 'all' || it.d === f.district) &&
      hitQ([it.n, it.ne, it.d, it.k === 'park' ? '郊野公園 公園' : '特別地區 自然護理區', it.where === 'in' ? '園內' : it.where === 'out' ? '園外' : '']));
  }
  function cpCardHTML(it) {
    const active = state.detailKind === 'cp' && state.detailId === it.id ? ' active' : '';
    const bits = [];
    if (it.k === 'special') bits.push(it.where === 'in' ? '園內特別地區' : '園外特別地區');
    if (it.d) bits.push(it.d);
    if (isFinite(it.dist)) bits.push(fmtShort(it.dist));
    return `<button type="button" class="card cp-card${active}" data-cp="${esc(it.id)}" role="listitem">
      <span class="card-ico cp ${it.k}" aria-hidden="true">${it.k === 'park' ? '🌳' : '🌿'}</span>
      <span class="card-main"><span class="card-name">${esc(it.n)}</span><span class="card-sub">${esc(bits.join(' · '))}</span></span>
      <span class="card-meta"><span class="tag cp-area">${esc(fmtArea(it.area))} 公頃</span></span>
    </button>`;
  }
  function cpNotes() {
    const notes = [];
    const noGeom = state.cp.items.filter(x => !x.geom).length;
    if (state.cfilter.type !== 'park' && noGeom) {
      notes.push(`${noGeom} 個特別地區未有 OSM 界線／位置，只會喺清單顯示官方資料。`);
    }
    notes.push('官方面積：郊野公園 43,997 公頃 ＋ 園外特別地區 845 公頃 ＝ 44,842 公頃（園內特別地區面積已計入郊野公園）。');
    return notes.map(t => `<div class="list-note">${esc(t)}</div>`).join('');
  }
  function renderCpList() {
    if (state.mode !== 'country' || !state.cp.loaded) return;
    const all = filteredCountry();
    const center = state.cpCenter || (state.map ? visibleMapCenter() : { lat: 22.3, lng: 114.17 });
    const withD = all.map(it => Object.assign({}, it, {
      dist: (it.la != null && it.ln != null) ? hav(center.lat, center.lng, it.la, it.ln) : Infinity,
    }));
    withD.sort((a, b) => (a.dist - b.dist) || a.n.localeCompare(b.n, 'zh-Hant'));
    els.spotList.innerHTML = !withD.length
      ? (qNow() ? searchEmptyHTML('country') : '<div class="list-empty"><b>冇符合篩選嘅郊野公園</b><br>試下揀「全部」或者轉個地區。</div>')
      : withD.map(cpCardHTML).join('') + cpNotes();
    els.countText.textContent = `共 ${all.length} 個 · ${state.cpCenterLabel || '地圖中心'}`;
    markActiveCard();
  }
  function cpStyle(it, active) {
    const park = it.k === 'park';
    return {
      color: park ? '#2f6b4f' : '#1f7a78',
      weight: active ? 3 : 1.6,
      opacity: active ? 1 : 0.85,
      fillColor: park ? '#4f8f6a' : '#2f9f98',
      fillOpacity: active ? 0.3 : (park ? 0.14 : 0.18),
      dashArray: park ? null : '4 4',
    };
  }
  function initCpLayer() {
    state.cpLayer = L.layerGroup();
    state.cpPolys = new Map();
    for (const it of state.cp.items) {
      if (!it.geom) continue;
      const layer = L.geoJSON(it.geom, {
        style: () => cpStyle(it, state.detailKind === 'cp' && state.detailId === it.id),
        onEachFeature: (feature, lyr) => {
          lyr.on('click', e => {
            if (e && e.originalEvent) L.DomEvent.stopPropagation(e.originalEvent);
            openCpDetail(it.id);
          });
          lyr.bindTooltip(esc(it.n), { sticky: true, direction: 'top' });
        },
      });
      state.cpLayer.addLayer(layer);
      state.cpPolys.set(it.id, layer);
    }
  }
  function highlightCp(id) {
    if (!state.cpPolys) return;
    for (const it of state.cp.items) {
      const layer = state.cpPolys.get(it.id);
      if (!layer) continue;
      const on = it.id === id;
      layer.setStyle(cpStyle(it, on));
      if (on && layer.bringToFront) layer.bringToFront();
    }
  }
  function clearCpHighlight() {
    if (!state.cpPolys) return;
    for (const it of state.cp.items) {
      const layer = state.cpPolys.get(it.id);
      if (layer) layer.setStyle(cpStyle(it, false));
    }
  }
  function cpAllBounds() {
    const b = L.latLngBounds([]);
    for (const it of state.cp.items) if (it.b) b.extend([[it.b[0], it.b[1]], [it.b[2], it.b[3]]]);
    return b;
  }
  function cpListPadding() {
    if (window.innerWidth < 960) return { tl: [16, 96], br: [16, mobileBottomCover() + 14] };
    return { tl: [16, 96], br: [416 + 24, 24] };
  }
  function cpDetailPadding() {
    if (window.innerWidth < 960) return { tl: [16, 88], br: [16, Math.min(Math.round(window.innerHeight * 0.72), 760) + 8] };
    return { tl: [16, 96], br: [416 + 24, 24] };
  }
  function fitAllCountryParks() {
    const b = cpAllBounds();
    if (!b.isValid()) return;
    const pd = cpListPadding();
    state.suppressCenterUntil = Date.now() + 650;
    state.map.fitBounds(b, { paddingTopLeft: pd.tl, paddingBottomRight: pd.br, animate: false });
  }
  function cpDetailHTML(it) {
    const badges =
      `<span class="cat-badge ${it.k === 'park' ? 'cp' : 'sa'}">${it.k === 'park' ? '🌳 郊野公園' : '🌿 特別地區'}</span>` +
      (it.d ? `<span class="grp-badge">${esc(it.d)}</span>` : '') +
      (it.k === 'special' ? `<span class="grp-badge">${it.where === 'in' ? '園內特別地區' : '園外特別地區'}</span>` : '');
    const facs = CP_FAC.filter(([k]) => it.f && it.f[k] > 0)
      .map(([k, emoji, label]) => `<span class="cp-fac">${emoji} ${esc(label)} <b>${it.f[k]}</b></span>`).join('');
    const cf = (it.closedF || []).map(x => `${esc(x[0])}（${esc(x[1])} 起，${esc(x[2] || '暫時封閉')}）`);
    const ct = (it.closedT || []).map(x => `${esc(x[0])}（${esc(x[1])} 起，${esc(x[2] || '暫時封閉')}）`);
    let warn = '';
    if (cf.length || ct.length) {
      warn = `<div class="cp-warn"><b>⚠️ 建置時封閉提示</b>` +
        (cf.length ? `<div>設施：${cf.join('；')}</div>` : '') +
        (ct.length ? `<div>路段：${ct.join('；')}</div>` : '') +
        `<span>資料係建置時嘅官方快照；出發前請查漁護署「郊野樂行」最新公告。</span></div>`;
    }
    let trails = '';
    if (it.trails && it.trails.length) {
      const rows = it.trails.map(t => {
        const [n, type, diff, km, sec] = t;
        const secTxt = sec ? `（第 ${String(sec).split(',').join('、')} 段）` : '';
        return `<li><b>${esc(n)}${esc(secTxt)}</b><span>${esc(type)}${diff ? ' · ' + esc(diff) : ''}${km ? ' · ' + km + ' 公里' : ''}</span></li>`;
      }).join('');
      const more = (it.trailTotal && it.trailTotal > it.trails.length) ? `，顯示 ${it.trails.length} 條` : '';
      trails = `<details class="cp-sec"${it.trails.length <= 6 ? ' open' : ''}><summary>🥾 行山路線（${it.trailTotal || it.trails.length} 條${more}）</summary><ul class="cp-list">${rows}</ul></details>`;
    }
    let attrs = '';
    if (it.attrs && it.attrs.length) {
      const rows = it.attrs.map(a => {
        const [name, loc, web] = a;
        const label = web ? `<a href="${esc(web)}" target="_blank" rel="noopener noreferrer">${esc(name)} ↗</a>` : esc(name);
        return `<li><b>${label}</b>${loc && loc !== name ? `<span>${esc(loc)}</span>` : ''}</li>`;
      }).join('');
      attrs = `<details class="cp-sec"><summary>📸 景點（${it.attrs.length}）</summary><ul class="cp-list">${rows}</ul></details>`;
    }
    let bikes = '';
    if (it.bikes && it.bikes.length) bikes = `<p class="cp-bikes">🚵 越野單車徑：${esc(it.bikes.join('、'))}</p>`;
    let spotsHtml = '';
    const cpSpots = (it.spots || []).map(id => state.byId[id]).filter(Boolean);
    if (cpSpots.length) {
      spotsHtml = `<details class="cp-sec" open><summary>🎒 我哋收錄嘅去玩點（${cpSpots.length}）</summary><div class="cp-spots">` +
        cpSpots.map(s => `<button type="button" class="cp-spot" data-id="${esc(s.id)}">${CATS[s.cat].emoji} ${esc(s.n)}<span>${esc(s.d || '')}</span></button>`).join('') +
        `</div></details>`;
    }
    const geomNote = it.geom ? '' : '<p class="cp-nogeom">呢個特別地區未有 OSM 界線資料，地圖上冇顯示位置；只列出官方資料。</p>';
    const officialLink = it.web
      ? `<a class="btn ghost wide as-link" href="${esc(it.web)}" target="_blank" rel="noopener noreferrer">🏛️ 漁護署官方介紹 ↗</a>` : '';
    const navBtn = (it.la != null && it.ln != null)
      ? `<button type="button" class="btn ghost wide nav-btn" data-nav-lat="${it.la}" data-nav-lng="${it.ln}" data-nav-name="${esc(it.n)}" data-nav-kind="cp">🧭 帶我去（官方代表點）</button>` : '';
    return `<div class="detail-inner cp-detail">
      <div class="detail-head"><div class="detail-badges">${badges}</div><button class="icon-btn detail-close" type="button" aria-label="閂返詳情">✕</button></div>
      <h2 id="detailTitle">${esc(it.n)}</h2>
      ${it.ne ? `<p class="detail-en">${esc(it.ne)}</p>` : ''}
      <div class="detail-scroll">
        <div class="cp-facts">
          <div class="cp-fact"><span>官方面積</span><b>${esc(fmtArea(it.area))} 公頃</b></div>
          <div class="cp-fact"><span>劃定日期</span><b>${esc(it.date)}${it.rev ? '（修訂）' : ''}</b></div>
        </div>
        ${geomNote}
        ${warn}
        ${transitHTML(it.tr, '官方代表點附近')}
        ${facs ? `<div class="cp-facs">${facs}</div>` : '<p class="cp-empty">官方設施數據未有記錄</p>'}
        ${trails}
        ${attrs}
        ${bikes}
        ${spotsHtml}
        <p class="hint">面積／劃定日期：漁護署「郊野公園及特別地區概覽」；界線：OpenStreetMap（只作顯示，經簡化）；設施數目：漁護署開放數據；封閉提示：空間數據共享平台建置時快照。行山徑可途經多個公園；設施數字於邊界位置可能略有偏差。</p>
        ${navBtn}
        ${officialLink}
      </div>
    </div>`;
  }
  function bindCpDetailEvents() {
    const close = els.detail.querySelector('.detail-close');
    if (close) close.addEventListener('click', closeDetail);
    $$('.cp-spot', els.detail).forEach(b => b.addEventListener('click', () => openDetail(b.dataset.id)));
  }
  function openCpDetail(id) {
    const it = state.cp.byId.get(id);
    if (!it || state.mode !== 'country') return;
    state.detailKind = 'cp';
    state.detailId = id;
    els.detail.hidden = false;
    els.detail.innerHTML = cpDetailHTML(it);
    bindCpDetailEvents();
    markActiveCard();
    highlightCp(id);
    if (it.b) {
      const pd = cpDetailPadding();
      state.suppressCenterUntil = Date.now() + 650;
      state.map.fitBounds([[it.b[0], it.b[1]], [it.b[2], it.b[3]]], { paddingTopLeft: pd.tl, paddingBottomRight: pd.br, animate: false });
    } else if (it.la != null && it.ln != null) {
      centerOn(it.la, it.ln, { minZoom: 15, bottom: window.innerWidth < 960 ? Math.min(window.innerHeight * 0.72, 760) : 0, right: window.innerWidth < 960 ? 0 : 416 });
    }
    const cb = els.detail.querySelector('.detail-close');
    if (cb) cb.focus({ preventScroll: true });
  }
  function locateNearCp() {
    if (!('geolocation' in navigator)) { toast('呢個瀏覽器唔支援定位', 'info'); return; }
    els.randomBtn.disabled = true;
    navigator.geolocation.getCurrentPosition(pos => {
      els.randomBtn.disabled = false;
      const la = pos.coords.latitude, lo = pos.coords.longitude, acc = pos.coords.accuracy || 0;
      drawUserLocation(la, lo, acc);
      state.suppressCenterUntil = Date.now() + 800;
      state.map.setView([la, lo], Math.max(state.map.getZoom(), 12), { animate: false });
      state.cpCenter = { lat: la, lng: lo };
      state.cpCenterLabel = '你嘅位置';
      renderCpList();
      toast(`📍 已用你嘅位置排序（誤差約 ±${Math.round(acc)} 米）`, 'info', 2600);
    }, err => {
      els.randomBtn.disabled = false;
      toast('◎ ' + (err && err.code === 1 ? '你未允許定位權限，未能用你嘅位置排序' : '暫時定位唔到'), 'info', 2800);
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }

  // ---------- trail mode (行山路線) ----------
  const TRAIL_GROUPS = [
    { k: 'all', emoji: '🥾', label: '全部' },
    { k: '長途遠足徑', emoji: '🏔️', label: '長途' },
    { k: '郊遊徑', emoji: '🚶', label: '郊遊徑' },
    { k: '自然教育徑', emoji: '🌿', label: '自然教育' },
    { k: '家樂徑', emoji: '👨‍👩‍👧', label: '家樂徑' },
    { k: '其他', emoji: '🧭', label: '其他' },
  ];
  const TRAIL_DIFF_COLOR = { '易行': '#2f7d4f', '普通': '#2b6cb0', '費力': '#c05621', '難行': '#b83232', '非常難行': '#7b1e1e' };
  const TRAIL_DIFF_ORDER = ['易行', '普通', '費力', '難行', '非常難行'];
  function trailGroupOf(t) {
    if (['長途遠足徑', '郊遊徑', '家樂徑'].includes(t.type)) return t.type;
    if (String(t.type || '').indexOf('自然教育徑') === 0) return '自然教育徑';
    return '其他';
  }
  function trailTitle(t) { return t.n + (t.sec ? `（第 ${t.sec} 段）` : ''); }
  function trailGroupCounts() {
    const c = { all: state.tr.items.length };
    for (const g of TRAIL_GROUPS) if (g.k !== 'all') c[g.k] = 0;
    for (const t of state.tr.items) c[trailGroupOf(t)]++;
    return c;
  }
  function loadTrailData() {
    if (state.tr.loaded) return Promise.resolve(state.tr);
    if (state.tr.loading) return state.tr.loading;
    state.tr.loading = fetchJSON('./data/trails.json').then(js => {
      const items = js.items || [];
      state.tr.items = items;
      state.tr.byId = new Map(items.map(x => [x.id, x]));
      state.tr.counts = trailGroupCounts();
      state.tr.loaded = true;
      return state.tr;
    }).finally(() => { state.tr.loading = null; });
    return state.tr.loading;
  }
  function filteredTrails() {
    const f = state.tfilter;
    return state.tr.items.filter(t =>
      (f.type === 'all' || trailGroupOf(t) === f.type) &&
      (f.diff === 'all' || (f.diff === '__none' ? !t.diff : t.diff === f.diff)) &&
      hitQ([t.n, t.ne, t.sec ? `第${t.sec}段` : '', t.type, t.diff, t.st, t.fin, t.region, (t.parks || []).map(p => p[1]).join(' '), '行山 行山路線']));
  }
  function trailStyle(t, active) {
    const col = TRAIL_DIFF_COLOR[t.diff] || '#5f6f63';
    return { color: active ? '#0f3d27' : col, weight: active ? 6 : 3, opacity: active ? 1 : 0.78, lineJoin: 'round', lineCap: 'round' };
  }
  function trailCardHTML(t) {
    const active = state.detailKind === 'trail' && state.detailId === t.id ? ' active' : '';
    const bits = [t.type, t.diff || '未提供難度'];
    if (t.region) bits.push(t.region);
    if (isFinite(t.dist)) bits.push(fmtShort(t.dist));
    const dv = Object.assign({}, t, { dist: t.dist });
    return `<button type="button" class="card trail-card${active}" data-trail="${esc(t.id)}" role="listitem">
      <span class="card-ico trail" aria-hidden="true">🥾</span>
      <span class="card-main"><span class="card-name">${esc(trailTitle(t))}</span><span class="card-sub">${esc(bits.join(' · '))}</span></span>
      <span class="card-meta"><span class="tag trail-km">${esc(String(t.km))} 公里</span></span>
    </button>`;
  }
  function initTrailLayer() {
    state.trailLayer = L.layerGroup();
    state.trailPolys = new Map();
  }
  function renderTrailLayer() {
    if (!state.trailLayer) initTrailLayer();
    state.trailLayer.clearLayers();
    state.trailPolys = new Map();
    if (state.mode !== 'trail' || !state.tr.loaded) return;
    for (const t of filteredTrails()) {
      const active = state.detailKind === 'trail' && state.detailId === t.id;
      const lines = [];
      for (const seg of t.g) {
        const ll = seg.map(([x, y]) => [y, x]);
        const pl = L.polyline(ll, trailStyle(t, active));
        pl.on('click', e => {
          if (e && e.originalEvent) L.DomEvent.stopPropagation(e.originalEvent);
          openTrailDetail(t.id);
        });
        lines.push(pl);
      }
      const grp = L.featureGroup(lines);
      grp.bindTooltip(esc(trailTitle(t)), { sticky: true, direction: 'top', className: 'pin-tip', opacity: 1 });
      state.trailLayer.addLayer(grp);
      state.trailPolys.set(t.id, { grp, lines });
    }
  }
  function renderTrailList() {
    if (state.mode !== 'trail' || !state.tr.loaded) return;
    const all = filteredTrails();
    const center = state.trailCenter || (state.map ? visibleMapCenter() : { lat: 22.3, lng: 114.17 });
    const withD = all.map(t => Object.assign({}, t, {
      dist: (t.la != null && t.ln != null) ? hav(center.lat, center.lng, t.la, t.ln) : Infinity,
    }));
    withD.sort((a, b) => (a.dist - b.dist) || a.n.localeCompare(b.n, 'zh-Hant'));
    const shown = withD.slice(0, 60);
    state.trailAllCount = all.length;
    if (!shown.length) {
      els.spotList.innerHTML = qNow() ? searchEmptyHTML('trail') : '<div class="list-empty"><b>冇符合篩選嘅行山路線</b><br>試下揀「全部」、清除難度篩選，或者轉個地區。</div>';
    } else {
      els.spotList.innerHTML = shown.map(trailCardHTML).join('') +
        (all.length > 60 ? `<div class="list-note">只列最近 60 條（共 ${all.length} 條），按「${esc(state.trailCenterLabel || '地圖中心')}」距離排序（以起點計）；用搜尋或篩選收窄。</div>` : '');
    }
    els.countText.textContent = (all.length > 60 ? `最近 ${shown.length} / 共 ${all.length} 條` : `共 ${all.length} 條`) + ` · ${state.trailCenterLabel || '地圖中心'}`;
    markActiveCard();
  }
  function trailDetailHTML(t) {
    const badges = `<span class="cat-badge trail">🥾 行山路線</span><span class="grp-badge">${esc(t.type)}</span>` +
      (t.diff ? `<span class="grp-badge trail-diff">${esc(t.diff)}</span>` : '<span class="grp-badge">未提供難度</span>') +
      (t.region ? `<span class="grp-badge">${esc(t.region)}</span>` : '');
    const facts = `<div class="cp-facts">
      <div class="cp-fact"><span>長度</span><b>${esc(String(t.km))} 公里</b></div>
      <div class="cp-fact"><span>起點</span><b>${esc(t.st || '—')}</b></div>
      <div class="cp-fact"><span>終點</span><b>${esc(t.fin || '—')}</b></div>
      <div class="cp-fact"><span>難度</span><b>${esc(t.diff || '未提供')}</b></div>
    </div>`;
    const parksHtml = (t.parks && t.parks.length)
      ? `<div class="trail-parks"><span class="info-k">途經郊野公園</span><div class="chips-inline">${t.parks.map(([id, n]) => `<button type="button" class="chip" data-cp-link="${esc(id)}">🌳 ${esc(n)}</button>`).join('')}</div></div>`
      : '<p class="cp-empty">未喺界線判定中歸入任何郊野公園（可能係公園外路段）。</p>';
    const transit = transitHTML(t.tr, '起點附近');
    const actions = `<div class="detail-actions"><button type="button" class="btn primary nav-btn" data-nav-lat="${t.la}" data-nav-lng="${t.ln}" data-nav-name="${esc(trailTitle(t))}" data-nav-kind="trail">🧭 帶我去起點</button>` +
      (t.web ? `<a class="btn ghost as-link" href="${esc(t.web)}" target="_blank" rel="noopener noreferrer">🥾 漁護署路線頁 ↗</a>` : '') + '</div>';
    return `<div class="detail-inner trail-detail">
      <div class="detail-head"><div class="detail-badges">${badges}</div><button class="icon-btn detail-close" type="button" aria-label="閂返詳情">✕</button></div>
      <h2 id="detailTitle">${esc(trailTitle(t))}</h2>
      ${t.ne ? `<p class="detail-en">${esc(t.ne)}${t.sec ? ' (Section ' + esc(t.sec) + ')' : ''}</p>` : ''}
      <div class="detail-scroll">
        ${facts}
        ${parksHtml}
        ${transit}
        ${actions}
        <p class="hint">行山路線資料：漁護署郊野公園行山徑（空間數據共享平台）；長度同難度照官方；地圖線條經簡化（約 22 米）只作示意，起點用路線幾何第一點。出發前查漁護署「郊野樂行」最新封路／天氣公告。</p>
        <p class="detail-foot">資料：漁護署、運輸署、港鐵、OpenStreetMap。本程式非官方，只供參考。</p>
      </div>
    </div>`;
  }
  function bindTrailDetailEvents() {
    const close = els.detail.querySelector('.detail-close');
    if (close) close.addEventListener('click', closeDetail);
    $$('[data-cp-link]', els.detail).forEach(b => b.addEventListener('click', () => {
      const id = b.dataset.cpLink;
      closeDetail();
      setMode('country', { focusId: id });
    }));
  }
  function openTrailDetail(id) {
    const t = state.tr.byId.get(id);
    if (!t || state.mode !== 'trail') return;
    if (state.detailKind === 'cp') clearCpHighlight();
    state.detailKind = 'trail';
    state.detailId = id;
    els.detail.hidden = false;
    els.detail.innerHTML = trailDetailHTML(t);
    bindTrailDetailEvents();
    markActiveCard();
    renderTrailLayer(); // 選中線加粗
    if (t.b) {
      const pd = cpDetailPadding();
      state.suppressCenterUntil = Date.now() + 650;
      state.map.fitBounds([[t.b[0], t.b[1]], [t.b[2], t.b[3]]], { paddingTopLeft: pd.tl, paddingBottomRight: pd.br, animate: false });
    } else {
      centerOn(t.la, t.ln, { minZoom: 15, bottom: window.innerWidth < 960 ? Math.min(window.innerHeight * 0.72, 760) : 0, right: window.innerWidth < 960 ? 0 : 416 });
    }
    const cb = els.detail.querySelector('.detail-close');
    if (cb) cb.focus({ preventScroll: true });
  }
  function locateNearTrails() {
    if (!('geolocation' in navigator)) { toast('呢個瀏覽器唔支援定位', 'info'); return; }
    els.randomBtn.disabled = true;
    navigator.geolocation.getCurrentPosition(pos => {
      els.randomBtn.disabled = false;
      const la = pos.coords.latitude, lo = pos.coords.longitude, acc = pos.coords.accuracy || 0;
      drawUserLocation(la, lo, acc);
      state.suppressCenterUntil = Date.now() + 800;
      state.map.setView([la, lo], Math.max(state.map.getZoom(), 12), { animate: false });
      state.trailCenter = { lat: la, lng: lo };
      state.trailCenterLabel = '你嘅位置';
      renderTrailList();
      toast(`📍 已用你嘅位置排序（誤差約 ±${Math.round(acc)} 米）`, 'info', 2600);
    }, err => {
      els.randomBtn.disabled = false;
      toast('◎ ' + (err && err.code === 1 ? '你未允許定位權限，未能用你嘅位置排序' : '暫時定位唔到'), 'info', 2800);
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }
  // ---------- 運動模式：游泳池／體育館／單車徑 ----------
  function loadSportsData() {
    if (state.sport.loaded) return Promise.resolve(state.sport);
    if (state.sport.loading) return state.sport.loading;
    state.sport.loading = fetchJSON('./data/sports.json').then(js => {
      const items = js.items || [];
      state.sport.items = items;
      state.sport.byId = new Map(items.map(x => [x.id, x]));
      state.sport.counts = {
        pool: items.filter(x => x.kind === 'pool').length,
        sports: items.filter(x => x.kind === 'sports').length,
        cycling: items.filter(x => x.kind === 'cycling').length,
        all: items.length,
      };
      state.sport.meta = { builtAt: js.builtAt, source: js.source, notes: js.notes || [] };
      state.sport.loaded = true;
      return state.sport;
    }).finally(() => { state.sport.loading = null; });
    return state.sport.loading;
  }
  function filteredSports() {
    const f = state.sfilter;
    return state.sport.items.filter(it =>
      (f.kind === 'all' || it.kind === f.kind) && (f.district === 'all' || it.d === f.district) &&
      hitQ([it.n, it.ne, it.a, it.d, SPORT_KINDS[it.kind].label, '運動 游泳池 體育館 單車徑 單車場', ...(it.f || []), ...(it.af || [])]));
  }
  function initSportLayer() {
    state.sportLayer = L.layerGroup();
  }
  function sportMarkerIcon(it) {
    const k = SPORT_KINDS[it.kind] || SPORT_KINDS.sports;
    return L.divIcon({
      className: 'sport-wrap',
      html: `<div class="sport-pin ${esc(it.kind)}"><span>${k.emoji}</span></div>`,
      iconSize: [28, 28], iconAnchor: [14, 14],
    });
  }
  function rebuildSportMarkers() {
    if (!state.sportLayer) initSportLayer();
    state.sportLayer.clearLayers();
    if (state.mode !== 'sport' || !state.sport.loaded) return;
    const batch = [];
    for (const it of filteredSports()) {
      const m = L.marker([it.la, it.ln], { icon: sportMarkerIcon(it), title: it.n, alt: `${SPORT_KINDS[it.kind].label}：${it.n}`, riseOnHover: true });
      m.on('click', () => openSportDetail(it.id));
      if (state.hover) m.bindTooltip(esc(it.n), { direction: 'top', offset: [0, -16], opacity: 1, className: 'pin-tip' });
      batch.push(m);
    }
    for (const m of batch) state.sportLayer.addLayer(m);
  }
  function sportCardHTML(it) {
    const active = state.detailKind === 'sport' && state.detailId === it.id ? ' active' : '';
    const k = SPORT_KINDS[it.kind];
    const sub = [it.d, isFinite(it.dist) ? fmtShort(it.dist) : ''].filter(Boolean).join(' · ');
    return `<button type="button" class="card sport-card${active}" data-sport="${esc(it.id)}" role="listitem">
      <span class="card-ico sport ${esc(it.kind)}" aria-hidden="true">${k.emoji}</span>
      <span class="card-main"><span class="card-name">${esc(it.n)}</span><span class="card-sub">${esc(sub)}</span></span>
      <span class="card-meta"><span class="tag sport-${esc(it.kind)}">${k.emoji} ${esc(k.label)}</span></span>
    </button>`;
  }
  function renderSportList() {
    if (state.mode !== 'sport' || !state.sport.loaded) return;
    const all = filteredSports();
    const center = state.sportCenter || (state.map ? visibleMapCenter() : { lat: 22.3, lng: 114.17 });
    const withD = all.map(it => Object.assign({}, it, { dist: hav(center.lat, center.lng, it.la, it.ln) }));
    withD.sort((a, b) => (a.dist - b.dist) || a.n.localeCompare(b.n, 'zh-Hant'));
    let netNote = '';
    if (state.sfilter.kind === 'cycling') {
      if (state.cyc.loaded) {
        const c = (state.cyc.doc && state.cyc.doc.counts) || {};
        netNote = `<div class="list-note cycle-note">🛣️ 全港單車徑網絡：${esc(cycleCountsText())}（運輸署，${c.districts || '—'} 區）已顯示；撳地圖路線睇詳情。<button type="button" class="link-btn" data-cycle-fit="1">顯示全港</button></div>`;
      } else if (state.cyc.error) {
        netNote = '<div class="list-note">全港單車徑網絡暫時載入唔到（下面只係康文署單車徑／場）。</div>';
      } else {
        netNote = '<div class="list-note">載入全港單車徑網絡中…</div>';
      }
    }
    if (!withD.length) {
      els.spotList.innerHTML = netNote + (qNow() ? searchEmptyHTML('sport')
        : '<div class="list-empty"><b>冇符合篩選嘅運動設施</b><br>試下揀「全部」或者轉個地區。</div>');
    } else {
      els.spotList.innerHTML = netNote + withD.map(sportCardHTML).join('');
    }
    els.countText.textContent = `共 ${all.length} 個 · ${state.sportCenterLabel || '地圖中心'}`;
    markActiveCard();
  }
  function sportDetailHTML(it) {
    const k = SPORT_KINDS[it.kind];
    const rows = [];
    if (it.a) rows.push(`<div class="info-row"><span class="info-k">地址</span><span class="info-v">${esc(it.a)}</span></div>`);
    if (it.oh) rows.push(`<div class="info-row"><span class="info-k">開放時間</span><span class="info-v">${esc(it.oh)}</span></div>`);
    else if (it.kind === 'pool') rows.push(`<div class="info-row"><span class="info-k">開放時間</span><span class="info-v">請睇官方泳池頁的開放時間表或致電查詢。</span></div>`);
    if (it.clean) rows.push(`<div class="info-row"><span class="info-k">休息日／大清潔</span><span class="info-v">${esc(it.clean)}</span></div>`);
    if (it.md) rows.push(`<div class="info-row"><span class="info-k">定期保養日</span><span class="info-v">${esc(it.md)}</span></div>`);
    if (it.f && it.f.length) rows.push(`<div class="info-row"><span class="info-k">場地設施</span><span class="info-v"><ul class="sport-fac">${it.f.map(x => `<li>${esc(x)}</li>`).join('')}</ul></span></div>`);
    if (it.af && it.af.length) rows.push(`<div class="info-row"><span class="info-k">其他設施</span><span class="info-v"><ul class="sport-fac">${it.af.map(x => `<li>${esc(x)}</li>`).join('')}</ul></span></div>`);
    if (it.ph && /\d/.test(it.ph)) rows.push(`<div class="info-row"><span class="info-k">電話</span><span class="info-v"><a href="tel:${esc(it.ph.replace(/[^\d+]/g, ''))}">${esc(it.ph)}</a></span></div>`);
    if (it.rem) rows.push(`<div class="info-row"><span class="info-k">備註</span><span class="info-v">${esc(it.rem)}</span></div>`);
    if (it.note) rows.push(`<div class="info-row"><span class="info-k">資料修正</span><span class="info-v">${esc(it.note)}</span></div>`);
    const linkLabel = it.kind === 'pool' ? '康文署泳池頁' : it.kind === 'cycling' ? '康文署單車徑／場資料' : '康文署體育館資料';
    const links = [];
    if (it.web) links.push(`<a class="btn ghost as-link" href="${esc(it.web)}" target="_blank" rel="noopener noreferrer">${linkLabel} ↗</a>`);
    if (it.mapUrl) links.push(`<a class="btn ghost as-link" href="${esc(it.mapUrl)}" target="_blank" rel="noopener noreferrer">🗺️ 官方地理資訊地圖 ↗</a>`);
    return `<div class="detail-inner sport-detail">
      <div class="detail-head"><div class="detail-badges"><span class="cat-badge sport">${k.emoji} ${esc(k.label)}</span><span class="grp-badge">${esc(it.d || '香港')}</span><span class="grp-badge">康文署</span></div><button class="icon-btn detail-close" type="button" aria-label="閂返詳情">✕</button></div>
      <h2 id="detailTitle">${esc(it.n)}</h2>
      ${it.ne ? `<p class="detail-en">${esc(it.ne)}</p>` : ''}
      <div class="detail-scroll">
        ${rows.length ? `<div class="info-table">${rows.join('')}</div>` : '<p class="cp-empty">康文署名單未提供詳細設施；請睇官方頁。</p>'}
        <div class="detail-actions"><button type="button" class="btn primary nav-btn" data-nav-lat="${it.la}" data-nav-lng="${it.ln}" data-nav-name="${esc(it.n)}" data-nav-kind="sport">🧭 帶我去</button>${links.join('')}</div>
        <p class="hint">資料：康樂及文化事務署（LCSD）開放數據（游泳池／體育館／單車徑／場）。設施、開放時間、保養日同收費以康文署最新公布為準；非即時，亦冇即時開放／滿額狀態。</p>
        <p class="detail-foot">資料：康文署、data.gov.hk；本程式非官方，只供參考。</p>
      </div>
    </div>`;
  }
  function openSportDetail(id) {
    const it = state.sport.byId.get(id);
    if (!it || state.mode !== 'sport') return;
    if (state.detailKind === 'cp') clearCpHighlight();
    state.detailKind = 'sport';
    state.detailId = id;
    els.detail.hidden = false;
    els.detail.innerHTML = sportDetailHTML(it);
    const close = els.detail.querySelector('.detail-close');
    if (close) close.addEventListener('click', closeDetail);
    markActiveCard();
    centerOn(it.la, it.ln, { minZoom: 15, bottom: window.innerWidth < 960 ? Math.min(window.innerHeight * 0.72, 760) : 0, right: window.innerWidth < 960 ? 0 : 416 });
    const cb = els.detail.querySelector('.detail-close');
    if (cb) cb.focus({ preventScroll: true });
  }
  function locateNearSport() {
    if (!('geolocation' in navigator)) { toast('呢個瀏覽器唔支援定位', 'info'); return; }
    els.randomBtn.disabled = true;
    navigator.geolocation.getCurrentPosition(pos => {
      els.randomBtn.disabled = false;
      const la = pos.coords.latitude, lo = pos.coords.longitude, acc = pos.coords.accuracy || 0;
      drawUserLocation(la, lo, acc);
      state.suppressCenterUntil = Date.now() + 800;
      state.map.setView([la, lo], Math.max(state.map.getZoom(), 12), { animate: false });
      state.sportCenter = { lat: la, lng: lo };
      state.sportCenterLabel = '你嘅位置';
      renderSportList();
      toast(`📍 已用你嘅位置排序（誤差約 ±${Math.round(acc)} 米）`, 'info', 2600);
    }, err => {
      els.randomBtn.disabled = false;
      toast('◎ ' + (err && err.code === 1 ? '你未允許定位權限，未能用你嘅位置排序' : '暫時定位唔到'), 'info', 2800);
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }

  // ---------- 全港單車徑網絡（運輸署 Cycle Tracks） ----------
  function loadCycleTracks() {
    if (state.cyc.loaded) return Promise.resolve(state.cyc);
    if (state.cyc.loading) return state.cyc.loading;
    state.cyc.error = null;
    state.cyc.loading = fetchJSON('./data/cycletracks.json').then(js => {
      const items = js.items || [];
      state.cyc.items = items;
      state.cyc.byId = new Map(items.map(x => [x.id, x]));
      state.cyc.doc = js;
      state.cyc.loaded = true;
      return state.cyc;
    }).catch(err => {
      state.cyc.error = err || new Error('load failed');
      throw err;
    }).finally(() => { state.cyc.loading = null; });
    return state.cyc.loading;
  }
  function initCycleLayer() {
    state.cycleLayer = L.featureGroup();
  }
  function cycleCountsText() {
    const c = (state.cyc.doc && state.cyc.doc.counts) || {};
    return `${c.segments || state.cyc.items.length} 段／${((c.totalLengthM || 0) / 1000).toFixed(1)} 公里`;
  }
  function renderCycleLayer() {
    if (!state.cycleLayer) initCycleLayer();
    state.cycleLayer.clearLayers();
    if (state.mode !== 'sport' || state.sfilter.kind !== 'cycling' || !state.cyc.loaded) return;
    const batch = [];
    for (const it of state.cyc.items) {
      const line = L.polyline(it.l, {
        color: '#2f7d4f', weight: 2.5, opacity: 0.78, lineCap: 'round', lineJoin: 'round', interactive: true,
      });
      line.on('click', () => openCycleDetail(it.id));
      if (state.hover) {
        line.bindTooltip(`單車徑段 #${it.o} · ${it.d} · ${fmtShort(it.len)}`, { sticky: true, opacity: 1, className: 'pin-tip' });
      }
      batch.push(line);
    }
    for (const line of batch) state.cycleLayer.addLayer(line);
  }
  function fitCycleNetwork() {
    if (!state.map || !state.cycleLayer) return;
    const b = state.cycleLayer.getBounds();
    if (!b.isValid()) return;
    const pd = cpListPadding();
    state.suppressCenterUntil = Date.now() + 650;
    state.map.fitBounds(b, { paddingTopLeft: pd.tl, paddingBottomRight: pd.br, animate: false });
    state.sportCenter = visibleMapCenter();
    state.sportCenterLabel = '全港單車徑網絡';
  }
  function ensureCycleNetwork(opts) {
    opts = opts || {};
    if (state.mode !== 'sport' || state.sfilter.kind !== 'cycling') return Promise.resolve();
    return loadCycleTracks().then(() => {
      if (state.mode !== 'sport' || state.sfilter.kind !== 'cycling') return;
      if (!state.cycleLayer) initCycleLayer();
      state.cycleLayer.addTo(state.map);
      renderCycleLayer();
      if (opts.fit) fitCycleNetwork();
      renderSportList();
    }).catch(() => {
      if (state.mode === 'sport') {
        renderSportList();
        toast('全港單車徑網絡暫時載入唔到', 'info', 2600);
      }
    });
  }
  function cycleDetailHTML(it) {
    const start = (it.l && it.l[0]) || [0, 0];
    const lastMod = (state.cyc.doc && state.cyc.doc.sourceLastModified) || '—';
    const sourceUrl = (state.cyc.doc && state.cyc.doc.datasetPage) || 'https://data.gov.hk/tc-data/dataset/hk-td-tis_20-cycling-information';
    const name = `單車徑段 #${it.o}`;
    return `<div class="detail-inner cycle-detail">
      <div class="detail-head"><div class="detail-badges"><span class="cat-badge sport">🚴 全港單車徑</span><span class="grp-badge">${esc(it.d || '香港')}</span><span class="grp-badge">運輸署</span></div><button class="icon-btn detail-close" type="button" aria-label="閂返詳情">✕</button></div>
      <h2 id="detailTitle">${esc(name)}</h2>
      <p class="detail-en">Cycle Track segment · 全港單車徑網絡</p>
      <div class="detail-scroll">
        <div class="info-table">
          <div class="info-row"><span class="info-k">長度</span><span class="info-v">${esc(fmtShort(it.len))}</span></div>
          <div class="info-row"><span class="info-k">地區</span><span class="info-v">${esc(it.d || '—')}（按線段中點約數）</span></div>
          <div class="info-row"><span class="info-k">資料來源</span><span class="info-v">運輸署「單車資訊」— Cycle Tracks</span></div>
          <div class="info-row"><span class="info-k">圖層</span><span class="info-v">單車徑主線（未包括單車橋／隧道／斜路同單車泊位）</span></div>
        </div>
        <div class="detail-actions"><button type="button" class="btn primary nav-btn" data-nav-lat="${start[0]}" data-nav-lng="${start[1]}" data-nav-name="${esc(name)}" data-nav-kind="cycle">🧭 帶我去起點</button><a class="btn ghost as-link" href="${esc(sourceUrl)}" target="_blank" rel="noopener noreferrer">運輸署單車資訊 ↗</a></div>
        <p class="hint">運輸署單車資訊（Cycle Tracks）建置時快照；官方資料檔 Last-Modified：${esc(lastMod)}。只包括單車徑主線，未包括單車橋／隧道／斜路（CYCRAMP）及公眾單車泊位（CYCPARKSPACE）；實際路面、封閉或維修以運輸署／現場為準。</p>
        <p class="detail-foot">資料：運輸署、data.gov.hk；本程式非官方，只供參考。</p>
      </div>
    </div>`;
  }
  function openCycleDetail(id) {
    const it = state.cyc.byId.get(id);
    if (!it || state.mode !== 'sport') return;
    state.detailKind = 'cycle';
    state.detailId = id;
    els.detail.hidden = false;
    els.detail.innerHTML = cycleDetailHTML(it);
    const close = els.detail.querySelector('.detail-close');
    if (close) close.addEventListener('click', closeDetail);
    markActiveCard();
    const start = (it.l && it.l[0]) || [22.3, 114.17];
    centerOn(start[0], start[1], { minZoom: 15, bottom: window.innerWidth < 960 ? Math.min(window.innerHeight * 0.72, 760) : 0, right: window.innerWidth < 960 ? 0 : 416 });
    const cb = els.detail.querySelector('.detail-close');
    if (cb) cb.focus({ preventScroll: true });
  }

  // 公共交通資料（由 build_transit.py 寫入 spots／countryparks／trails 嘅 tr 欄位）
  function transitHTML(tr, contextLabel) {
    if (!tr) return '';
    const rail = tr.rail || [], stops = tr.stops || [];
    if (!rail.length && !stops.length) return '';
    let h = `<div class="transit-block"><div class="transit-head">🚌 公共交通<span>${esc(contextLabel || '')} · 直線距離</span></div>`;
    if (rail.length) {
      h += `<div class="transit-group"><span class="transit-k">🚇 鐵路</span><div class="transit-list">` +
        rail.map(r => `<div class="transit-row"><b>${esc(r.n)}</b><span class="transit-line">${esc(r.line || '')}</span><span class="transit-d">${fmtShort(r.d)}</span></div>`).join('') + '</div></div>';
    }
    if (stops.length) {
      h += `<div class="transit-group"><span class="transit-k">🚏 巴士／小巴／渡輪</span><div class="transit-list">` +
        stops.map(s => {
          const routes = (s.routes || []).map(([label, nums]) => `<span class="tr-route"><i>${esc(label)}</i>${esc((nums || []).join('、'))}</span>`).join('');
          const road = s.road ? `（${esc(s.road)}）` : '';
          return `<div class="transit-stop"><div class="transit-row"><b>${esc(s.n)}${road}</b><span class="transit-d">${fmtShort(s.d)}</span></div>` +
            `<div class="transit-routes">${routes || '<span class="tr-none">暫時冇路線資料</span>'}</div></div>`;
        }).join('') + '</div></div>';
    }
    h += `<div class="transit-note">鐵路站同巴士站係直線距離，未計步行路線；巴士／小巴路線用運輸署 GTFS 建置時資料，未必即時；港鐵站位置用 OpenStreetMap、線路名照官方。出發前查官方 App。</div></div>`;
    return h;
  }

  // ---------- parking mode: detail / switch ----------
  function parkLiveHTML(kind, o) {
    if (kind === 'carpark') {
      if (o.src === 'index' && o.haFramework) {
        return `<div class="live-big none">官網索引＋房委會收費框架（區域參考）</div>` +
          `<div class="live-note">只列房委會 2026 官方區域收費框架，唔係個別屋邨公布；區域經理可上調／下調時租最多 50%。個別屋邨收費、泊車優惠、開放時間未經核實，亦冇即時空位；以現場為準。${o.third ? '此場未找到官方泊車頁。' : ''}</div>`;
      }
      if (o.src === 'index' && o.community) {
        return `<div class="live-big none">網上民間資料（OpenStreetMap；未經官方核實）</div>` +
          `<div class="live-note">來自 OpenStreetMap（ODbL 1.0）社群標籤：只作參考，未經官方核實、非即時，亦冇即時空位；收費／開放時間／車位數目以現場為準。${o.third ? '此場未找到官方泊車頁；第三方資料頁連結只作參考。' : '官方泊車頁連結仍保留，請以官方公布為準。'}</div>`;
      }
      if (o.src === 'index') {
        if (o.third) {
          return `<div class="live-big none">第三方索引（非官方資料）</div>` +
            `<div class="live-note">此場未找到官方泊車頁；連結為第三方停車場資料頁（非官方），收費、泊車優惠同開放時間未經核實，亦冇即時空位。請直接向停車場或商場查詢，並以現場公布為準。</div>`;
        }
        return `<div class="live-big none">官網索引（收費／優惠未經核實）</div>` +
          `<div class="live-note">只確認停車場名稱同官方泊車頁連結；收費、泊車優惠同開放時間未由官網逐項核實（官網頁可能只有海報圖／PDF／需要登入或反爬），所以唔會由第三方抄數字，亦冇即時空位。請直接睇官方泊車頁或 HK泊車優惠。</div>`;
      }
      if (o.src === 'curated') {
        if (o.mc === 'user') {
          return `<div class="live-big none">人手收集泊車資料（非即時）</div>` +
            `<div class="live-note">資料由用戶人手收集（自稱來源：官網）；未經我們獨立核實、非即時；唔屬運輸署即時空位計劃，所以冇即時空位；收費／優惠以現場及官方最新公布為準。</div>`;
        }
        return `<div class="live-big none">商場官網泊車資料（非即時）</div>` +
          `<div class="live-note">資料由商場官網整理（建置時）；唔屬運輸署即時空位計劃，所以冇實時空位；收費同優惠以商場最新公布為準。</div>`;
      }
      if (isPrivateCp(o)) {
        return `<div class="live-big none">私人／受限停車場（未必對外開放）</div>` +
          `<div class="live-note">社區資料（OpenStreetMap）：${esc(OSM_ACCESS_LABEL[o.acc] || '私人／受限')}；通常只限住戶、職員、月租或送貨，唔一定有公眾泊位，亦冇即時空位。</div>`;
      }
      const s = cpLiveSummary(o);
      if (s.state === 'unavailable') {
        const err = state.parkLive.errors && state.parkLive.errors.vac;
        return `<div class="live-big none">${err ? '即時車位暫時攞唔到' : '即時車位載入中…'}</div>` +
          `<div class="live-note">${err ? '可能離線或者運輸署 API 未能連線；呢度唔會顯示舊數。' : ''}</div>`;
      }
      if (s.state === 'none') {
        return `<div class="live-big none">呢個停車場暫時冇即時空位資料</div>` +
          `<div class="live-note">${o.src === 'osm' ? '社區停車場（OpenStreetMap）冇即時空位數據。' : '停車場營運者未提供即時空位，或者唔屬參與計劃嘅停車場。'}</div>`;
      }
      let newest = 0;
      const rows = s.entries.map(x => {
        const st = vacStateOf(x.e);
        const t = parseHKDateTime(x.e.lastupdate);
        if (t && t > newest) newest = t;
        let extra = '';
        if (x.key === 'privateCar') {
          const ev = Number(x.e.vacancyEV), dis = Number(x.e.vacancyDIS);
          const bits = [];
          if (isFinite(ev) && ev >= 0) bits.push(`電動車位空 ${ev}`);
          if (isFinite(dis) && dis >= 0) bits.push(`殘疾人士車位空 ${dis}`);
          if (bits.length) extra = `<span class="vac-extra">${esc(bits.join(' · '))}</span>`;
        }
        return `<div class="vac-row"><span class="vac-k">${esc(x.label)}</span><span class="vac-v ${st.cls}">${esc(st.text)}</span><span class="vac-t">${t ? esc(ageText(t)) : ''}</span>${extra}</div>`;
      }).join('');
      const stale = newest && (Date.now() - newest > 24 * 3600 * 1000);
      return rows + `<div class="live-src">即時空位：數字政策辦公室一站式 API（運輸署＋東九龍）${newest ? ' · 最新更新 ' + esc(fmtShortTime(newest)) + '（' + esc(ageText(newest)) + '）' : ''}${stale ? ' · ⚠️ 超過 24 小時未更新，未必反映現場' : ''}</div>`;
    }
    if (kind === 'meter') {
      const li = meterGroupInfo(o);
      if (li.state === 'unavailable') {
        const err = state.parkLive.errors && state.parkLive.errors.meter;
        return `<div class="live-big none">${err ? '即時佔用暫時攞唔到' : '即時佔用載入中…'}</div>` +
          `<div class="live-note">${err ? '可能離線或者運輸署 API 未能連線；唔會顯示舊數。' : ''}</div>`;
      }
      if (li.state === 'none') return '<div class="live-big none">呢個咪錶區暫時冇佔用資料</div>';
      const cls = li.vac > 0 ? 'pos' : li.occ > 0 ? 'full' : 'none';
      const stale = li.last && (Date.now() - li.last > 24 * 3600 * 1000);
      const chips = o.ids.map(id => {
        const s = meterSpaceState(id) || { cls: 'none', text: '未有資料' };
        return `<span class="sp-chip ${s.cls}" title="${esc(id + '：' + s.text)}">${esc(id)} ${esc(s.text)}</span>`;
      }).join('');
      const grid = li.missing < li.total
        ? `<details class="meter-spaces"><summary>逐格狀態（${li.total} 格）</summary><div class="space-grid">${chips}</div></details>`
        : '';
      return `<div class="live-big ${cls}">空位 ${li.vac} · 佔用 ${li.occ}${li.nu ? ' · 未能使用 ' + li.nu : ''}${li.missing ? ' · 未有資料 ' + li.missing : ''}</div>` +
        `<div class="live-note">${o.nPoles} 支咪錶柱／${li.total} 格；收費同車種見下方資料列。</div>${grid}` +
        `<div class="live-src">運輸署新咪錶佔用狀態${li.last ? ' · 最後狀態更新 ' + esc(fmtShortTime(li.last)) + '（' + esc(ageText(li.last)) + '）' : ''}${stale ? ' · ⚠️ 超過 24 小時未更新，未必反映現場' : ''}</div>`;
    }
    const st = sensorOcc(o.occ);
    return `<div class="live-big ${st.cls}">${esc(st.text)}</div>` +
      `<div class="live-note">佔用狀態為建置時快照${o.t ? '（' + esc(fmtShortTime(o.t)) + '）' : ''}；呢個資料源唔支援瀏覽器直接讀取即時資料，以現場為準。</div>`;
  }

  function parkDetailHTML(kind, o) {
    const name = parkDisplayName(kind, o);
    let badges = '';
    if (kind === 'carpark') {
      const srcLbl = o.src === 'official' ? '官方停車場' : o.src === 'gpa' ? '政府產業署' : o.src === 'curated' ? (o.mc === 'user' ? '人手收集（用戶提供）' : '商場官網資料') : o.src === 'index' ? (o.community ? '網上民間資料（OpenStreetMap）' : o.third ? '第三方索引（非官方）' : '官網索引') : '社區資料（OSM）';
      badges = `<span class="cat-badge pk">🅿️ 停車場</span><span class="grp-badge">${srcLbl}</span>${isPrivateCp(o) ? '<span class="grp-badge priv">🔒 私人／受限</span>' : ''}${o.d ? `<span class="grp-badge">${esc(o.d)}</span>` : ''}`;
    } else if (kind === 'meter') {
      badges = `<span class="cat-badge meter">⏱️ 街邊咪錶區</span><span class="grp-badge">運輸署</span>${o.d ? `<span class="grp-badge">${esc(o.d)}</span>` : ''}`;
    } else {
      badges = `<span class="cat-badge sensor">📡 感應車位</span><span class="grp-badge">運輸署試驗</span>${o.d ? `<span class="grp-badge">${esc(o.d)}</span>` : ''}`;
    }
    const rows = [];
    const addRow = (k, v) => { if (v) rows.push(`<div class="info-row"><span class="info-k">${esc(k)}</span><span class="info-v">${v}</span></div>`); };
    let sub = '';
    if (kind === 'carpark') {
      sub = o.a || '';
      if (o.src === 'index') {
        addRow('場名', esc(o.n));
        if (o.alias) addRow('資料狀態', o.third ? '第三方停車場資料頁（非官方）' : esc(o.alias));
        if (o.web) {
          if (o.third) addRow('第三方資料頁', `<a href="${esc(o.web)}" target="_blank" rel="noopener noreferrer">開啟第三方泊車資料頁（非官方）↗</a>`);
          else addRow('官方泊車頁', `<a href="${esc(o.web)}" target="_blank" rel="noopener noreferrer">開啟官方泊車頁 ↗</a>`);
        }
        if (o.hkfp) addRow('第三方比較', `<a href="${esc(o.hkfp)}" target="_blank" rel="noopener noreferrer">HK泊車優惠（第三方）↗</a>`);
        addRow('收費／優惠', o.third ? '未核實（官方頁未找到；第三方資料頁只作連結，唔會抄其收費／優惠）' : '未由官網核實（官網頁可能只有海報圖、PDF、需要登入或反爬；唔會由第三方抄數字）');
        addRow('資料日期', o.checkedAt ? esc(o.checkedAt) + '（建置時）' : '');
        if (o.community) {
          const cm = o.community, ct = cm.tags || {};
          addRow('網上民間資料', `<a href="${esc(cm.osmUrl)}" target="_blank" rel="noopener noreferrer">OpenStreetMap ${esc(cm.osm)} ↗</a>（${esc(cm.licence || 'ODbL')}；${esc(cm.attribution || '© OpenStreetMap contributors')}）`);
          if (ct.fee) addRow('收費標籤', ct.fee === 'yes' ? '需收費（OSM fee=yes；未列金額）' : ct.fee === 'no' ? '免費（OSM fee=no）' : esc(ct.fee));
          if (ct.charge) addRow('收費（OSM）', esc(ct.charge));
          if (ct.opening_hours) addRow('開放時間（OSM）', esc(ct.opening_hours === '24/7' ? '24 小時／每日' : ct.opening_hours));
          if (ct.capacity) addRow('車位數目（OSM）', esc(ct.capacity));
          if (ct.operator) addRow('營辦商（OSM）', esc(ct.operator));
          if (ct.parking) addRow('類型（OSM）', esc(COMM_PARKING_LABEL[ct.parking] || ct.parking));
          if (ct.access) addRow('使用限制（OSM）', esc(OSM_ACCESS_LABEL[ct.access] || ct.access));
          if (ct.surface) addRow('地面（OSM）', esc(ct.surface === 'paved' ? '鋪面' : ct.surface));
          if (ct.maxstay) addRow('最長泊車（OSM）', esc(ct.maxstay));
          if (ct['payment:octopus']) addRow('八達通（OSM）', esc(ct['payment:octopus']));
          addRow('OSM 資料日期', (cm.checkedAt ? esc(cm.checkedAt) : '') + (cm.dist ? `（OSM 最近停車場距索引座標約 ${cm.dist} 米${cm.osmName ? '；OSM 名：' + esc(cm.osmName) : ''}）` : ''));
        }
        if (o.ha) {
          addRow('泊車管理（房委會）', esc(o.ha.management));
          if (o.ha.phone) addRow('查詢電話（房委會）', esc(o.ha.phone));
          if (o.ha.centre) addRow('房委會商場', esc(o.ha.centre));
          if (o.ha.url) addRow('管理資料來源', `<a href="${esc(o.ha.url)}" target="_blank" rel="noopener noreferrer">房委會開放數據（商場資料）↗</a>`);
        }
        if (o.haFramework) {
          const hf = o.haFramework, fw = hf.framework || {};
          addRow('房委會收費框架（區域參考）', `${esc(fw.regionLabel || '')}：時租 HK$${esc(String(fw.hourly ?? ''))}；優惠時段 HK$${esc(String(fw.night ?? ''))}（${esc(fw.nightHours || '')}）；日泊 HK$${esc(String(fw.day ?? ''))}（${esc(fw.dayHours || '')}）；24 小時泊 HK$${esc(String(fw.day24 ?? ''))}`);
          if (hf.promo) addRow('房委會泊車優惠條款', esc(hf.promo));
          addRow('收費框架來源', `<a href="${esc(hf.url)}" target="_blank" rel="noopener noreferrer">房委會 2026 停車場收費 PDF ↗</a>；${esc(hf.note || '')}`);
        }
      } else if (o.src === 'curated') {
        if (o.mall) addRow('商場', esc(o.mall));
        if (o.alias) addRow('別名／舊稱', esc(o.alias));
        if (o.mc === 'user') addRow('資料來源', '用戶人手收集（來源：' + esc(o.userSource || '未註明') + '；收集日期：' + esc(o.collectedAt || o.checkedAt || '') + '）；未經我們獨立核實');
        if (o.fees && o.fees.length) addRow('泊車收費', o.fees.map(esc).join('<br>'));
        if (o.offers && o.offers.length) addRow('泊車優惠', o.offers.map(esc).join('<br>'));
        if (o.notes) addRow('備註', esc(o.notes));
        if (o.a) addRow('地址', esc(o.a));
        if (o.ph) addRow('電話', `<a href="tel:${esc(o.ph.replace(/[^\d+]/g, ''))}">${esc(o.ph)}</a>`);
        addRow('開放時間', o.oh ? esc(o.oh) : (o.mc === 'user' ? '用戶未提供；請向商場查詢' : '商場官網未提供；請向商場查詢'));
        if (o.web) addRow(o.mc === 'fortune' ? '商場交通頁' : (o.mc === 'user' ? '官方泊車頁（用戶報稱來源）' : '商場泊車頁'), `<a href="${esc(o.web)}" target="_blank" rel="noopener noreferrer">官方泊車資訊 ↗</a>`);
        if (o.hkfp) addRow('第三方比較', `<a href="${esc(o.hkfp)}" target="_blank" rel="noopener noreferrer">HK泊車優惠（第三方）↗</a>`);
        addRow('資料日期', o.checkedAt ? esc(o.checkedAt) + '（建置時）' : '');
      } else if (o.src === 'osm') {
        addRow('類型', OSM_PK_LABEL[o.pk] || o.ct || '');
        addRow('車位數', o.cp ? `${o.cp} 個（OSM 標記）` : '');
        addRow('收費', o.fee === 'yes' ? '收費' : o.fee === 'no' ? '免費' : (o.ch || ''));
        if (o.ch && o.fee) addRow('收費詳情', esc(o.ch));
        addRow('使用限制', OSM_ACCESS_LABEL[o.acc] || o.acc || '');
        addRow('開放時間', o.oh ? esc(o.oh) : '');
        addRow('高度限制', o.mh ? `${esc(o.mh)} 米` : '');
        addRow('營運者', o.op ? esc(o.op) : '');
        addRow('有蓋', o.cov === 'yes' ? '有蓋' : o.cov === 'no' ? '露天' : (o.cov ? esc(o.cov) : ''));
        addRow('地面', o.sf ? esc(o.sf) : '');
        addRow('名稱（OSM）', o.pkname && o.pkname !== o.n ? esc(o.pkname) : '');
      } else {
        if (o.st === 'OPEN') addRow('開放狀態', '開放中（運輸署）');
        else if (o.st === 'CLOSED') addRow('開放狀態', '暫停開放（運輸署）');
        if (o.nat) addRow('類別', o.nat === 'government' ? '政府' : o.nat === 'commercial' ? '商業' : esc(o.nat));
        if (o.hl && o.hl.length) addRow('高度限制', o.hl.map(x => `${x[0]} 米${x[1] ? '（' + esc(x[1]) + '）' : ''}`).join('<br>'));
        if (o.gpa) {
          if (o.gpa.h && !(o.hl && o.hl.length)) addRow('高度限制', `${o.gpa.h} 米`);
          if (o.gpa.sp) addRow('泊位', `場內泊位：${esc(o.gpa.sp)}（GPA）`);
          if (o.gpa.oh) addRow('開放時間', esc(o.gpa.oh));
          if (o.gpa.fee) addRow('收費', esc(o.gpa.fee));
          if (o.gpa.ev || o.gpa.dis) addRow('設施', [
            o.gpa.ev ? `充電器 ${o.gpa.ev} 個` : '', o.gpa.dis ? `殘疾人士車位 ${o.gpa.dis} 個` : '',
          ].filter(Boolean).join(' · '));
          if (o.gpa.ph) addRow('電話', esc(o.gpa.ph));
        }
        if (o.sp && Object.keys(o.sp).length) {
          const spLbl = { P: '私家車', L: '輕型貨車', H: '重型貨車', C: '旅遊巴', M: '電單車' };
          const spTxt = Object.entries(o.sp).map(([k, v]) => `${spLbl[k] || k} ${v}`).join(' · ');
          addRow('泊位數', esc(spTxt + '（靜態總數，非空位）'));
        }
        if (o.fees && o.fees.length) addRow('收費', o.fees.map(esc).join('<br>'));
        if (o.oh && o.oh.length) addRow('開放時間', o.oh.map(esc).join('<br>'));
        if (o.fac && o.fac.length) addRow('設施', o.fac.map(f => FAC_LABEL[f] || f).map(esc).join(' · '));
        if (o.pay && o.pay.length) addRow('付款方式', o.pay.map(esc).join(' · '));
        if (o.a) addRow('地址', esc(o.a));
        if (o.ph) addRow('電話', `<a href="tel:${esc(o.ph.replace(/[^\d+]/g, ''))}">${esc(o.ph)}</a>`);
        if (o.web) addRow('網頁', `<a href="${esc(o.web)}" target="_blank" rel="noopener noreferrer">官方網頁 ↗</a>`);
        if (o.coordNote) addRow('座標', esc(o.coordNote));
      }
    } else if (kind === 'meter') {
      sub = [o.se && o.se !== o.st ? o.se : '', o.d].filter(Boolean).join(' · ');
      addRow('街道', esc(o.st || '未命名路段'));
      if (o.se && o.se !== o.st) addRow('路段', esc(o.se));
      addRow('咪錶柱／車位', `${o.nPoles} 支樁／${o.nSpaces} 格`);
      const uniq = key => Array.from(new Set(o.attrs.map(a => a[key])));
      addRow('車輛類型', uniq('vt').map(v => esc(METER_VT_LABEL[v] || v)).join('<br>'));
      addRow('收費', o.attrs.map(a => `每 ${a.tu} 分鐘 $${a.pu}${o.attrs.length > 1 ? `（${a.n} 支）` : ''}`).join('<br>'));
      addRow('最長泊車', uniq('lpp').map(v => `${v} 分鐘`).join('／'));
      addRow('營運時段', Array.from(new Set(uniq('op').map(v => meterOpText(v)))).map(esc).join('<br>'));
      const poleRows = o.poles.map(m => {
        const li2 = meterLiveInfo(m);
        let st = '未有佔用資料';
        if (li2.state === 'ok') st = `空 ${li2.vac}／佔 ${li2.occ}${li2.nu ? '／未能使用 ' + li2.nu : ''}${li2.missing ? '／冇資料 ' + li2.missing : ''}`;
        return `<div class="pole-row"><span class="pole-ids">${esc(m.ids.join('、'))}</span><span class="pole-st">${esc(st)}</span></div>`;
      }).join('');
      rows.push(`<details class="meter-spaces"><summary>咪錶柱同車位（${o.nPoles} 支／${o.nSpaces} 格）</summary><div class="pole-list">${poleRows}</div></details>`);
    } else {
      sub = [o.se, o.d].filter(Boolean).join(' · ');
      addRow('街道', esc(o.st || '未命名路段'));
      if (o.se) addRow('路段', esc(o.se));
      addRow('車輛類型', esc(METER_VT_LABEL[o.vt] || o.vt));
      addRow('感應器編號', esc(o.f || ''));
      addRow('佔用狀態', esc('建置時快照：' + sensorOcc(o.occ).text));
    }
    const src = kind === 'carpark' ? (PARK_SRC_LABEL[o.src] || o.src) : kind === 'meter' ? '運輸署 咪錶泊車位分佈' : '運輸署 無咪錶感應車位';
    const navBtn = `<button type="button" class="btn primary nav-btn" data-nav-lat="${o.la}" data-nav-lng="${o.ln}" data-nav-name="${esc(name)}" data-nav-kind="park">🧭 帶我去</button>`;
    const caveat = kind === 'carpark'
      ? (o.src === 'index' ? (o.community ? '網上民間資料：OpenStreetMap（ODbL 1.0）社群 tag＋索引連結；未經官方核實、非即時、冇即時空位；OSM 最近停車場未必逐場實地核對，收費／開放時間／車位數目以現場為準。' + (o.third ? '此場未找到官方泊車頁；第三方資料頁連結只作參考。' : '官方泊車頁連結仍保留。') : o.third ? '第三方索引：未找到官方泊車頁；連結為第三方停車場資料頁（非官方），收費／優惠／開放時間未經核實，非即時、冇空位資料；請向停車場或商場查詢並以現場公布為準。' : '官網索引：只確認場名同官方泊車頁連結；收費／優惠／開放時間未由官網核實（可能只有海報／PDF／需登入／反爬），非即時、冇空位資料；請直接睇官方頁或 HK泊車優惠。')
        : o.src === 'curated' ? (o.mc === 'user' ? '人手收集（用戶提供；自稱來源：官網）：未經我們獨立核實；只供參考，收費、優惠同開放安排以現場及官方最新公布為準；冇即時空位。商場停車場通常只限顧客，未必等於公眾泊車位。' : '商場官網資料（建置時摘錄）：只供參考，收費、優惠同開放安排以商場最新公布為準；冇即時空位。商場停車場通常只限顧客，未必等於公眾泊車位。')
        : o.src === 'osm' ? (isPrivateCp(o) ? '私人／受限停車場（OpenStreetMap）：通常只限住戶／職員／月租用戶，未必對外開放；未必齊全或即時，容量未經核實。' : 'OpenStreetMap 社區資料：未必開放公眾、未必齊全或即時、容量未經核實。')
        : '運輸署／政府產業署資料只供參考；空位數目以現場為準。')
      : (kind === 'meter' ? '咪錶區按街道／路段合併同區咪錶柱；狀態為各格匯總，逐格狀態可展開睇。資料以現場咪錶及路牌為準；部分時段可能免費或不准泊車。' : '運輸署感應車位試驗計劃（非咪錶）；以現場為準。');
    return `<div class="detail-inner">
      <div class="detail-head">
        <div class="detail-badges">${badges}</div>
        <button class="icon-btn detail-close" type="button" aria-label="閂返詳情">✕</button>
      </div>
      <h2 id="detailTitle">${esc(name)}</h2>
      ${sub ? `<p class="detail-sub">${esc(sub)}</p>` : ''}
      <div class="detail-scroll">
        <div class="live-card" id="parkLiveBox">${parkLiveHTML(kind, o)}</div>
        ${rows.join('')}
        <div class="detail-actions">${navBtn}</div>
        <p class="hint">${esc(caveat)}</p>
        <p class="detail-foot">資料：${esc(src)}。本程式非官方，只供參考。</p>
      </div>
    </div>`;
  }

  function findParkObj(kind, id) {
    if (kind === 'carpark') return state.park.cpById.get(id);
    if (kind === 'meter') return state.park.meterGroupsById.get(id);
    if (kind === 'sensor') return state.park.sensorById.get(id);
    return null;
  }
  function openParkDetail(kind, id) {
    const o = findParkObj(kind, id);
    if (!o) return;
    state.detailKind = 'park';
    state.detailId = kind + '|' + id;
    els.detail.hidden = false;
    els.detail.innerHTML = parkDetailHTML(kind, o);
    bindParkDetailEvents();
    markActiveCard();
    requestAnimationFrame(() => {
      const mobile = window.innerWidth < 960;
      centerOn(o.la, o.ln, { minZoom: 15, bottom: mobile ? Math.min(window.innerHeight * 0.72, 760) : 0, right: mobile ? 0 : 416 });
    });
    const cb = els.detail.querySelector('.detail-close');
    if (cb) cb.focus({ preventScroll: true });
    if (!state.parkLive.at && !state.parkLive.loading) {
      getParkLive(false).then(onParkLiveReady).catch(() => {});
    }
  }
  function bindParkDetailEvents() {
    const close = els.detail.querySelector('.detail-close');
    if (close) close.addEventListener('click', closeDetail);
  }
  function onParkLiveReady() {
    if (state.mode === 'park') {
      renderParkList();
      if (state.pfilter.live) rebuildParkMarkers();
    }
    fillParkLiveBox();
  }
  function fillParkLiveBox() {
    if (state.detailKind !== 'park' || !state.detailId) return;
    const box = document.getElementById('parkLiveBox');
    if (!box) return;
    const i = state.detailId.indexOf('|');
    const kind = state.detailId.slice(0, i), id = state.detailId.slice(i + 1);
    const o = findParkObj(kind, id);
    if (o) box.innerHTML = parkLiveHTML(kind, o);
  }

  function updateModeUI() {
    $$('.mode-btn').forEach(b => {
      const on = b.dataset.mode === state.mode;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', String(on));
    });
    if (state.mode === 'park') {
      els.driveChip.style.display = '';
      els.driveChip.textContent = '🟢 即時有位';
      els.driveChip.setAttribute('aria-pressed', String(state.pfilter.live));
      els.driveChip.setAttribute('title', '只顯示私家車／客貨車（或該場唯一車種）即時有位嘅停車場，同有空位嘅咪錶');
      els.randomBtn.textContent = '📍 我附近';
      els.randomBtn.setAttribute('aria-label', '用我嘅位置搵附近泊車');
    } else if (state.mode === 'country') {
      els.driveChip.style.display = 'none';
      els.driveChip.setAttribute('aria-pressed', 'false');
      els.driveChip.removeAttribute('title');
      els.randomBtn.textContent = '📍 我附近';
      els.randomBtn.setAttribute('aria-label', '用我嘅位置搵附近郊野公園');
    } else if (state.mode === 'trail') {
      els.driveChip.style.display = 'none';
      els.driveChip.setAttribute('aria-pressed', 'false');
      els.driveChip.removeAttribute('title');
      els.randomBtn.textContent = '📍 我附近';
      els.randomBtn.setAttribute('aria-label', '用我嘅位置搵附近行山路線');
    } else if (state.mode === 'sport') {
      els.driveChip.style.display = 'none';
      els.driveChip.setAttribute('aria-pressed', 'false');
      els.driveChip.removeAttribute('title');
      els.randomBtn.textContent = '📍 我附近';
      els.randomBtn.setAttribute('aria-label', '用我嘅位置搵附近運動設施');
    } else {
      els.driveChip.style.display = '';
      els.driveChip.textContent = '🚗 泊車 ≤1 公里';
      els.driveChip.setAttribute('aria-pressed', String(state.filter.drive));
      els.driveChip.removeAttribute('title');
      els.randomBtn.textContent = '🎲 抽一個';
      els.randomBtn.setAttribute('aria-label', '隨機推介一個地方');
    }
    els.districtSel.setAttribute('aria-label', state.mode === 'trail' ? '難度' : '地區');
    syncSearchUI();
  }

  async function setMode(mode, opts) {
    opts = opts || {};
    // 由其他模式／詳情跳入（focusId／center）時清走搜尋，免得目的地清單被舊查詢濾走
    if (opts.focusId || opts.center) clearSearch({ silent: true });
    if (mode === state.mode) {
      if (mode === 'park' && opts.center) {
        state.map.setView(opts.center, Math.max(state.map.getZoom(), 14), { animate: false });
        state.suppressCenterUntil = Date.now() + 500;
        state.parkCenter = { lat: opts.center[0], lng: opts.center[1] };
        state.parkCenterLabel = opts.label || '地圖中心';
        closeDetail();
        renderParkList();
      } else if (mode === 'country' && opts.focusId) {
        openCpDetail(opts.focusId);
      } else if (mode === 'trail' && opts.focusId) {
        openTrailDetail(opts.focusId);
      }
      return;
    }
    closeDetail();
    clearTimeout(state.centerTimer); // 取消上一個 mode／動畫留低嘅 moveend 重排 timer
    // 清走目前模式嘅圖層（去玩 markers／泊車 markers／郊野公園 polygons／行山線）
    for (const k of ['markerLayer', 'parkLayer', 'cpLayer', 'trailLayer', 'sportLayer', 'cycleLayer']) {
      if (state[k] && state.map && state.map.hasLayer(state[k])) state.map.removeLayer(state[k]);
    }
    if (mode === 'park') {
      state.mode = 'park';
      updateModeUI();
      els.spotList.innerHTML = '<div class="list-empty">載入泊車資料中…</div>';
      els.countText.textContent = '載入泊車資料中…';
      try {
        await loadParkingData();
      } catch (e) {
        if (state.mode === 'park') {
          els.spotList.innerHTML = `<div class="load-error">泊車資料載入失敗。<br>${esc(String((e && e.message) || e))}<br><button type="button" id="retryPark">再試一次</button></div>`;
          els.countText.textContent = '泊車資料載入失敗';
          const rb = document.getElementById('retryPark');
          if (rb) rb.addEventListener('click', () => { setMode('explore').then(() => setMode('park', opts)); });
        }
        return;
      }
      if (state.mode !== 'park') return;
      if (!state.parkLayer) initParkLayer();
      state.parkLayer.addTo(state.map);
      if (opts.center) {
        state.map.setView(opts.center, Math.max(state.map.getZoom(), 14), { animate: false });
        state.suppressCenterUntil = Date.now() + 500;
        state.parkCenter = { lat: opts.center[0], lng: opts.center[1] };
        state.parkCenterLabel = opts.label || '地圖中心';
        clearTimeout(state.centerTimer);
      } else {
        // 泊車係本地嘢：由去玩模式入嚟時，如果 zoom 太遠就拉近到 13，並以「睇到嘅地圖中心」排序
        const vc = visibleMapCenter();
        state.suppressCenterUntil = Date.now() + 500;
        if (state.map.getZoom() < 13) {
          state.map.setView(vc, 13, { animate: false });
          panToVisibleCenter();
        }
        state.parkCenter = vc;
        state.parkCenterLabel = '地圖中心';
      }
      // 先開始攞即時資料（loading 狀態會令列表顯示「即時載入中」），再同步畫第一版
      getParkLive(false).then(onParkLiveReady).catch(() => {});
      buildDistrictSelect();
      renderChips();
      rebuildParkMarkers();
      renderParkList();
    } else if (mode === 'country') {
      state.mode = 'country';
      updateModeUI();
      els.spotList.innerHTML = '<div class="list-empty">載入郊野公園資料中…</div>';
      els.countText.textContent = '載入郊野公園資料中…';
      try {
        await loadCountryData();
      } catch (e) {
        if (state.mode === 'country') {
          els.spotList.innerHTML = `<div class="load-error">郊野公園資料載入失敗。<br>${esc(String((e && e.message) || e))}<br><button type="button" id="retryCp">再試一次</button></div>`;
          els.countText.textContent = '郊野公園資料載入失敗';
          const rb = document.getElementById('retryCp');
          if (rb) rb.addEventListener('click', () => { setMode('explore').then(() => setMode('country', opts)); });
        }
        return;
      }
      if (state.mode !== 'country') return;
      if (!state.cpLayer) initCpLayer();
      state.cpLayer.addTo(state.map);
      buildDistrictSelect();
      renderChips();
      fitAllCountryParks();
      state.cpCenter = visibleMapCenter();
      state.cpCenterLabel = '地圖中心';
      renderCpList();
      if (opts.focusId) openCpDetail(opts.focusId);
    } else if (mode === 'trail') {
      state.mode = 'trail';
      updateModeUI();
      els.spotList.innerHTML = '<div class="list-empty">載入行山路線中…</div>';
      els.countText.textContent = '載入行山路線中…';
      try {
        await loadTrailData();
      } catch (e) {
        if (state.mode === 'trail') {
          els.spotList.innerHTML = `<div class="load-error">行山路線資料載入失敗。<br>${esc(String((e && e.message) || e))}<br><button type="button" id="retryTrail">再試一次</button></div>`;
          els.countText.textContent = '行山路線載入失敗';
          const rb = document.getElementById('retryTrail');
          if (rb) rb.addEventListener('click', () => { setMode('explore').then(() => setMode('trail', opts)); });
        }
        return;
      }
      if (state.mode !== 'trail') return;
      if (!state.trailLayer) initTrailLayer();
      state.trailLayer.addTo(state.map);
      buildDistrictSelect();
      renderChips();
      renderTrailLayer();
      const b = L.latLngBounds([]);
      for (const t of state.tr.items) if (t.b) b.extend([[t.b[0], t.b[1]], [t.b[2], t.b[3]]]);
      if (b.isValid()) {
        const pd = cpListPadding();
        state.suppressCenterUntil = Date.now() + 650;
        state.map.fitBounds(b, { paddingTopLeft: pd.tl, paddingBottomRight: pd.br, animate: false });
      }
      state.trailCenter = visibleMapCenter();
      state.trailCenterLabel = '地圖中心';
      renderTrailList();
      if (opts.focusId) openTrailDetail(opts.focusId);
    } else if (mode === 'sport') {
      state.mode = 'sport';
      updateModeUI();
      els.spotList.innerHTML = '<div class="list-empty">載入運動設施資料中…</div>';
      els.countText.textContent = '載入運動設施資料中…';
      try {
        await loadSportsData();
      } catch (e) {
        if (state.mode === 'sport') {
          els.spotList.innerHTML = `<div class="load-error">運動設施資料載入失敗。<br>${esc(String((e && e.message) || e))}<br><button type="button" id="retrySport">再試一次</button></div>`;
          els.countText.textContent = '運動設施資料載入失敗';
          const rb = document.getElementById('retrySport');
          if (rb) rb.addEventListener('click', () => { setMode('explore').then(() => setMode('sport', opts)); });
        }
        return;
      }
      if (state.mode !== 'sport') return;
      if (!state.sportLayer) initSportLayer();
      state.sportLayer.addTo(state.map);
      buildDistrictSelect();
      renderChips();
      const b = L.latLngBounds(state.sport.items.map(x => [x.la, x.ln]));
      if (b.isValid()) {
        const pd = cpListPadding();
        state.suppressCenterUntil = Date.now() + 650;
        state.map.fitBounds(b, { paddingTopLeft: pd.tl, paddingBottomRight: pd.br, animate: false });
      }
      state.sportCenter = visibleMapCenter();
      state.sportCenterLabel = '地圖中心';
      rebuildSportMarkers();
      renderSportList();
      if (state.sfilter.kind === 'cycling') ensureCycleNetwork();
      if (opts.focusId) openSportDetail(opts.focusId);
    } else {
      state.mode = 'explore';
      updateModeUI();
      if (state.markerLayer) state.markerLayer.addTo(state.map);
      buildDistrictSelect();
      renderChips();
      applyFilters({ fit: false });
    }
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
      iconCreateFunction: clusterIcon,
    }).addTo(map);
    state.hover = window.matchMedia('(hover: hover)').matches;

    map.on('moveend', () => {
      if (state.mode !== 'park' && state.mode !== 'country' && state.mode !== 'trail' && state.mode !== 'sport') return;
      if (Date.now() < state.suppressCenterUntil) return;
      const inDetail = (state.mode === 'park' && state.detailKind === 'park') || (state.mode === 'country' && state.detailKind === 'cp') || (state.mode === 'trail' && state.detailKind === 'trail') || (state.mode === 'sport' && (state.detailKind === 'sport' || state.detailKind === 'cycle'));
      if (inDetail) return;
      clearTimeout(state.centerTimer);
      state.centerTimer = setTimeout(() => {
        // timer 有 180ms 延遲；期間可能已經由詳情跳轉設定新中心（suppressCenterUntil／label），
        // 所以喺 timer 真正執行時再檢查一次，否則舊 timer 會覆寫新 label（實測：開過 nav modal 後「附近泊車」變返地圖中心）
        if (Date.now() < state.suppressCenterUntil) return;
        if (state.mode === 'park') {
          if (state.detailKind === 'park' || !state.park.loaded) return;
          state.parkCenter = visibleMapCenter();
          state.parkCenterLabel = '地圖中心';
          renderParkList();
        } else if (state.mode === 'country') {
          if (state.detailKind === 'cp' || !state.cp.loaded) return;
          state.cpCenter = visibleMapCenter();
          state.cpCenterLabel = '地圖中心';
          renderCpList();
        } else if (state.mode === 'trail') {
          if (state.detailKind === 'trail' || !state.tr.loaded) return;
          state.trailCenter = visibleMapCenter();
          state.trailCenterLabel = '地圖中心';
          renderTrailList();
        } else if (state.mode === 'sport') {
          if (state.detailKind === 'sport' || state.detailKind === 'cycle' || !state.sport.loaded) return;
          state.sportCenter = visibleMapCenter();
          state.sportCenterLabel = '地圖中心';
          renderSportList();
        }
      }, 180);
    });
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
  // 地圖上「真正俾用家見到」嘅區域中間（扣返手機底部 sheet／桌面右側 panel）
  function visibleMapCenter() {
    const map = state.map;
    if (!map) return { lat: 22.3, lng: 114.17 };
    const size = map.getSize();
    const coverB = window.innerWidth < 960 ? mobileBottomCover() : 0;
    const coverR = window.innerWidth < 960 ? 0 : 416;
    const pt = L.point((size.x - coverR) / 2, (size.y - coverB) / 2);
    return map.containerPointToLatLng(pt);
  }
  function panToVisibleCenter() {
    if (!state.map) return;
    if (window.innerWidth < 960) state.map.panBy([0, Math.round(mobileBottomCover() / 2)], { animate: false });
    else state.map.panBy([208, 0], { animate: false });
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
    state.suppressCenterUntil = Date.now() + 700;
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
    if (state.mode === 'park') {
      const c = state.park.counts;
      const items = [
        { k: 'all', emoji: '🅿️', label: '全部', n: c.all },
        { k: 'carpark', emoji: '🏢', label: '停車場', n: c.carpark },
        { k: 'meter', emoji: '⏱️', label: '街邊咪錶', n: c.meter },
        { k: 'sensor', emoji: '📡', label: '感應車位', n: c.sensor },
      ];
      els.catChips.innerHTML = items.map(it =>
        `<button type="button" class="chip${state.pfilter.type === it.k ? ' active' : ''}" data-cat="${it.k}" aria-pressed="${state.pfilter.type === it.k}">${it.emoji} ${it.label}<span class="n">${it.n}</span></button>`
      ).join('');
      return;
    }
    if (state.mode === 'country') {
      const c = state.cp.counts;
      const items = [
        { k: 'all', emoji: '🏞️', label: '全部', n: c.all },
        { k: 'park', emoji: '🌳', label: '郊野公園', n: c.park },
        { k: 'special', emoji: '🌿', label: '特別地區', n: c.special },
      ];
      els.catChips.innerHTML = items.map(it =>
        `<button type="button" class="chip${state.cfilter.type === it.k ? ' active' : ''}" data-cat="${it.k}" aria-pressed="${state.cfilter.type === it.k}">${it.emoji} ${it.label}<span class="n">${it.n}</span></button>`
      ).join('');
      return;
    }
    if (state.mode === 'trail') {
      const c = trailGroupCounts();
      els.catChips.innerHTML = TRAIL_GROUPS.map(g =>
        `<button type="button" class="chip${state.tfilter.type === g.k ? ' active' : ''}" data-cat="${g.k}" aria-pressed="${state.tfilter.type === g.k}">${g.emoji} ${g.label}<span class="n">${c[g.k] || 0}</span></button>`
      ).join('');
      return;
    }
    if (state.mode === 'sport') {
      const c = state.sport.counts;
      const items = [{ k: 'all', emoji: '🏟️', label: '全部', n: c.all }]
        .concat(SPORT_KIND_ORDER.map(k => ({ k, emoji: SPORT_KINDS[k].emoji, label: SPORT_KINDS[k].label, n: c[k] || 0 })));
      els.catChips.innerHTML = items.map(it =>
        `<button type="button" class="chip${state.sfilter.kind === it.k ? ' active' : ''}" data-cat="${it.k}" aria-pressed="${state.sfilter.kind === it.k}">${it.emoji} ${it.label}<span class="n">${it.n}</span></button>`
      ).join('');
      return;
    }
    const items = [{ k: 'all', emoji: '🧭', label: '全部', n: state.spots.length }]
      .concat(CAT_ORDER.map(k => ({ k, emoji: CATS[k].emoji, label: CATS[k].label, n: state.catCounts[k] || 0 })));
    els.catChips.innerHTML = items.map(it =>
      `<button type="button" class="chip${state.filter.cat === it.k ? ' active' : ''}" data-cat="${it.k}" aria-pressed="${state.filter.cat === it.k}">${it.emoji} ${it.label}<span class="n">${it.n}</span></button>`
    ).join('');
  }
  function buildDistrictSelect() {
    if (state.mode === 'trail') {
      const counts = {};
      let total = 0;
      if (state.tr.loaded) {
        total = state.tr.items.length;
        for (const t of state.tr.items) { const k = t.diff || '__none'; counts[k] = (counts[k] || 0) + 1; }
      }
      const order = TRAIL_DIFF_ORDER.filter(d => d in counts);
      if ('__none' in counts) order.push('__none');
      const cur = state.tfilter.diff;
      els.districtSel.innerHTML = `<option value="all">全部難度（${total}）</option>` +
        order.map(d => `<option value="${esc(d)}"${d === cur ? ' selected' : ''}>${d === '__none' ? '未提供難度' : esc(d)}（${counts[d]}）</option>`).join('');
      if (cur !== 'all' && !(cur in counts)) { state.tfilter.diff = 'all'; els.districtSel.value = 'all'; }
      return;
    }
    const counts = {};
    let total = 0;
    if (state.mode === 'park') {
      if (state.park.loaded) {
        for (const c of state.park.carparks) { total++; if (c.d) counts[c.d] = (counts[c.d] || 0) + 1; }
        for (const g of state.park.meterGroups) { total++; if (g.d) counts[g.d] = (counts[g.d] || 0) + 1; }
        for (const s of state.park.sensors) { total++; if (s.d) counts[s.d] = (counts[s.d] || 0) + 1; }
      }
    } else if (state.mode === 'country') {
      if (state.cp.loaded) {
        for (const it of state.cp.items) { total++; if (it.d) counts[it.d] = (counts[it.d] || 0) + 1; }
      }
    } else if (state.mode === 'sport') {
      if (state.sport.loaded) {
        for (const it of state.sport.items) { total++; if (it.d) counts[it.d] = (counts[it.d] || 0) + 1; }
      }
    } else {
      total = state.spots.length;
      for (const s of state.spots) if (s.d) counts[s.d] = (counts[s.d] || 0) + 1;
    }
    const names = Object.keys(counts).sort((a, b) => counts[b] - counts[a] || a.localeCompare(b, 'zh-Hant'));
    const isPark = state.mode === 'park';
    const isCountry = state.mode === 'country';
    const isSport = state.mode === 'sport';
    const cur = isPark ? state.pfilter.district : (isCountry ? state.cfilter.district : (isSport ? state.sfilter.district : state.filter.district));
    els.districtSel.innerHTML = `<option value="all">${isCountry || isSport ? '全部地區' : '全港'}（${total}）</option>` +
      names.map(d => `<option value="${esc(d)}"${d === cur ? ' selected' : ''}>${esc(d)}（${counts[d]}）</option>`).join('');
    if (cur !== 'all' && !(cur in counts)) {
      if (isPark) state.pfilter.district = 'all';
      else if (isCountry) state.cfilter.district = 'all';
      else if (isSport) state.sfilter.district = 'all';
      else state.filter.district = 'all';
      els.districtSel.value = 'all';
    }
  }

  function renderList() {
    const list = state.filtered;
    if (!list.length) {
      els.spotList.innerHTML = qNow()
        ? searchEmptyHTML('explore')
        : `<div class="list-empty"><b>冇符合篩選嘅地點</b><br>試下揀「全部」、取消「泊車 ≤1 公里」，或者轉個地區。</div>`;
    } else {
      els.spotList.innerHTML = list.map(s => {
        const tier = driveInfo(s);
        const done = !!state.progress.checkins[s.id];
        const sub = (s.p || s.d || '香港') + ' · 泊車 ' + (s.pk ? fmtShort(s.pk.m) : '—');
        return `<button type="button" class="card${done ? ' done' : ''}${state.detailKind === 'spot' && state.detailId === s.id ? ' active' : ''}" data-id="${esc(s.id)}" role="listitem">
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
    $$('.card', els.spotList).forEach(c => {
      if (c.dataset.park) c.classList.toggle('active', state.detailKind === 'park' && c.dataset.park === state.detailId);
      else if (c.dataset.cp) c.classList.toggle('active', state.detailKind === 'cp' && c.dataset.cp === state.detailId);
      else if (c.dataset.trail) c.classList.toggle('active', state.detailKind === 'trail' && c.dataset.trail === state.detailId);
      else if (c.dataset.sport) c.classList.toggle('active', state.detailKind === 'sport' && c.dataset.sport === state.detailId);
      else c.classList.toggle('active', state.detailKind === 'spot' && c.dataset.id === state.detailId);
    });
  }

  function applyFilters(opts) {
    opts = opts || {};
    state.filtered = filteredSpots();
    if (state.markerLayer) rebuildMarkers();
    renderList();
    if (state.detailKind === 'spot' && state.detailId && !state.filtered.some(s => s.id === state.detailId)) closeDetail();
    if (opts.fit && state.filtered.length) fitSpots(state.filtered);
  }

  // ---------- detail ----------
  function openDetail(id) {
    const s = state.byId[id];
    if (!s) return;
    if (state.detailKind === 'cp') clearCpHighlight();
    state.detailKind = 'spot';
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
    if (!state.detailId) { els.detail.hidden = true; state.detailKind = null; return; }
    const wasPark = state.detailKind === 'park';
    const wasCp = state.detailKind === 'cp';
    const wasTrail = state.detailKind === 'trail';
    const wasSport = state.detailKind === 'sport';
    let parkObj = null;
    if (wasPark) {
      const i = state.detailId.indexOf('|');
      parkObj = findParkObj(state.detailId.slice(0, i), state.detailId.slice(i + 1));
    }
    state.detailKind = null;
    state.detailId = null;
    els.detail.hidden = true;
    els.detail.innerHTML = '';
    if (wasPark && parkObj && state.mode === 'park' && state.map) {
      // 閂咗停車場詳情之後：以嗰個停車點做「附近」排位中心，地圖亦置中返佢
      state.suppressCenterUntil = Date.now() + 500;
      state.map.setView([parkObj.la, parkObj.ln], state.map.getZoom(), { animate: false });
      state.parkCenter = { lat: parkObj.la, lng: parkObj.ln };
      state.parkCenterLabel = '地圖中心';
      renderParkList();
    }
    if (wasCp) {
      clearCpHighlight();
      if (state.mode === 'country' && state.cp.loaded) {
        state.cpCenter = visibleMapCenter();
        state.cpCenterLabel = '地圖中心';
        renderCpList();
      }
    }
    if (wasTrail && state.mode === 'trail' && state.tr.loaded) {
      state.trailCenter = visibleMapCenter();
      state.trailCenterLabel = '地圖中心';
      renderTrailLayer();
      renderTrailList();
    }
    if (wasSport && state.mode === 'sport' && state.sport.loaded) {
      state.sportCenter = visibleMapCenter();
      state.sportCenterLabel = '地圖中心';
      renderSportList();
    }
    markActiveCard();
  }
  function refreshDetail() {
    if (!state.detailId) return;
    const sc = els.detail.querySelector('.detail-scroll');
    const top = sc ? sc.scrollTop : 0;
    if (state.detailKind === 'cp') {
      const it = state.cp.byId.get(state.detailId);
      if (!it) return;
      els.detail.innerHTML = cpDetailHTML(it);
      bindCpDetailEvents();
      const sc2 = els.detail.querySelector('.detail-scroll');
      if (sc2) sc2.scrollTop = top;
      return;
    }
    if (state.detailKind === 'park') {
      const i = state.detailId.indexOf('|');
      const kind = state.detailId.slice(0, i), id = state.detailId.slice(i + 1);
      const o = findParkObj(kind, id);
      if (!o) return;
      els.detail.innerHTML = parkDetailHTML(kind, o);
      bindParkDetailEvents();
      const sc2 = els.detail.querySelector('.detail-scroll');
      if (sc2) sc2.scrollTop = top;
      return;
    }
    if (state.detailKind === 'sport') {
      const it = state.sport.byId.get(state.detailId);
      if (!it) return;
      els.detail.innerHTML = sportDetailHTML(it);
      const close = els.detail.querySelector('.detail-close');
      if (close) close.addEventListener('click', closeDetail);
      const sc2 = els.detail.querySelector('.detail-scroll');
      if (sc2) sc2.scrollTop = top;
      return;
    }
    if (state.detailKind === 'cycle') {
      const it = state.cyc.byId.get(state.detailId);
      if (!it) return;
      els.detail.innerHTML = cycleDetailHTML(it);
      const close = els.detail.querySelector('.detail-close');
      if (close) close.addEventListener('click', closeDetail);
      const sc2 = els.detail.querySelector('.detail-scroll');
      if (sc2) sc2.scrollTop = top;
      return;
    }
    const s = state.byId[state.detailId];
    if (!s) return;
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
    const navBtn = `<button type="button" class="btn ghost nav-btn" data-nav-lat="${s.lat}" data-nav-lng="${s.lng}" data-nav-name="${esc(s.n)}" data-nav-kind="spot">🧭 帶我去</button>`;
    const btn = rec
      ? `<button class="btn primary done" id="checkinBtn" type="button">✓ 已打卡 · 睇收集</button>`
      : `<button class="btn primary" id="checkinBtn" type="button">📍 我到咗 · 打卡</button>`;
    return `<div class="detail-inner">
      <div class="detail-head">
        <div class="detail-badges">
          <span class="cat-badge ${s.cat}">${cat.emoji} ${cat.label}</span>
          <span class="grp-badge">${grpLabel(s)}</span>
          ${s.d ? `<span class="grp-badge">${esc(s.d)}</span>` : ''}
          ${(s.cp || s.sa) ? `<button type="button" class="grp-badge cp-link" id="cpLinkBtn" data-cp-id="${esc(s.cpId || s.saId)}">${s.cp ? '🌳' : '🌿'} ${esc(s.cp || s.sa)}</button>` : ''}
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
        ${transitHTML(s.tr, '地點附近')}
        ${rows.join('')}
        ${sites}
        ${checked}
        <div class="detail-actions">${btn}${navBtn}</div>
        <button class="btn ghost wide" id="nearParkBtn" type="button">🅿️ 附近泊車（睇停車場同咪錶）</button>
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
    const np = els.detail.querySelector('#nearParkBtn');
    if (np) np.addEventListener('click', () => {
      const center = [s.lat, s.lng];
      closeDetail();
      setMode('park', { center: center, label: s.n });
    });
    const cpl = els.detail.querySelector('#cpLinkBtn');
    if (cpl) cpl.addEventListener('click', () => {
      const cid = cpl.dataset.cpId;
      closeDetail();
      setMode('country', { focusId: cid });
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
      if (!cur || state.detailKind !== 'spot' || state.detailId !== spot.id) return;
      cur.innerHTML = vacancyHTML(map.get(spot.td.i));
    }).catch(() => {
      const cur = document.getElementById('lpBody');
      if (cur && state.detailKind === 'spot' && state.detailId === spot.id) cur.innerHTML = '<span class="lp-err">即時車位暫時攞唔到（可能離線）。</span>';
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
      const id = b.dataset.id;
      closeCollect();
      if (state.mode !== 'explore') setMode('explore').then(() => openDetail(id));
      else openDetail(id);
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

  // ---------- navigation chooser (v0.4.1) ----------
  const NAV_PREF_KEY = 'cartrip.nav.v1';
  const NAV_MODES = [
    { k: 'driving', emoji: '🚗', label: '自駕' },
    { k: 'transit', emoji: '🚌', label: '公共交通' },
    { k: 'walking', emoji: '🚶', label: '步行' },
  ];
  const NAV_APPS = [
    { k: 'google', emoji: '🗺️', label: 'Google 地圖', desc: '帶 travelmode 路線模式' },
    { k: 'amap', emoji: '🧭', label: '高德地圖', desc: '手機可調起 App（WGS-84→GCJ-02）' },
    { k: 'apple', emoji: '🍎', label: 'Apple 地圖', desc: 'iPhone 內置地圖' },
  ];
  function loadNavPref() {
    try {
      const p = JSON.parse(localStorage.getItem(NAV_PREF_KEY) || 'null');
      return p && typeof p === 'object' ? p : {};
    } catch (e) { return {}; }
  }
  function saveNavPref(p) {
    try { localStorage.setItem(NAV_PREF_KEY, JSON.stringify(p)); } catch (e) { /* 私密模式／配額滿：只影響記住預設 */ }
  }
  function _gcjLat(x, y) {
    let r = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
    r += (20 * Math.sin(6 * x * Math.PI) + 20 * Math.sin(2 * x * Math.PI)) * 2 / 3;
    r += (20 * Math.sin(y * Math.PI) + 40 * Math.sin(y / 3 * Math.PI)) * 2 / 3;
    r += (160 * Math.sin(y / 12 * Math.PI) + 320 * Math.sin(y * Math.PI / 30)) * 2 / 3;
    return r;
  }
  function _gcjLng(x, y) {
    let r = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
    r += (20 * Math.sin(6 * x * Math.PI) + 20 * Math.sin(2 * x * Math.PI)) * 2 / 3;
    r += (20 * Math.sin(x * Math.PI) + 40 * Math.sin(x / 3 * Math.PI)) * 2 / 3;
    r += (150 * Math.sin(x / 12 * Math.PI) + 300 * Math.sin(x / 30 * Math.PI)) * 2 / 3;
    return r;
  }
  // WGS-84 → GCJ-02（高德用；香港都適用，標準 eviltransform 公式）
  function wgs2gcj(lat, lng) {
    const a = 6378245.0, ee = 0.00669342162296594323;
    let dLat = _gcjLat(lng - 105.0, lat - 35.0), dLng = _gcjLng(lng - 105.0, lat - 35.0);
    const radLat = lat / 180.0 * Math.PI;
    let magic = Math.sin(radLat);
    magic = 1 - ee * magic * magic;
    const sqrtMagic = Math.sqrt(magic);
    dLat = (dLat * 180.0) / ((a * (1 - ee)) / (magic * sqrtMagic) * Math.PI);
    dLng = (dLng * 180.0) / (a / sqrtMagic * Math.cos(radLat) * Math.PI);
    return [lat + dLat, lng + dLng];
  }
  function navUrl(app, mode, dest) {
    const lat = Number(dest.lat), lng = Number(dest.lng);
    const name = String(dest.name || '目的地').replace(/,/g, ' ');
    if (app === 'amap') {
      const g = wgs2gcj(lat, lng);
      const am = mode === 'driving' ? 'car' : mode === 'transit' ? 'bus' : 'walk';
      return `https://uri.amap.com/navigation?from=&to=${g[1].toFixed(6)},${g[0].toFixed(6)},${encodeURIComponent(name)}&mode=${am}&callnative=1&src=cartrip-hk`;
    }
    if (app === 'apple') {
      const fl = mode === 'driving' ? 'd' : mode === 'transit' ? 'r' : 'w';
      return `https://maps.apple.com/?daddr=${lat},${lng}&dirflg=${fl}`;
    }
    return `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}&travelmode=${mode}`;
  }
  function openNavChooser(dest) {
    const lat = Number(dest.lat), lng = Number(dest.lng);
    if (!isFinite(lat) || !isFinite(lng)) { toast('呢個地點未有座標，帶唔到去', 'info'); return; }
    const pref = loadNavPref();
    const mode = NAV_MODES.some(x => x.k === pref.mode) ? pref.mode : (dest.kind === 'trail' ? 'transit' : 'driving');
    const app = NAV_APPS.some(x => x.k === pref.app) ? pref.app : 'google';
    state.navChoice = { lat, lng, name: String(dest.name || '目的地'), kind: dest.kind || 'spot', mode, app };
    const destNote = state.navChoice.kind === 'trail' ? '路線起點' : state.navChoice.kind === 'cp' ? '官方代表點' : '';
    const body = `<div class="nav-dest"><b>${esc(state.navChoice.name)}</b><span>目的地${destNote ? '（' + destNote + '）' : ''}</span></div>
      <div class="nav-sec"><span class="nav-label">出行方式</span>
        <div class="nav-modes" role="group" aria-label="出行方式">
          ${NAV_MODES.map(m => `<button type="button" class="nav-opt${m.k === mode ? ' active' : ''}" data-nav-mode="${m.k}" aria-pressed="${m.k === mode}">${m.emoji} ${m.label}</button>`).join('')}
        </div>
      </div>
      <div class="nav-sec"><span class="nav-label">導航 App</span>
        <div class="nav-apps" role="group" aria-label="導航 App">
          ${NAV_APPS.map(a => `<button type="button" class="nav-app${a.k === app ? ' active' : ''}" data-nav-app="${a.k}" aria-pressed="${a.k === app}"><b>${a.emoji} ${a.label}</b><span>${a.desc}</span></button>`).join('')}
        </div>
      </div>
      <p class="nav-hint">所選出行方式會帶入導航 App；亦會記住今次選擇做下次預設。起點用你而家位置（手機 App 支援；電腦版可能要自己揀起點）。高德地圖會先將 WGS-84 座標轉做 GCJ-02。</p>`;
    showModal({ title: '🧭 帶我去', body, actions: [
      { label: '取消', onClick: closeModal },
      { label: '開始導航', primary: true, onClick: startNavigation },
    ] });
    $$('[data-nav-mode]', els.modal).forEach(b => b.addEventListener('click', () => {
      state.navChoice.mode = b.dataset.navMode;
      $$('[data-nav-mode]', els.modal).forEach(x => {
        const on = x === b;
        x.classList.toggle('active', on);
        x.setAttribute('aria-pressed', String(on));
      });
    }));
    $$('[data-nav-app]', els.modal).forEach(b => b.addEventListener('click', () => {
      state.navChoice.app = b.dataset.navApp;
      $$('[data-nav-app]', els.modal).forEach(x => {
        const on = x === b;
        x.classList.toggle('active', on);
        x.setAttribute('aria-pressed', String(on));
      });
    }));
  }
  function startNavigation() {
    const c = state.navChoice;
    if (!c) { closeModal(); return; }
    const url = navUrl(c.app, c.mode, c);
    saveNavPref({ mode: c.mode, app: c.app });
    closeModal();
    const appLbl = (NAV_APPS.find(x => x.k === c.app) || {}).label || c.app;
    const modeLbl = (NAV_MODES.find(x => x.k === c.mode) || {}).label || c.mode;
    toast(`用 ${appLbl} 開緊（${modeLbl}）…`, 'info', 2200);
    let w = null;
    try {
      w = window.open(url, '_blank');
      if (w) { try { w.opener = null; } catch (e) {} }
    } catch (e) { /* fallback 下面 */ }
    if (!w) window.location.href = url;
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
  function drawUserLocation(la, lo, acc) {
    if (!state.map) return;
    if (state.locateLayer) { state.locateLayer.remove(); state.locateLayer = null; }
    const g = L.layerGroup();
    L.circle([la, lo], { radius: Math.min(Math.max(acc || 50, 30), 2000), color: '#2a6f9e', weight: 1, fillColor: '#2a6f9e', fillOpacity: 0.08, interactive: false }).addTo(g);
    L.marker([la, lo], {
      icon: L.divIcon({ className: '', html: '<div class="you-dot"></div>', iconSize: [16, 16], iconAnchor: [8, 8] }),
      interactive: false, keyboard: false,
    }).addTo(g);
    g.addTo(state.map);
    state.locateLayer = g;
  }
  function locateMe() {
    if (!('geolocation' in navigator)) { toast('呢個瀏覽器唔支援定位', 'info'); return; }
    els.locateBtn.disabled = true;
    navigator.geolocation.getCurrentPosition(pos => {
      els.locateBtn.disabled = false;
      const la = pos.coords.latitude, lo = pos.coords.longitude, acc = pos.coords.accuracy || 0;
      drawUserLocation(la, lo, acc);
      if (state.mode === 'park') {
        closeDetail();
        state.suppressCenterUntil = Date.now() + 800;
        state.map.setView([la, lo], Math.max(state.map.getZoom(), 15), { animate: false });
        state.parkCenter = { lat: la, lng: lo };
        state.parkCenterLabel = '你嘅位置';
        renderParkList();
      } else if (state.mode === 'country') {
        state.suppressCenterUntil = Date.now() + 800;
        state.map.setView([la, lo], Math.max(state.map.getZoom(), 12), { animate: false });
        state.cpCenter = { lat: la, lng: lo };
        state.cpCenterLabel = '你嘅位置';
        renderCpList();
      } else {
        const mobile = window.innerWidth < 960;
        centerOn(la, lo, { minZoom: 14, bottom: mobile ? (state.detailKind ? Math.min(window.innerHeight * 0.72, 760) : mobileBottomCover()) : 0, right: mobile ? 0 : 416 });
      }
      toast(`📍 你而家喺呢度（誤差約 ±${Math.round(acc)} 米）`, 'info', 2800);
    }, err => {
      els.locateBtn.disabled = false;
      toast('◎ ' + (err && err.code === 1 ? '你未允許定位權限' : '暫時定位唔到'), 'info', 2800);
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }
  // 「📍 我附近」（泊車模式）：用 geolocation 排最近泊車點
  function locateNearPark() {
    if (!('geolocation' in navigator)) { toast('呢個瀏覽器唔支援定位', 'info'); return; }
    els.randomBtn.disabled = true;
    navigator.geolocation.getCurrentPosition(pos => {
      els.randomBtn.disabled = false;
      const la = pos.coords.latitude, lo = pos.coords.longitude, acc = pos.coords.accuracy || 0;
      drawUserLocation(la, lo, acc);
      closeDetail();
      state.suppressCenterUntil = Date.now() + 800;
      state.map.setView([la, lo], Math.max(state.map.getZoom(), 15), { animate: false });
      state.parkCenter = { lat: la, lng: lo };
      state.parkCenterLabel = '你嘅位置';
      renderParkList();
      toast(`📍 已用你嘅位置排序（誤差約 ±${Math.round(acc)} 米）`, 'info', 2600);
    }, err => {
      els.randomBtn.disabled = false;
      toast('◎ ' + (err && err.code === 1 ? '你未允許定位權限，未能用你嘅位置排序' : '暫時定位唔到'), 'info', 2800);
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

  // ---------- sheet expand / drag ----------
  function setSheetExpanded(on) {
    state.sheetExpanded = !!on;
    // 清走拖曳時留低嘅 inline height，等 CSS class 接手做動畫
    els.sheet.style.height = '';
    els.sheet.style.transition = '';
    els.sheet.classList.remove('dragging');
    els.sheet.classList.toggle('expanded', state.sheetExpanded);
    els.expandBtn.textContent = state.sheetExpanded ? '收起清單' : '展開清單';
    els.expandBtn.setAttribute('aria-expanded', String(state.sheetExpanded));
    els.sheetHandle.setAttribute('aria-label', state.sheetExpanded ? '收起清單' : '展開清單');
  }
  function sheetBounds() {
    const vh = window.innerHeight;
    const minH = Math.max(300, Math.round(vh * 46 / 100));
    const maxH = Math.max(minH, Math.round(vh * 84 / 100));
    return { minH, maxH };
  }
  // 手機：可以由把手／清單標題列向上拉開、向下拉返（跟手高度，放手自動吸附）
  function bindSheetDrag() {
    const targets = [els.sheetHandle, els.sheet.querySelector('.list-head')].filter(Boolean);
    targets.forEach(t => {
      t.addEventListener('pointerdown', e => {
        if (window.innerWidth >= 960) return;              // 桌面右側 panel 固定高度，唔拖
        if (e.pointerType === 'mouse' && e.button !== 0) return;
        if (t !== els.sheetHandle && e.target.closest('button')) return; // 標題列嘅「展開清單」照常點擊
        const H = sheetBounds();
        const startY = e.clientY;
        const startH = els.sheet.getBoundingClientRect().height;
        const id = e.pointerId;
        let moved = false;
        let curH = startH;
        try { t.setPointerCapture(id); } catch (err) { /* 舊瀏覽器冇 pointer capture 都照拖 */ }
        els.sheet.classList.add('dragging');
        els.sheet.style.transition = 'none';
        els.sheet.style.height = startH + 'px';
        const onMove = ev => {
          if (ev.pointerId !== id) return;
          const dy = startY - ev.clientY;                  // 向上拉 = 正數
          if (!moved && Math.abs(dy) < 12) return;         // 未算拖（手指抖動），留返俾 tap
          moved = true;
          if (ev.cancelable) ev.preventDefault();
          curH = Math.min(H.maxH, Math.max(H.minH, startH + dy));
          els.sheet.style.height = curH + 'px';
        };
        const finish = ev => {
          if (ev.pointerId !== id) return;
          t.removeEventListener('pointermove', onMove);
          t.removeEventListener('pointerup', finish);
          t.removeEventListener('pointercancel', finish);
          try { t.releasePointerCapture(id); } catch (err) { /* ignore */ }
          els.sheet.classList.remove('dragging');
          state.sheetDragAt = Date.now();                  // 之後 450ms 內嘅 click 唔好再 toggle 一次
          const cancelled = ev.type === 'pointercancel';
          if (cancelled) {
            els.sheet.style.transition = '';
            els.sheet.style.height = '';
            return;
          }
          if (!moved) {
            els.sheet.style.transition = '';
            els.sheet.style.height = '';
            setSheetExpanded(!state.sheetExpanded);
            return;
          }
          const expand = curH > (H.minH + H.maxH) / 2;
          els.sheet.style.transition = '';
          setSheetExpanded(expand);
        };
        t.addEventListener('pointermove', onMove);
        t.addEventListener('pointerup', finish);
        t.addEventListener('pointercancel', finish);
      });
    });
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
    els.modeBtns = $$('.mode-btn');
    els.searchInput = document.getElementById('searchInput');
    els.searchClear = document.getElementById('searchClear');

    const toggleSheet = () => {
      if (Date.now() - (state.sheetDragAt || 0) < 450) return; // 拖完／tap 完嘅 click 唔重複 toggle
      setSheetExpanded(!state.sheetExpanded);
    };
    els.sheetHandle.addEventListener('click', toggleSheet);
    els.expandBtn.addEventListener('click', toggleSheet);
    bindSheetDrag();

    els.modeBtns.forEach(b => b.addEventListener('click', () => {
      clearSearch({ silent: true }); // 手動轉模式：清走搜尋，睇返新模式全部
      setMode(b.dataset.mode);
    }));
    els.searchInput.addEventListener('input', onSearchInput);
    els.searchInput.addEventListener('search', () => { if (!els.searchInput.value) { state.squery = ''; els.searchClear.hidden = true; refreshModeView(); } });
    els.searchClear.addEventListener('click', () => {
      clearSearch();
      els.searchInput.focus({ preventScroll: true });
    });

    els.catChips.addEventListener('click', e => {
      const b = e.target.closest('button[data-cat]');
      if (!b) return;
      if (state.mode === 'park') {
        state.pfilter.type = b.dataset.cat;
        renderChips();
        rebuildParkMarkers();
        renderParkList();
      } else if (state.mode === 'country') {
        state.cfilter.type = b.dataset.cat;
        renderChips();
        renderCpList();
      } else if (state.mode === 'trail') {
        state.tfilter.type = b.dataset.cat;
        renderChips();
        renderTrailLayer();
        renderTrailList();
      } else if (state.mode === 'sport') {
        state.sfilter.kind = b.dataset.cat;
        renderChips();
        rebuildSportMarkers();
        renderSportList();
        if (state.sfilter.kind === 'cycling') {
          ensureCycleNetwork({ fit: true });
        } else if (state.cycleLayer && state.map.hasLayer(state.cycleLayer)) {
          state.map.removeLayer(state.cycleLayer);
        }
      } else {
        state.filter.cat = b.dataset.cat;
        renderChips();
        applyFilters({ fit: true });
      }
    });
    els.driveChip.addEventListener('click', () => {
      if (state.mode === 'park') {
        state.pfilter.live = !state.pfilter.live;
        els.driveChip.setAttribute('aria-pressed', String(state.pfilter.live));
        if (state.pfilter.live && !state.parkLive.at) {
          getParkLive(false).then(onParkLiveReady).catch(() => {});
        }
        rebuildParkMarkers();
        renderParkList();
      } else {
        state.filter.drive = !state.filter.drive;
        els.driveChip.setAttribute('aria-pressed', String(state.filter.drive));
        applyFilters({ fit: true });
      }
    });
    els.districtSel.addEventListener('change', () => {
      const v = els.districtSel.value;
      if (state.mode === 'park') {
        state.pfilter.district = v;
        rebuildParkMarkers();
        renderParkList();
      } else if (state.mode === 'country') {
        state.cfilter.district = v;
        renderCpList();
      } else if (state.mode === 'trail') {
        state.tfilter.diff = v;
        renderTrailLayer();
        renderTrailList();
      } else if (state.mode === 'sport') {
        state.sfilter.district = v;
        rebuildSportMarkers();
        renderSportList();
      } else {
        state.filter.district = v;
        applyFilters({ fit: true });
      }
    });
    els.randomBtn.addEventListener('click', () => {
      if (state.mode === 'park') locateNearPark();
      else if (state.mode === 'country') locateNearCp();
      else if (state.mode === 'trail') locateNearTrails();
      else if (state.mode === 'sport') locateNearSport();
      else randomPick();
    });
    els.spotList.addEventListener('click', e => {
      const ext = e.target.closest('[data-ext-search]');
      if (ext) {
        const q = state.squery.trim();
        if (q) {
          const url = extSearchUrl(ext.dataset.extSearch, q);
          const w = window.open(url, '_blank');
          if (w) { try { w.opener = null; } catch (err) {} }
          else location.href = url;
        }
        return;
      }
      const cf = e.target.closest('[data-cycle-fit]');
      if (cf) { fitCycleNetwork(); renderSportList(); return; }
      const sm = e.target.closest('[data-search-mode]');
      if (sm) {
        const keep = state.squery;
        setMode(sm.dataset.searchMode).then(() => {
          state.squery = keep;
          if (els.searchInput) els.searchInput.value = keep;
          if (els.searchClear) els.searchClear.hidden = !keep;
          refreshModeView();
        });
        return;
      }
      if (e.target.closest('[data-search-clear]')) {
        clearSearch();
        return;
      }
      const pb = e.target.closest('.card[data-park]');
      if (pb) {
        const raw = pb.dataset.park || '';
        const i = raw.indexOf('|');
        if (i > 0) openParkDetail(raw.slice(0, i), raw.slice(i + 1));
        return;
      }
      const cb = e.target.closest('.card[data-cp]');
      if (cb) { openCpDetail(cb.dataset.cp); return; }
      const tb = e.target.closest('.card[data-trail]');
      if (tb) { openTrailDetail(tb.dataset.trail); return; }
      const sb = e.target.closest('.card[data-sport]');
      if (sb) { openSportDetail(sb.dataset.sport); return; }
      const b = e.target.closest('.card[data-id]');
      if (b) openDetail(b.dataset.id);
    });
    els.detail.addEventListener('click', e => {
      const nb = e.target.closest('[data-nav-lat]');
      if (!nb) return;
      openNavChooser({ lat: nb.dataset.navLat, lng: nb.dataset.navLng, name: nb.dataset.navName, kind: nb.dataset.navKind });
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
    updateModeUI();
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
      window.__cartrip = state; // 驗證／除錯用（唯讀狀態；唔影響功能）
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
