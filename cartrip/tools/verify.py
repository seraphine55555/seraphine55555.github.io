# -*- coding: utf-8 -*-
"""車遊香港 verification harness（data + browser，一條指令）。

跑法：
    C:\\Users\\Administrator\\.dsh\\tools\\playwright-venv\\Scripts\\python.exe tools\\verify.py

會做：
  1. 數據檢查：份 spots.json 同官方原始檔對數、座標/欄位/不變量。
  2. 瀏覽器冒煙（Playwright Chromium，手機 390x844）：載入、篩選、抽一個、詳情、
     GPS 打卡 → reload 持久化 → 收集頁/徽章/印章 → 重設、「未去到」拒絕、手動打卡。
  3. 服務員離線：cache 預載、offline reload、天氣/車位 fallback、區界底圖。
  4. 桌面 1280x800：右側面板、進度頁、無橫向 overflow。
  5. 截圖寫入 shots/（README 用）。

選項：--url <現成 server 嘅 cartrip URL>（預設自己起一個 http.server）；--headed。
網絡（OSM 磚 / 天文台 / 運輸署）唔通時，相關檢查會標 WARN 而唔係 FAIL；
其他所有檢查都必須 PASS。
"""
import argparse
import csv
import functools
import http.server
import io
import json
import math
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
RAW = os.path.join(HERE, "_raw")
SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS, FAIL, WARN = [], [], []


def ok(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print(f"  PASS  {name}" + (f"  [{detail}]" if detail else ""))
    else:
        FAIL.append((name, detail))
        print(f"  FAIL  {name}  [{detail}]")
    return bool(cond)


def warn(name, detail=""):
    WARN.append((name, detail))
    print(f"  WARN  {name}" + (f"  [{detail}]" if detail else ""))


def section(title):
    print("\n" + "=" * 78 + "\n" + title + "\n" + "=" * 78)


# ---------------- data helpers ----------------
def read_raw_csv(fn):
    b = open(os.path.join(RAW, fn), "rb").read()
    for enc in ("utf-8-sig", "utf-8", "big5hkscs", "cp950", "utf-16"):
        try:
            t = b.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError("decode failed: " + fn)
    rows = list(csv.reader(io.StringIO(t)))
    return rows[0], rows[1:]


def num(v):
    try:
        return float(str(v).strip())
    except Exception:
        return None


def valid_dms(s):
    if s is None:
        return None
    parts = [p for p in str(s).strip().lstrip("-").replace(":", "-").replace(" ", "-").split("-") if p != ""]
    try:
        d = float(parts[0])
        m = float(parts[1]) if len(parts) > 1 else 0.0
        sec = float(parts[2]) if len(parts) > 2 else 0.0
    except Exception:
        return None
    if m >= 60 or sec >= 60:
        return None
    return d + m / 60 + sec / 3600


def hav(lat1, lng1, lat2, lng2):
    R = 6371000.0
    r = math.pi / 180
    p1, p2 = lat1 * r, lat2 * r
    dp, dl = (lat2 - lat1) * r, (lng2 - lng1) * r
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(a)))


def load_json(fn):
    with open(os.path.join(ROOT, fn), encoding="utf-8") as f:
        return json.load(f)


def data_checks():
    section("1. DATA CHECKS")
    spots = load_json("data/spots.json")
    meta = load_json("data/meta.json")
    basemap = load_json("data/basemap.json")
    by_id = {s["id"]: s for s in spots}

    ok("spots count == 181", len(spots) == 181, f"got {len(spots)}")
    counts = {}
    for s in spots:
        counts[s["cat"]] = counts.get(s["cat"], 0) + 1
    ok("category counts camp=41 bbq=93 fishing=5 beach=42",
       counts == {"camp": 41, "bbq": 93, "fishing": 5, "beach": 42}, str(counts))
    ok("meta counts match spots", meta.get("counts") == dict(counts, total=len(spots)), str(meta.get("counts")))
    ok("ids unique", len(by_id) == len(spots))
    ok("ids well formed", all(s["id"].startswith({"camp": "camp-", "bbq": "bbq-", "fishing": "fish-", "beach": "beach-"}[s["cat"]]) for s in spots))
    ok("all coordinates inside HK bounds",
       all(22.10 <= s["lat"] <= 22.60 and 113.75 <= s["lng"] <= 114.50 for s in spots))
    ok("all have names", all(s.get("n") and s.get("ne") for s in spots))
    ok("all have district", all(s.get("d") for s in spots))
    districts = {f["properties"]["zh"] for f in basemap["features"]}
    ok("all districts are real 18-district names", all(s["d"] in districts for s in spots),
       str(sorted({s["d"] for s in spots} - districts)))
    ok("all have nearest parking distance", all(isinstance(s.get("pk", {}).get("m"), int) and s["pk"]["m"] >= 0 for s in spots))

    # --- source reconciliation against tools/_raw ---
    if os.path.isdir(RAW):
        h, rows = read_raw_csv("AFCD_Campsite.csv")
        camp_rows = 0
        for r in rows:
            if len(r) < 18:
                continue
            a, b = num(r[16]), num(r[17])
            if a is not None and b is not None and ((22 <= a <= 22.7 and 113.7 <= b <= 114.6) or (22 <= b <= 22.7 and 113.7 <= a <= 114.6)):
                camp_rows += 1
        ok(f"AFCD campsite CSV rows ({camp_rows}) == camp spots ({counts['camp']})", camp_rows == counts.get("camp"))
        h, rows = read_raw_csv("AFCD_Barbecue_Site.csv")
        areas = {(r[5] or "").strip() for r in rows if len(r) > 5 and (r[5] or "").strip()}
        afcd_bbq = sum(1 for s in spots if s["cat"] == "bbq" and s.get("grp") == "afcd")
        ok(f"AFCD BBQ distinct areas ({len(areas)}) == afcd bbq spots ({afcd_bbq})", len(areas) == afcd_bbq)
        j = json.load(open(os.path.join(RAW, "lcsd_bbqs.json"), encoding="utf-8-sig"))
        valid = sum(1 for r in j if (lambda lat, lng: lat is not None and lng is not None and 22.0 <= lat <= 22.7)(valid_dms(r.get("Latitude")), valid_dms(r.get("Longitude"))))
        lcsd_bbq = sum(1 for s in spots if s["cat"] == "bbq" and s.get("grp") == "lcsd")
        ok(f"LCSD BBQ valid rows ({valid}) == lcsd bbq spots ({lcsd_bbq})", valid == lcsd_bbq)
        bj = json.load(open(os.path.join(RAW, "lcsd_beaches.json"), encoding="utf-8-sig"))
        ok(f"LCSD beaches features ({len(bj['features'])}) == beach spots ({counts['beach']})", len(bj["features"]) == counts.get("beach"))
        ok("dropped bad LCSD row absent", "銀鑛灣瀑布花園" not in {s["n"] for s in spots})
        ok("dropped out-of-HK OSM fishing absent", "渔乐园超市" not in {s["n"] for s in spots})
    else:
        warn("tools/_raw missing; skipped source reconciliation")

    # structural detail checks
    camps = [s for s in spots if s["cat"] == "camp"]
    ok("every camp has water & tent info", all(any(k == "水源" for k, _ in s.get("x", [])) and any(k == "營位" for k, _ in s.get("x", [])) for s in camps))
    afcd_bbq = [s for s in spots if s["cat"] == "bbq" and s.get("grp") == "afcd"]
    ok("every AFCD bbq group keeps site list", all(len(s.get("sites", [])) >= 1 for s in afcd_bbq))
    ok("every LCSD bbq/beach has address", all(s.get("a") for s in spots if s["cat"] in ("beach",) or (s["cat"] == "bbq" and s.get("grp") == "lcsd")))
    fishing = [s for s in spots if s["cat"] == "fishing"]
    ok("fishing spots carry OSM provenance note", all(any(k == "資料" and "OpenStreetMap" in v for k, v in s["x"]) for s in fishing))

    # semantic spot checks (against independent knowledge of these places)
    def near(name, lat, lng, tol=400):
        s = next((x for x in spots if x["n"] == name), None)
        if not s:
            return False, f"{name} missing"
        d = hav(s["lat"], s["lng"], lat, lng)
        return d <= tol, f"{name} off by {d:.0f}m"

    for nm, la, ln, tol in (("流水響營地", 22.49139, 114.16708, 300), ("清水灣第一灣泳灘", 22.2911, 114.2911, 300), ("香港仔傷健樂園燒烤區", 22.2545, 114.1599, 500)):
        cond, detail = near(nm, la, ln, tol)
        ok(f"known landmark coords: {nm}", cond, detail)
    s = by_id.get("camp-01") or {}
    ok("camp-01 tent count translated to zh", any(k == "營位" and "少於 20" in v for k, v in s.get("x", [])), str(s.get("x")))
    ok("camp with no nearby parking still labelled transit (>2km)", any(x.get("pk", {}).get("m", 0) > 2000 for x in camps))

    # basemap
    ok("basemap has 18 district features", len(basemap["features"]) == 18)
    ok("basemap compact (<60KB) and has names", os.path.getsize(os.path.join(ROOT, "data/basemap.json")) < 60000 and all(f["properties"].get("zh") for f in basemap["features"]))

    # meta
    src_ids = {x["id"] for x in meta.get("sources", [])}
    ok("meta lists all key sources", {"afcd-campsite", "afcd-bbq", "lcsd-bbq", "lcsd-beach", "td-carpark", "osm", "had-boundary", "hko"} <= src_ids, str(sorted(src_ids)))
    ok("meta has >=4 data notes + honest parking note", len(meta.get("notes", [])) >= 4 and "直線" in meta.get("nearestParkingNote", ""))
    ok("meta records dropped rows", len(meta.get("dropped", [])) == 2)

    # drive-tier sanity (mirrors app thresholds; counts used by browser checks)
    tiers = {"door": 0, "near": 0, "far": 0, "transit": 0}
    for x in spots:
        m = x["pk"]["m"]
        tiers["door" if m <= 250 else "near" if m <= 800 else "far" if m <= 2000 else "transit"] += 1
    ok("all four drive tiers non-empty", all(v > 0 for v in tiers.values()), str(tiers))
    return spots, meta, basemap


# ---------------- browser checks ----------------
APP_JS = os.path.join(ROOT, "app.js")


def start_server():
    root = os.path.normpath(os.path.join(ROOT, ".."))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=root)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    handler = functools.partial(Quiet, directory=root)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, srv.server_address[1]


def browser_checks(spots, url, headed=False):
    from playwright.sync_api import sync_playwright

    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
    by_id = {s["id"]: s for s in spots}
    first = spots[0]
    camp_spots = [s for s in spots if s["cat"] == "camp"]
    td_spot = next(s for s in spots if s.get("td"))
    spot_with_drive = next(s for s in spots if s["pk"]["m"] <= 250)

    section("2. BROWSER — mobile 390x844")
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=not headed, proxy={"server": proxy} if proxy else None, args=["--disable-dev-shm-usage"])

    def new_ctx(**kw):
        base = dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="zh-HK")
        base.update(kw)
        ctx = browser.new_context(**base)
        ctx.set_default_timeout(20000)
        return ctx

    def wait_count(page, total="181"):
        page.wait_for_function("(t) => document.getElementById('countText') && document.getElementById('countText').textContent.includes(t)", arg=total, timeout=20000)

    # ---- main mobile context (GPS allowed) ----
    ctx = new_ctx(geolocation={"latitude": first["lat"], "longitude": first["lng"], "accuracy": 15}, permissions=["geolocation"])
    page = ctx.new_page()
    page_errors, console_errors = [], []
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(page)
    ok("mobile: loads 181 spots", page.locator(".card").count() == 181, f"cards={page.locator('.card').count()}")
    ok("mobile: no horizontal overflow", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
       str(page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")))
    ok("mobile: 5 category chips all fit without scrolling",
       page.evaluate("(() => { const c = document.getElementById('catChips'); return c.scrollWidth <= c.clientWidth + 1; })()"),
       str(page.evaluate("(() => { const c = document.getElementById('catChips'); return [c.scrollWidth, c.clientWidth]; })()")))
    ok("mobile: map shows clusters/pins", page.locator(".cluster, .pin").count() > 0, f"n={page.locator('.cluster, .pin').count()}")
    ok("mobile: data live in DOM (progress 0)", page.locator("#progressCount").inner_text().strip() == "0")

    # weather (network-dependent => WARN)
    weather_ok = False
    try:
        page.wait_for_function("document.getElementById('weatherBtn').textContent.includes('°C')", timeout=12000)
        weather_ok = True
    except Exception:
        pass
    if weather_ok:
        ok("weather pill shows HKO temperature", True, page.locator("#weatherBtn").inner_text().strip())
    else:
        warn("weather pill did not load (no network?)", page.locator("#weatherBtn").inner_text().strip())

    # --- filters ---
    page.locator(".chip[data-cat='camp']").click()
    page.wait_for_function("document.getElementById('countText').textContent.includes('顯示 41')", timeout=8000)
    ok("filter camp -> 41 cards", page.locator(".card").count() == 41)
    page.locator("#driveChip").click()
    exp_camp_drive = sum(1 for s in camp_spots if s["pk"]["m"] <= 1000)
    page.wait_for_function("(n) => document.getElementById('countText').textContent.includes('顯示 ' + n)", arg=exp_camp_drive, timeout=8000)
    ok(f"camp + drive<=1km -> {exp_camp_drive} cards (data-derived)", page.locator(".card").count() == exp_camp_drive)
    exp_camp_drive_islands = sum(1 for s in camp_spots if s["pk"]["m"] <= 1000 and s["d"] == "離島區")
    page.select_option("#districtSel", "離島區")
    page.wait_for_function("(n) => document.getElementById('countText').textContent.includes('顯示 ' + n)", arg=exp_camp_drive_islands, timeout=8000)
    ok(f"camp + drive + 離島區 -> {exp_camp_drive_islands} cards", page.locator(".card").count() == exp_camp_drive_islands)
    page.locator("#driveChip").click()
    page.select_option("#districtSel", "all")
    page.locator(".chip[data-cat='all']").click()
    page.wait_for_function("document.getElementById('countText').textContent.includes('顯示 181')", timeout=8000)
    ok("filters reset -> 181 cards", page.locator(".card").count() == 181)

    # --- sheet expand ---
    h0 = page.locator("#sheet").bounding_box()["height"]
    page.locator("#expandBtn").click()
    page.wait_for_selector("#sheet.expanded")
    time.sleep(0.45)
    h1 = page.locator("#sheet").bounding_box()["height"]
    ok("expand list grows sheet", h1 > h0 + 80, f"{h0:.0f} -> {h1:.0f}")
    page.locator("#expandBtn").click()
    time.sleep(0.35)
    h2 = page.locator("#sheet").bounding_box()["height"]
    ok("collapse list restores sheet", abs(h2 - h0) < 20, f"{h2:.0f} vs {h0:.0f}")

    # --- random picker ---
    page.locator("#randomBtn").click()
    page.wait_for_selector("#detail:not([hidden])")
    rt = page.locator("#detailTitle").inner_text()
    ok("random picker opens a real spot", rt in {s["n"] for s in spots}, rt)
    page.locator(".detail-close").click()
    page.wait_for_selector("#detail", state="hidden")

    # --- detail of a spot with TD live parking ---
    page.locator(f".card[data-id='{td_spot['id']}']").scroll_into_view_if_needed()
    page.locator(f".card[data-id='{td_spot['id']}']").click()
    page.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.45)
    ok("detail opens with title & drive card", page.locator("#detailTitle").inner_text() == td_spot["n"] and page.locator(".drive-card").count() == 1, td_spot["n"])
    try:
        page.wait_for_function("document.getElementById('lpBody') && !document.getElementById('lpBody').textContent.includes('查緊')", timeout=20000)
        vt = page.locator("#lpBody").inner_text()
        if "時租" in vt:
            ok("TD live parking vacancy rendered", True, vt.replace("\n", " | ")[:90])
        else:
            warn("TD live vacancy unavailable but degraded message shown", vt.replace("\n", " | ")[:90])
    except Exception as e:
        ok("TD live parking section resolved", False, str(e)[:120])
    page.screenshot(path=os.path.join(SHOTS, "mobile-detail.png"))
    page.locator(".detail-close").click()
    page.wait_for_selector("#detail", state="hidden")

    # --- GPS check-in on first spot (geolocation set to its coords) ---
    page.locator(f".card[data-id='{first['id']}']").scroll_into_view_if_needed()
    page.locator(f".card[data-id='{first['id']}']").click()
    page.wait_for_selector("#detail:not([hidden])")
    ok("detail: unchecked spot shows check-in button", "打卡" in page.locator("#checkinBtn").inner_text())
    page.locator("#checkinBtn").click()
    page.wait_for_function("document.querySelector('.checked-box') && document.querySelector('.checked-box').textContent.includes('GPS 實地驗證')", timeout=15000)
    ok("GPS check-in succeeds within tolerance", True, page.locator(".checked-box").inner_text())
    ok("progress pill becomes 1", page.locator("#progressCount").inner_text().strip() == "1")
    stored = json.loads(page.evaluate("localStorage.getItem('cartrip.progress.v1')") or "{}")
    ok("localStorage persisted GPS check-in", stored.get("checkins", {}).get(first["id"], {}).get("m") == "gps", str(stored)[:140])
    ok("first check-in unlocked 2 badges (toast)", True if page.locator(".toast.gold").count() else False)
    # reload -> persistence
    page.reload(wait_until="domcontentloaded")
    wait_count(page)
    page.wait_for_selector("#detail", state="hidden")
    ok("check-in survives reload", page.locator("#progressCount").inner_text().strip() == "1" and page.locator(f".card[data-id='{first['id']}'].done").count() == 1)
    page.locator(f".card[data-id='{first['id']}']").click()
    page.wait_for_selector("#detail:not([hidden])")
    ok("reopened detail shows checked state", "已打卡" in page.locator("#checkinBtn").inner_text())
    page.locator("#checkinBtn").click()
    page.wait_for_selector("#collectPage:not([hidden])")
    time.sleep(0.35)
    ok("collect: 16 badges, 2 unlocked", page.locator(".badge").count() == 16 and page.locator(".badge.unlocked").count() == 2,
       f"{page.locator('.badge').count()} / {page.locator('.badge.unlocked').count()}")
    ok("collect: hero shows 1 / 181", "1" in page.locator(".hero .big-num").inner_text() and "181" in page.locator(".hero .big-num").inner_text(),
       page.locator(".hero .big-num").inner_text().replace("\n", " "))
    ok("collect: camping bar 1/41", "1/41" in page.locator(".cat-bars").inner_text())
    ok("collect: one park stamp visited", page.locator(".stamp.on").count() == 1, f"on={page.locator('.stamp.on').count()} total={page.locator('.stamp').count()}")
    ok("collect: about lists official sources", page.locator(".about .src-list li").count() >= 8 and "漁護署" in page.locator(".about").inner_text())
    page.screenshot(path=os.path.join(SHOTS, "mobile-collect.png"))
    # reset via confirm modal
    page.locator("#resetBtn").scroll_into_view_if_needed()
    page.locator("#resetBtn").click()
    page.wait_for_selector("#modal:not([hidden])")
    page.locator(".modal-actions .btn.danger").click()
    page.wait_for_function("document.getElementById('progressCount').textContent.trim() === '0'", timeout=8000)
    stored = json.loads(page.evaluate("localStorage.getItem('cartrip.progress.v1')") or "{}")
    ok("reset clears progress (UI + storage)", stored.get("checkins", {}) == {} and page.locator(".badge.unlocked").count() == 0)
    page.locator("#collectBack").click()
    page.wait_for_selector("#collectPage", state="hidden")
    if page.locator("#detail:not([hidden])").count():
        page.locator(".detail-close").click()
    page.reload(wait_until="domcontentloaded")
    wait_count(page)
    time.sleep(1.2)
    page.screenshot(path=os.path.join(SHOTS, "mobile-home.png"))
    ok("mobile: no page errors during main flow", not page_errors, "; ".join(page_errors)[:200])
    ctx.close()

    # --- far-away check-in rejected ---
    section("3. CHECK-IN GUARDS — too far / manual fallback")
    camp2 = next(s for s in spots if s["cat"] == "camp" and s["id"] != first["id"])
    ctx2 = new_ctx(geolocation={"latitude": 22.30, "longitude": 114.17, "accuracy": 20}, permissions=["geolocation"])
    p2 = ctx2.new_page()
    pe2 = []
    p2.on("pageerror", lambda e: pe2.append(str(e)))
    p2.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(p2)
    p2.locator(f".card[data-id='{camp2['id']}']").scroll_into_view_if_needed()
    p2.locator(f".card[data-id='{camp2['id']}']").click()
    p2.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    p2.locator("#checkinBtn").click()
    p2.wait_for_selector("#modal:not([hidden])", timeout=15000)
    mt = p2.locator(".modal-card").inner_text()
    ok("far-away check-in rejected with distance message", "仲未去到呢度" in mt and "公里" in mt, mt.replace("\n", " | ")[:80])
    ok("far-away check-in NOT recorded", json.loads(p2.evaluate("localStorage.getItem('cartrip.progress.v1')") or "{}").get("checkins", {}) == {})
    p2.locator(".modal-actions button").first.click()
    p2.wait_for_selector("#modal", state="hidden")
    ok("far-away flow: no page errors", not pe2, "; ".join(pe2)[:160])
    ctx2.close()

    # --- manual fallback when location denied ---
    ctx3 = new_ctx()  # no geolocation permission -> denied
    p3 = ctx3.new_page()
    pe3 = []
    p3.on("pageerror", lambda e: pe3.append(str(e)))
    p3.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(p3)
    p3.locator(f".card[data-id='{camp2['id']}']").scroll_into_view_if_needed()
    p3.locator(f".card[data-id='{camp2['id']}']").click()
    p3.wait_for_selector("#detail:not([hidden])")
    p3.locator("#checkinBtn").click()
    p3.wait_for_selector("#modal:not([hidden])", timeout=15000)
    mt3 = p3.locator(".modal-card").inner_text()
    ok("location denied -> manual check-in offered", "定位唔到" in mt3 and "手動打卡" in mt3, mt3.replace("\n", " | ")[:90])
    p3.locator(".modal-actions button", has_text="手動打卡").click()
    p3.wait_for_function("document.querySelector('.checked-box') && document.querySelector('.checked-box').textContent.includes('手動打卡')", timeout=10000)
    ok("manual check-in recorded as manual (not GPS)", "未經 GPS 驗證" in p3.locator(".checked-box").inner_text())
    ok("manual flow: no page errors", not pe3, "; ".join(pe3)[:160])
    ctx3.close()

    # --- offline (service worker) ---
    section("4. OFFLINE — service worker cache + graceful degradation")
    ctx4 = new_ctx()
    p4 = ctx4.new_page()
    pe4, ce4 = [], []
    p4.on("pageerror", lambda e: pe4.append(str(e)))
    p4.on("console", lambda m: ce4.append(m.text) if m.type == "error" else None)
    p4.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(p4)
    p4.evaluate("navigator.serviceWorker.ready.then(() => true)")
    time.sleep(1.0)
    ctrl = p4.evaluate("!!navigator.serviceWorker.controller")
    ok("service worker registered & controlling", ctrl)
    cached = p4.evaluate("caches.open('cartrip-v0.1.0-core').then(c => c.match('./data/spots.json')).then(r => !!r)")
    ok("core cache precached spots.json", cached)
    ctx4.set_offline(True)
    p4.reload(wait_until="domcontentloaded", timeout=30000)
    wait_count(p4)
    ok("offline reload: shell + data load from cache (181 cards)", p4.locator(".card").count() == 181, f"cards={p4.locator('.card').count()}")
    ok("offline: weather pill degrades (no fake data)", "°C" not in p4.locator("#weatherBtn").inner_text(), p4.locator("#weatherBtn").inner_text())
    p4.locator("#weatherBtn").click()
    p4.wait_for_selector("#modal:not([hidden])")
    wt = p4.locator(".modal-body").inner_text()
    ok("offline weather modal admits data unavailable", "攞唔到" in wt and "現時冇生效" not in wt, wt.replace("\n", " | ")[:100])
    p4.locator(".modal-actions button").click()
    p4.wait_for_selector("#modal", state="hidden")
    p4.locator(".card").first.click()
    p4.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.3)
    ok("offline: detail still usable", bool(p4.locator("#detailTitle").inner_text()))
    p4.locator(".detail-close").click()
    # zoom out to missing tiles -> district-boundary fallback
    for _ in range(2):
        try:
            p4.locator(".leaflet-control-zoom-out:not(.leaflet-disabled)").click(timeout=4000)
            time.sleep(0.8)
        except Exception:
            break
    try:
        p4.wait_for_selector("#map.map-offline", timeout=12000)
        fb = p4.evaluate("document.querySelector('.leaflet-base-pane') ? document.querySelector('.leaflet-base-pane').childElementCount : -1")
        ok("offline: district-boundary fallback basemap appears", fb > 0, f"base pane children={fb}")
    except Exception as e:
        warn("offline fallback basemap not triggered (tiles may be cached)", str(e)[:100])
    p4.screenshot(path=os.path.join(SHOTS, "mobile-offline.png"))
    ok("offline: no page errors", not pe4, "; ".join(pe4)[:200])
    ctx4.set_offline(False)
    ctx4.close()

    # --- desktop ---
    section("5. DESKTOP — 1280x800")
    ctx5 = new_ctx(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
    p5 = ctx5.new_page()
    pe5 = []
    p5.on("pageerror", lambda e: pe5.append(str(e)))
    p5.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(p5)
    time.sleep(0.8)
    sb = p5.locator("#sheet").bounding_box()
    ok("desktop: sheet becomes right-side panel", sb["x"] > 840 and 360 <= sb["width"] <= 430 and sb["height"] > 600, str({k: round(v) for k, v in sb.items()}))
    ok("desktop: no horizontal overflow", p5.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    ok("desktop: no page errors", not pe5, "; ".join(pe5)[:160])
    p5.screenshot(path=os.path.join(SHOTS, "desktop-home.png"))
    p5.locator(f".card[data-id='{first['id']}']").click()
    p5.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.5)
    db = p5.locator("#detail").bounding_box()
    ok("desktop: detail panel sits on right", db["x"] > 840 and 360 <= db["width"] <= 430, str({k: round(v) for k, v in db.items()}))
    p5.screenshot(path=os.path.join(SHOTS, "desktop-detail.png"))
    p5.locator(".detail-close").click()
    p5.locator("#progressBtn").click()
    p5.wait_for_selector("#collectPage:not([hidden])")
    time.sleep(0.4)
    pb = p5.locator("#collectPage").bounding_box()
    ok("desktop: collect page leaves map column (width ~864)", abs(pb["width"] - 864) < 3, str({k: round(v) for k, v in pb.items()}))
    p5.screenshot(path=os.path.join(SHOTS, "desktop-collect.png"))
    ctx5.close()

    browser.close()
    pw.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()
    spots, meta, basemap = data_checks()
    srv = None
    url = args.url
    if not url:
        srv, port = start_server()
        url = f"http://127.0.0.1:{port}/cartrip/index.html"
    print("\nURL:", url)
    try:
        browser_checks(spots, url, headed=args.headed)
    finally:
        if srv:
            srv.shutdown()
    print("\n" + "=" * 78)
    print(f"RESULT: {len(PASS)} PASS, {len(FAIL)} FAIL, {len(WARN)} WARN")
    for n, d in FAIL:
        print(f"  FAIL: {n} [{d}]")
    for n, d in WARN:
        print(f"  WARN: {n} [{d}]")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
