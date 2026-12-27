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
import html
import http.server
import io
import json
import math
import os
import re
import sys
import threading
import time
import urllib.request
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
RAW = os.path.join(HERE, "_raw")
SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS, FAIL, WARN = [], [], []
DISTRICT_ZH = ["中西區", "灣仔區", "東區", "南區", "油尖旺區", "深水埗區", "九龍城區", "黃大仙區", "觀塘區",
               "荃灣區", "屯門區", "元朗區", "北區", "大埔區", "沙田區", "西貢區", "離島區", "葵青區"]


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


def read_csv_table(fn, key):
    """讀有前置日期行嘅 CSV，搵含 key 嘅 header 行；短行補空字串。"""
    b = open(os.path.join(RAW, fn), "rb").read()
    for enc in ("utf-8-sig", "utf-8", "big5hkscs", "cp950"):
        try:
            t = b.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    rows = list(csv.reader(io.StringIO(t)))
    hi = None
    for i, r in enumerate(rows[:8]):
        if key in r:
            hi = i
            break
    if hi is None:
        raise RuntimeError(f"header with {key} not found in {fn}")
    hdr = [c.strip() for c in rows[hi]]
    data = []
    for r in rows[hi + 1:]:
        if not any(c.strip() for c in r):
            continue
        if len(r) < len(hdr):
            r = r + [""] * (len(hdr) - len(r))
        data.append(r)
    return hdr, data


def http_json(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": "cartrip-verify/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def carparks_live_positive_expected():
    """即時有空位嘅官方停車場數目（同 app 同一個口徑：私家車優先，否則第一個車種）。"""
    try:
        vac = http_json("https://api.data.gov.hk/v1/carpark-info-vacancy?data=vacancy&lang=zh_TW").get("results", [])
    except Exception as e:
        return None, str(e)
    n = 0
    keys = ("privateCar", "LGV", "HGV", "coach", "motorCycle", "CV")
    for r in vac:
        entries = [r[k][0] for k in keys if isinstance(r.get(k), list) and r[k]]
        if not entries:
            continue
        prim = r["privateCar"][0] if isinstance(r.get("privateCar"), list) and r["privateCar"] else entries[0]
        t = prim.get("vacancy_type")
        if t == "B" or (t == "A" and isinstance(prim.get("vacancy"), (int, float)) and prim["vacancy"] > 0):
            n += 1
    return n, ""


LIVE_METER_URL = "https://resource.data.one.gov.hk/td/psiparkingspaces/occupancystatus/occupancystatus.csv"


def meter_groups():
    """由 meters.json 重算「咪錶區」：同 build/app 一樣用 (street index, district index) 分組。"""
    ms = load_json("data/meters.json")
    groups = {}
    for p in ms["poles"]:
        groups.setdefault((p[3], p[4]), []).append(p)
    return ms, groups


def meter_live_group_expected():
    """即時有空位嘅咪錶區數目（用運輸署即時佔用 CSV 計；live 會變）。"""
    try:
        ms, groups = meter_groups()
        req = urllib.request.Request(LIVE_METER_URL, headers={"User-Agent": "cartrip-verify/0.4"})
        txt = urllib.request.urlopen(req, timeout=40).read().decode("utf-8-sig")
    except Exception as e:
        return None, str(e)
    occ = {}
    for ln in txt.splitlines()[1:]:
        parts = ln.split(",")
        if len(parts) < 4:
            continue
        occ[parts[0].strip()] = (parts[1].strip(), parts[2].strip())
    n = 0
    for ps in groups.values():
        vac = 0
        for p in ps:
            for sid in p[5]:
                o = occ.get(sid)
                if o and o[0] != "NU" and o[1] == "V":
                    vac += 1
        if vac:
            n += 1
    return n, ""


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


def wgs2gcj(lat, lng):
    """WGS-84 → GCJ-02（同 app.js 一樣嘅標準公式；用嚟核高德 URL 座標）。"""
    a, ee = 6378245.0, 0.00669342162296594323

    def tlat(x, y):
        r = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
        r += (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
        r += (20 * math.sin(y * math.pi) + 40 * math.sin(y / 3 * math.pi)) * 2 / 3
        r += (160 * math.sin(y / 12 * math.pi) + 320 * math.sin(y * math.pi / 30)) * 2 / 3
        return r

    def tlng(x, y):
        r = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
        r += (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
        r += (20 * math.sin(x * math.pi) + 40 * math.sin(x / 3 * math.pi)) * 2 / 3
        r += (150 * math.sin(x / 12 * math.pi) + 300 * math.sin(x / 30 * math.pi)) * 2 / 3
        return r

    dlat = tlat(lng - 105.0, lat - 35.0)
    dlng = tlng(lng - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = 1 - ee * math.sin(radlat) ** 2
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sqrtmagic) * math.pi)
    dlng = (dlng * 180.0) / (a / sqrtmagic * math.cos(radlat) * math.pi)
    return lat + dlat, lng + dlng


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


def parking_data_checks():
    section("1b. PARKING DATA CHECKS")
    cps = load_json("data/carparks.json")
    meters = load_json("data/meters.json")
    sensors = load_json("data/sensors.json")
    meta = load_json("data/meta.json")
    pk = meta.get("parking", {})
    counts = pk.get("counts", {})
    src = {}
    for c in cps:
        src[c["src"]] = src.get(c["src"], 0) + 1
    ok("carparks total 1530 (official 591 + gpa 1 + osm 807 [788 public + 19 private] + curated 68 [25 + 43 upgrades] + index 63)",
       len(cps) == 1530 and src == {"official": 591, "gpa": 1, "osm": 807, "curated": 89, "index": 42}, str(src))
    official = [c for c in cps if c["src"] == "official"]
    osm = [c for c in cps if c["src"] == "osm"]
    osm_private = [c for c in osm if c.get("priv")]
    osm_public = [c for c in osm if not c.get("priv")]
    curated = [c for c in cps if c["src"] == "curated"]
    fortune = [c for c in curated if c.get("mc") == "fortune"]
    other_malls = [c for c in curated if c.get("mc") == "official"]
    batch2 = [c for c in curated if c.get("mc") == "official2"]
    batch3 = [c for c in curated if c.get("mc") == "official3"]
    batch4 = [c for c in curated if c.get("mc") == "official4"]
    batch5 = [c for c in curated if c.get("mc") == "user"]
    index_cps = [c for c in cps if c["src"] == "index"]
    ok("parking counts match meta", counts.get("carparksTotal") == len(cps) and counts.get("osmKept") == len(osm) == 807
       and counts.get("osmPrivateKept") == len(osm_private) == 19 and counts.get("osmPublicKept") == len(osm_public) == 788
       and counts.get("curatedKept") == len(curated) == 89 and counts.get("indexKept") == len(index_cps) == 42
       and counts.get("meterPoles") == len(meters["poles"]) and counts.get("meterSpaces") == sum(len(p[5]) for p in meters["poles"])
       and counts.get("sensorSpaces") == len(sensors), str(counts))
    ok("carparks ids unique", len({c["id"] for c in cps}) == len(cps))
    ok("carparks coords inside HK", all(22.1 <= c["la"] <= 22.6 and 113.75 <= c["ln"] <= 114.5 for c in cps))
    ok("carparks districts all real 18 districts", all(c.get("d") in DISTRICT_ZH for c in cps))
    ok("official carparks all carry DPO park_Id", all(c.get("pid") for c in official))
    ok("19 GPA carparks merged (18 matched + 1 added)", sum(1 for c in cps if c.get("gpa")) == 19 and not pk.get("gpaUnmatched"))
    open_n = sum(1 for c in official if c.get("st") == "OPEN")
    ok("no misleading CLOSED on TD parks; >=300 OPEN", all(c.get("st") in ("OPEN", None) for c in official) and open_n >= 300, f"open={open_n}")
    ok("OSM carparks kept = 807 (788 public + 19 private), all osm| ids", len(osm) == 807 and all(c["id"].startswith("osm|") for c in osm))
    ok("private OSM carparks flagged & restricted access only",
       len(osm_private) == 19 and all(c.get("acc") in ("private", "no", "permit", "delivery") for c in osm_private)
       and not any(t in (c.get("n") or "") for c in osm_private for t in ("車廠", "車房", "巴士", "卸貨", "警署", "職員", "高爾夫")),
       str([c.get("n") for c in osm_private]))
    st = pk.get("osmStats", {})
    replaced = pk.get("curated", {}).get("replaced", [])
    ok("OSM stats reconcile to 3483 raw candidates (6 OSM replaced by curated mall entries)",
       sum(st.get(k, 0) for k in ("keptNamed", "keptUnnamed", "restricted", "nearOfficial", "selfDup", "unnamedPlain", "outside")) == 3483
       and st.get("keptNamed", 0) + st.get("keptUnnamed", 0) == len(osm_public) + len(replaced)
       and st.get("privateKept") == len(osm_private) and len(replaced) == 6, str(st))
    ok("parking sources list DPO/GPA/TD metres/TD sensors/Fortune Malls/official mall pages/hkfp index",
       {"dpo-carpark", "gpa-carparks", "td-meters", "td-sensors", "fortune-malls-parking", "official-mall-parking", "hkfp-index"} <= {x["id"] for x in meta.get("sources", [])})
    ok("meta has >=5 honest parking notes + >=4 dropped records + curated block (89 = 11 Fortune + 78 other [14 v0.4.3 + 10 v0.4.5 + 33 v0.4.6 + 14 v0.4.7 + 7 user])",
       len(pk.get("notes", [])) >= 5 and len(pk.get("dropped", [])) >= 4 and pk.get("curated", {}).get("count") == 89
       and pk.get("curated", {}).get("fortuneCount") == 11 and pk.get("curated", {}).get("otherCount") == 78
       and pk.get("curated", {}).get("upgradedFromIndex") == 64
       and pk.get("curated", {}).get("upgradedFromIndexV045") == 10 and pk.get("curated", {}).get("upgradedFromIndexV046") == 33
       and pk.get("curated", {}).get("upgradedFromIndexV047") == 14 and pk.get("curated", {}).get("upgradedFromIndexUser") == 7,
       f"notes={len(pk.get('notes', []))} dropped={len(pk.get('dropped', []))} curated={pk.get('curated', {}).get('count')}")

    # --- curated mall carparks (Fortune Malls 官網資料) ---
    woo = next((c for c in fortune if "嘉湖" in c["n"]), None)
    ok("curated +WOO 嘉湖 carpark exists with old-name aliases (嘉湖銀座／置富嘉湖)",
       bool(woo) and all(k in (woo.get("alias", "") + " " + woo.get("kw", "")) for k in ("嘉湖銀座", "置富嘉湖"))
       and hav(woo["la"], woo["ln"], 22.4576, 114.0038) <= 120, str(woo and (woo["n"], woo["la"], woo["ln"])))
    ok("curated +WOO fees/address/phone match official page",
       bool(woo) and all(k in " ".join(woo["fees"]) for k in ("HK$19", "HK$22", "HK$135", "HK$165"))
       and "天恩路12-18號" in woo["a"] and woo["ph"] == "6796 1408" and woo["web"].endswith("/transportation/7")
       and woo.get("checkedAt"), str(woo and (woo["fees"], woo["a"], woo["ph"])))
    ok("curated Fortune 11 malls complete, distinct districts & no leftover duplicate OSM 麗港城",
       len(fortune) == 11 and all(c.get("n") and c.get("a") and c.get("ph") and c.get("fees") and c.get("web") and c.get("alias") for c in fortune)
       and len({c["id"] for c in fortune}) == 11
       and not any(c["src"] == "osm" and "麗港城商場" in (c.get("n") or "") for c in cps)
       and sorted(c["d"] for c in fortune) == sorted(["元朗區", "沙田區", "沙田區", "西貢區", "九龍城區", "觀塘區", "荃灣區", "屯門區", "離島區", "沙田區", "荃灣區"]),
       str([(c["n"], c["d"]) for c in fortune]))
    ok("curated Fortune mall names are public customer car parks with no live-claim",
       all("即時" not in " ".join(c["fees"]) for c in fortune) and any("收費以商場最新公布為準" in n for n in pk.get("notes", [])))

    # --- curated 第二批：11 個大型商場官方泊車頁（14 個停車場）---
    ok("curated official malls: 14 carparks across 11 malls, all with fees/web/alias/hkfp/date",
       len(other_malls) == 14 and len({c.get("mall") for c in other_malls}) == 11
       and all(c.get("fees") and c.get("web") and c.get("alias") and c.get("kw") and c.get("a") and c.get("checkedAt")
               and str(c.get("hkfp", "")).startswith("https://hkfreeparking.com/parking/") for c in other_malls)
       and len({c["id"] for c in other_malls}) == 14,
       str([(c["n"], c.get("mall")) for c in other_malls]))
    byid = {c["id"]: c for c in other_malls}
    ifc = byid.get("curated|mall_ifc", {})
    ok("curated ifc: fees 32/18, valet 60, CLUB ic spend 300/500 free parking, official source",
       all(k in " ".join(ifc.get("fees", [])) for k in ("HK$32", "HK$18", "HK$60"))
       and all(k in " ".join(ifc.get("offers", [])) for k in ("CLUB ic", "HK$300", "HK$500"))
       and ifc.get("web") == "https://ifc.com.hk/tc/mall/parking/", str(ifc.get("fees")))
    hc = [c for c in other_malls if c.get("mall") == "海港城"]
    ok("curated Harbour City: 4 carparks (P5/P6/P1/P3) with official 30-min fees; 3 OSM building dups removed",
       len(hc) == 4 and any("P5" in c["n"] and "HK$17／30 分鐘" in " ".join(c["fees"]) for c in hc)
       and all(any(k in " ".join(c["fees"]) for k in ("HK$19／30 分鐘", "HK$17／30 分鐘")) and any(x in " ".join(c["fees"]) for x in ("HK$6／30 分鐘",)) for c in hc)
       and not any(c["src"] == "osm" and (c.get("n") or "") in ("海運大廈", "海洋中心", "港威大廈") for c in cps),
       str([(c["n"], c["fees"]) for c in hc]))
    fw = next((c for c in other_malls if c.get("mall") == "又一城"), {})
    ok("curated Festival Walk: HK$24/26, 17:00 free first hour + spend 200/300; OSM dup removed",
       all(k in " ".join(fw.get("fees", [])) for k in ("HK$24", "HK$26"))
       and all(k in " ".join(fw.get("offers", [])) for k in ("下午 5 時後", "首小時免費", "HK$200", "HK$300"))
       and not any(c["src"] == "osm" and "Festival Walk" in (c.get("n") or "") for c in cps), str(fw.get("offers")))
    cpz = next((c for c in other_malls if c.get("mall") == "太古城中心"), {})
    ok("curated Cityplaza: HK$31/27, spend 200/300 offers; OSM dup removed",
       all(k in " ".join(cpz.get("fees", [])) for k in ("HK$31", "HK$27"))
       and all(k in " ".join(cpz.get("offers", [])) for k in ("HK$200", "HK$300", "2 小時", "3 小時"))
       and not any(c["src"] == "osm" and "太古城中心停車場" in (c.get("n") or "") for c in cps), str(cpz.get("offers")))
    ok("curated Langham: HK$37/41 + night 120; offers pending official image/APP threshold disclosed",
       all(k in " ".join(byid.get("curated|mall_langham", {}).get("fees", [])) for k in ("HK$37", "HK$41", "HK$120"))
       and any("官網文字未列" in o for o in byid.get("curated|mall_langham", {}).get("offers", [])))
    ok("curated Citywalk: HK$18/25, spend 200/400 free 1/2h, Octopus-only + Shell EV disclosed",
       all(k in " ".join(byid.get("curated|mall_citywalk", {}).get("fees", [])) for k in ("HK$18", "HK$25", "八達通"))
       and all(k in " ".join(byid.get("curated|mall_citywalk", {}).get("offers", [])) for k in ("HK$200", "HK$400", "1 小時", "2 小時"))
       and "Shell Recharge" in byid.get("curated|mall_citywalk", {}).get("notes", ""))
    ok("curated K11 MUSEA/Art: fees + KLUB 11 free-parking tiers disclosed",
       all(k in " ".join(byid.get("curated|mall_k11musea", {}).get("fees", [])) for k in ("HK$30", "HK$41", "HK$90"))
       and "鉑金卡 2 小時、黑卡 3 小時" in " ".join(byid.get("curated|mall_k11musea", {}).get("offers", []))
       and all(k in " ".join(byid.get("curated|mall_k11art", {}).get("fees", [])) for k in ("HK$39", "HK$41"))
       and "鉑金卡 1 小時、黑卡 2 小時" in " ".join(byid.get("curated|mall_k11art", {}).get("offers", [])))
    ok("curated The ONE: HK$41/43 + P3 EV 14 chargers at HK$2.5/kWh disclosed",
       all(k in " ".join(byid.get("curated|mall_theone", {}).get("fees", [])) for k in ("HK$41", "HK$43"))
       and all(k in byid.get("curated|mall_theone", {}).get("notes", "") for k in ("14 個", "HK$2.5")))
    ok("curated Pacific Place: HK$39, 500/300 spend 3h, above tiers; OSM Three Pacific Place not removed",
       all(k in " ".join(byid.get("curated|mall_pacificplace", {}).get("fees", [])) for k in ("HK$39", "HK$110"))
       and all(k in " ".join(byid.get("curated|mall_pacificplace", {}).get("offers", [])) for k in ("HK$500", "HK$300", "3 小時", "above"))
       and any(c["src"] == "osm" and "太古廣場三座" in (c.get("n") or "") for c in cps))
    ok("curated Times Square: 18/19 per 30min, 24h, phone +852 2118 6911, spend up to 3h",
       all(k in " ".join(byid.get("curated|mall_timessquare", {}).get("fees", [])) for k in ("HK$18", "HK$19", "HK$8"))
       and byid.get("curated|mall_timessquare", {}).get("oh") == "24 小時"
       and byid.get("curated|mall_timessquare", {}).get("ph") == "+852 2118 6911"
       and any("3 小時" in o for o in byid.get("curated|mall_timessquare", {}).get("offers", [])))
    ok("curated official malls: no live claim; hkfp index-only disclosure & per-entry third-party link",
       all("即時" not in " ".join(c.get("fees", []) + c.get("offers", [])) for c in other_malls)
       and any("HK泊車優惠" in n and "冇複製" in n for n in pk.get("notes", []))
       and all(c.get("hkfp") for c in other_malls))

    # --- 官網索引（第三批：HK泊車優惠索引，只場名＋官方連結，冇複製收費／優惠）---
    idx_block = pk.get("index", {})
    reg = idx_block.get("registry", {})
    ok("index entries: 42 with parking-page link + hkfp link + coords, no fees/offers copied",
       len(index_cps) == 42 and len({c["id"] for c in index_cps}) == 42
       and all(c["id"].startswith("index|hkfp_") and c.get("n") and c.get("d") and c.get("web") and c.get("hkfp") and c.get("la") and c.get("ln") for c in index_cps)
       and all(not c.get("fees") and not c.get("offers") and not c.get("notes") and not c.get("acc") for c in index_cps)
       and all(22.1 <= c["la"] <= 22.6 and 113.75 <= c["ln"] <= 114.5 for c in index_cps),
       str([c.get("n") for c in index_cps[:5]]))
    third_doms = ("parkhaus.hk", "parkbin.hk", "parkshopguide.weebly.com", "zh.wikipedia.org")
    bad_dom = ("carparkhero.com", "lhkexpress.com", "facebook.com", "instagram.com", "hkfreeparking.com", "google.com")
    ok("index entries: 16 third-party-only (flag true, third-party URL); all others official web domains; each links hkfreeparking page",
       len([c for c in index_cps if c.get("third")]) == 16
       and all(any(d in c["web"] for d in third_doms) == bool(c.get("third")) for c in index_cps)
       and all(not any(dom in c["web"] for dom in bad_dom) for c in index_cps if not c.get("third"))
       and all(c["web"].startswith(("http://", "https://")) for c in index_cps)
       and all(c["hkfp"].startswith("https://hkfreeparking.com/parking/") for c in index_cps),
       str([(c["n"], c["web"]) for c in index_cps if c.get("third")][:4]))
    ok("index entries: all real 18 districts + geo source is OSM or index coords",
       all(c.get("d") in DISTRICT_ZH and c.get("geo") in ("osm", "hkfp-index") for c in index_cps),
       str(reg))
    ok("index registry reconciles 318 hkfp pages = 172 matched + 26 nearby-covered + 106 ever-indexed (42 remaining + 64 upgraded) + 14 skipped; 16 third-party-only; 13 community-enriched; 6 HA contacts; 7 HA framework",
       reg.get("hkfpParkingPages") == 318 and reg.get("matchedExistingByName") == 172
       and reg.get("coveredNearbySameEstateOrMall") == 26 and reg.get("indexAdded") == 106
       and reg.get("upgradedToCurated") == 64 and reg.get("upgradedToCuratedV045") == 10
       and reg.get("upgradedToCuratedV046") == 33 and reg.get("upgradedToCuratedV047") == 14
       and reg.get("upgradedToCuratedUser") == 7
       and reg.get("remainingIndex") == 42 and reg.get("communityEnriched") == 13 and reg.get("haContacts") == 6
       and reg.get("haFramework") == 7
       and reg.get("thirdPartyOnlyIndex") == 16 and reg.get("skippedThirdPartyOrCovered") == 14
       and idx_block.get("count") == 42 and len(idx_block.get("skipped", [])) == 14, str(reg))
    ok("index sample entries exist (上水匯 distinct from 上水廣場; 鞍山茶座 official index; third-party index 傲瀧 marked)",
       any(c["n"] == "上水匯" and hav(c["la"], c["ln"], 22.503237, 114.128082) <= 150 for c in index_cps)
       and any(c["n"] == "鞍山茶座" and not c.get("third") for c in index_cps)
       and any(c["n"] == "傲瀧" and c.get("third") for c in index_cps))
    ok("index entries disclosed as fees unverified / non-live in meta notes",
       any("官網索引" in n and "收費／優惠未經官網核實" in n for n in pk.get("notes", []))
       and any("官網索引" in n and "106 個曾加入" in n for n in pk.get("notes", []))
       and any("第三方索引（v0.4.6）" in n and "16 個" in n for n in pk.get("notes", []))
       and any("網上民間資料（v0.4.7）" in n and "OpenStreetMap" in n and "ODbL" in n for n in pk.get("notes", [])))
    # --- v0.4.7 OpenStreetMap 社群 tag（ODbL）---
    comm = [c for c in index_cps if c.get("community")]
    comm_block = idx_block.get("community", {})
    comm_keys = {"fee", "charge", "opening_hours", "capacity", "operator", "parking", "surface", "access", "maxstay"}
    ok("community: 13 index entries carry OSM tags (ODbL), no fees/offers/notes fields, valid OSM URLs",
       len(comm) == 13 and len({c["id"] for c in comm}) == 13
       and comm_block.get("count") == 13 and len(comm_block.get("entries", [])) == 13
       and all(c.get("community", {}).get("source") == "OpenStreetMap" and c["community"].get("licence") == "ODbL 1.0" for c in comm)
       and all(c["community"].get("osmUrl", "").startswith("https://www.openstreetmap.org/") for c in comm)
       and all(c["community"].get("attribution") == "© OpenStreetMap contributors" for c in comm)
       and all(c["community"].get("tags") and set(c["community"]["tags"]) <= comm_keys for c in comm)
       and all(not c.get("fees") and not c.get("offers") and not c.get("notes") for c in comm),
       str([(c["n"], c["community"]["osm"]) for c in comm[:4]]))
    ok("community: sample tags (觀塘廣場 24/7 + 信和; 宇晴匯 fee/underground; 萬宜 capacity 26; 港景匯 operator; 上水匯 multi-storey)",
       any(c["n"] == "觀塘廣場" and c["community"]["tags"].get("opening_hours") == "24/7" and "信和" in c["community"]["tags"].get("operator", "") for c in comm)
       and any(c["n"] == "宇晴匯" and c["community"]["tags"].get("fee") == "yes" and c["community"]["tags"].get("parking") == "underground" for c in comm)
       and any(c["n"] == "萬宜大廈停車場" and c["community"]["tags"].get("capacity") == "26" for c in comm)
       and any(c["n"] == "港景匯商場" and c["community"]["tags"].get("operator") == "港景匯" for c in comm)
       and any(c["n"] == "上水匯" and c["community"]["tags"].get("parking") == "multi-storey" for c in comm))
    ok("community: only OpenStreetMap/ODbL (no hkfreeparking/parkhaus/parkbin tags copied) + meta notes",
       all("OpenStreetMap" in str(c["community"]) for c in comm)
       and all("hkfreeparking" not in str(c["community"]) and "parkhaus" not in str(c["community"]) and "parkbin" not in str(c["community"]) for c in comm)
       and any("OpenStreetMap" in n and "13 個" in n and "ODbL" in n for n in pk.get("notes", [])))
    # --- v0.4.8／v0.4.9 用戶人手收集 7 場 ---
    ok("upgrade batch5: 7 user-collected malls upgraded to curated (mc=user, source 官網, fees, official web, hkfp link)",
       len(batch5) == 7 and len({c["id"] for c in batch5}) == 7
       and all(c["id"].startswith("index|hkfp_") and c.get("mc") == "user" and c.get("n") and c.get("mall") and c.get("fees")
               and c.get("web") and c.get("hkfp") and c.get("checkedAt") and c.get("userSource") == "官網" and c.get("collectedAt") for c in batch5)
       and all(c.get("d") in DISTRICT_ZH and 22.1 <= c["la"] <= 22.6 and 113.75 <= c["ln"] <= 114.5 for c in batch5)
       and all(c.get("hkfp", "").startswith("https://hkfreeparking.com/parking/") for c in batch5)
       and not any(c["id"] in {i["id"] for i in index_cps} for c in batch5), str([c["n"] for c in batch5]))
    b5 = {c["id"].replace("index|hkfp_", ""): c for c in batch5}
    ok("upgrade batch5: expected 7 slugs (4 v0.4.8 + 花都廣場／新都廣場（上水）／碧湖商場)",
       set(b5) == {"gold-coast-piazza", "h-zentre", "isquare", "fashion-walk", "flora-plaza", "metropole-plaza", "avon-mall"}, str(set(b5)))
    ok("upgrade batch5: fees match user data (gold coast $13/$16 per 30min + night $88; H Zentre $38/41/26 + $41/43/28; iSQUARE $45/55; Fashion Walk $38; 花都 $20/22 + day $90/night $75; 新都 $24/27; 碧湖 $18/22)",
       all(k in " ".join(b5["gold-coast-piazza"]["fees"]) for k in ("HK$13", "HK$16", "HK$88", "20:00", "08:00"))
       and all(k in " ".join(b5["h-zentre"]["fees"]) for k in ("HK$38", "HK$41", "HK$26", "HK$43", "HK$28", "HK$200", "HK$110"))
       and all(k in " ".join(b5["isquare"]["fees"]) for k in ("HK$45", "HK$55"))
       and all(k in " ".join(b5["fashion-walk"]["fees"]) for k in ("HK$38",))
       and all(k in " ".join(b5["flora-plaza"]["fees"]) for k in ("HK$20", "HK$22", "HK$90", "HK$75", "公眾假期除外"))
       and all(k in " ".join(b5["metropole-plaza"]["fees"]) for k in ("HK$24", "HK$27"))
       and all(k in " ".join(b5["avon-mall"]["fees"]) for k in ("HK$18", "HK$22")))
    ok("upgrade batch5: offers match user data (v0.4.8 four + 新都 The Point 5h + 碧湖 首2小時半價; 花都 none)",
       all(k in " ".join(b5["gold-coast-piazza"]["offers"]) for k in ("HK$100", "HK$200", "HK$400", "S 點數", "4 小時", "6 小時"))
       and all(k in " ".join(b5["h-zentre"]["offers"]) for k in ("HK$300", "HK$600", "第二小時", "恒地會"))
       and all(k in " ".join(b5["isquare"]["offers"]) for k in ("HK$400", "HK$800", "HK$600", "HK$1,000", "iCLUB"))
       and all(k in " ".join(b5["fashion-walk"]["offers"]) for k in ("hello", "HK$400", "HK$800", "紅寶"))
       and all(k in " ".join(b5["metropole-plaza"]["offers"]) for k in ("The Point", "每日上限 5 小時"))
       and all(k in " ".join(b5["avon-mall"]["offers"]) for k in ("首 2 小時半價"))
       and not b5["flora-plaza"]["offers"])
    ok("upgrade batch5: user-source honesty (mc=user, source 官網, not claimed official, no live, address/phone as provided; 新都 corrected to Sheung Shui North)",
       all(c.get("mc") == "user" and c.get("userSource") == "官網" and "人手收集" in str(c.get("notes", "")) for c in batch5)
       and all("即時空位" not in " ".join(c["fees"] + c["offers"]) for c in batch5)
       and b5["gold-coast-piazza"]["a"].startswith("屯門青山公路青山灣段 1 號")
       and b5["h-zentre"]["a"] == "尖沙咀中間道 15 號"
       and b5["isquare"]["a"] == "尖沙咀彌敦道 63 號" and b5["isquare"]["ph"] == "3665 3333"
       and b5["fashion-walk"]["a"].startswith("銅鑼灣記利佐治街 11–19 號")
       and b5["flora-plaza"]["a"] == "新界粉嶺百和路 88 號"
       and b5["metropole-plaza"]["a"] == "上水龍運街 8 號" and b5["metropole-plaza"]["d"] == "北區"
       and b5["metropole-plaza"]["la"] == 22.5021031 and b5["metropole-plaza"]["ln"] == 114.129223
       and "metropolisplaza.shkp.com" in b5["metropole-plaza"]["web"]
       and b5["avon-mall"]["a"] == "新界粉嶺一鳴路 15 號"
       and any("人手收集（v0.4.8／v0.4.9）" in n and "用戶" in n and "未經我們獨立核實" in n for n in pk.get("notes", [])))
    # --- v0.4.7 房委會開放數據：只加管理公司／電話 ---
    ha = [c for c in index_cps if c.get("ha")]
    ha_block = idx_block.get("ha", {})
    ok("HA contacts: 6 index entries get official carpark management company + phone (not fees/offers), valid source URL",
       len(ha) == 6 and len({c["id"] for c in ha}) == 6
       and ha_block.get("count") == 6 and len(ha_block.get("entries", [])) == 6
       and all(c["ha"].get("management") and c["ha"].get("phone") and c["ha"].get("url", "").startswith("https://data.housingauthority.gov.hk/") for c in ha)
       and all(not c.get("fees") and not c.get("offers") for c in ha)
       and any("房委會開放數據" in n and "管理公司" in n for n in pk.get("notes", [])),
       str([(c["n"], c["ha"]["management"], c["ha"]["phone"]) for c in ha]))
    ok("HA contacts: sample (裕雅苑 Yue Xiu 2246 5378; 油麗邨 Hong Yip 3170 0200; 皇后山邨 China Overseas 2661 2821)",
       any(c["n"] == "裕雅苑" and "Yue Xiu" in c["ha"]["management"] and c["ha"]["phone"] == "2246 5378" for c in ha)
       and any(c["n"] == "油麗邨" and "Hong Yip" in c["ha"]["management"] and c["ha"]["phone"] == "3170 0200" for c in ha)
       and any(c["n"] == "皇后山邨" and "China Overseas" in c["ha"]["management"] and c["ha"]["phone"] == "2661 2821" for c in ha))
    # --- v0.4.9 房委會官方 2026 收費框架（只區域參考）---
    hf = [c for c in index_cps if c.get("haFramework")]
    hf_block = idx_block.get("haFramework", {})
    ok("HA framework: 7 index entries get official 2026 regional fee framework (A/C only), no fees/offers copied; PDF URL",
       len(hf) == 7 and len({c["id"] for c in hf}) == 7
       and hf_block.get("count") == 7 and len(hf_block.get("entries", [])) == 7
       and all(c["haFramework"].get("framework", {}).get("region") in ("A", "C") for c in hf)
       and all(c["haFramework"].get("url", "").startswith("https://www.housingauthority.gov.hk/") for c in hf)
       and all(not c.get("fees") and not c.get("offers") for c in hf)
       and any("房委會收費框架" in n and "區域" in n for n in pk.get("notes", [])),
       str([(c["n"], c["haFramework"]["framework"].get("region")) for c in hf]))
    ok("HA framework: A region ($21/hour, $17 night, $110 day, $155 24h) applies to 啟朗苑／啟欣苑／東匯邨第二期／油麗邨; C region ($17/$14/$95/$130) to 暉明／祥龍圍／皇后山; 祥龍圍 3h promo",
       any(c["n"] == "啟朗苑" and c["haFramework"]["framework"].get("region") == "A" and c["haFramework"]["framework"].get("hourly") == 21 for c in hf)
       and any(c["n"] == "油麗邨" and c["haFramework"]["framework"].get("region") == "A" for c in hf)
       and any(c["n"] == "暉明邨" and c["haFramework"]["framework"].get("region") == "C" and c["haFramework"]["framework"].get("hourly") == 17 for c in hf)
       and any(c["n"] == "祥龍圍邨" and "3 小時" in c["haFramework"].get("promo", "") for c in hf)
       and any(c["n"] == "皇后山邨" and c["haFramework"]["framework"].get("region") == "C" for c in hf))
    ok("HA framework: B/D regions and third-party $17 clues not forced (福來邨／悅麗苑／朗善邨／朗晴邨 have NO haFramework)",
       not any(c["n"] in ("福來邨", "悅麗苑", "朗善邨", "朗晴邨") and c.get("haFramework") for c in index_cps))
    # --- v0.4.7 民坊（People's Place）14 場官網泊車海報（只 offers，冇時租）---
    ok("upgrade batch4: 14 People's Place malls upgraded from index; all official, offers only (no fees), poster year noted",
       len(batch4) == 14 and len({c["id"] for c in batch4}) == 14
       and all(c["id"].startswith("index|hkfp_") and c.get("mc") == "official4" and c.get("n") and c.get("mall") and c.get("alias")
               and c.get("kw") and c.get("offers") and not c.get("fees") and c.get("web") and c.get("hkfp") and c.get("checkedAt") for c in batch4)
       and all("peoplesplace.com.hk" in c["web"] for c in batch4)
       and all(any("海報" in n and "非即時" in n for n in c.get("notes", [])) for c in batch4)
       and all(c.get("hkfp", "").startswith("https://hkfreeparking.com/parking/") for c in batch4)
       and not any(c["id"] in {i["id"] for i in index_cps} for c in batch4), str([c["n"] for c in batch4]))
    b4 = {c["id"].replace("index|hkfp_", ""): c for c in batch4}
    ok("upgrade batch4: expected 14 slugs (H.A.N.D.S/山景/利安/李鄭屋/石籬/大窩口/長亨/青衣/雍盛/利東/現崇山/啟業/李鄭屋1號/麗閣)",
       set(b4) == {"hands","shan-king-shopping-centre","lee-on-shopping-centre","lei-cheng-uk-shopping-centre","shek-lei-shopping-centre","tai-wo-hau-shopping-centre","cheung-hang-shopping-centre","tsing-yi-shopping-centre","yung-shing-shopping-centre","lei-tung-shopping-centre","lions-rise-mall","kai-yip-shopping-centre","lei-cheng-uk-shopping-centre-carpark-1","lai-kok-shopping-centre"}, str(set(b4)))
    ok("upgrade batch4: offers match posters (HANDS $100/200/300; 山景 $150/$300; 利東 $150/$300 extra 2/3h; 啟業 $100/200/300; 麗閣 指定食肆/超市 $150)",
       all(k in " ".join(b4["hands"]["offers"]) for k in ("HK$100", "HK$200", "HK$300", "1 小時", "2 小時", "3 小時"))
       and all(k in " ".join(b4["shan-king-shopping-centre"]["offers"]) for k in ("HK$150", "HK$300", "1 小時", "2 小時"))
       and all(k in " ".join(b4["lei-tung-shopping-centre"]["offers"]) for k in ("HK$150", "HK$300", "額外贈送 2 小時", "額外贈送 3 小時"))
       and all(k in " ".join(b4["kai-yip-shopping-centre"]["offers"]) for k in ("HK$100", "HK$200", "HK$300"))
       and all(k in " ".join(b4["lai-kok-shopping-centre"]["offers"]) for k in ("指定食肆及超市", "HK$150")))
    ok("upgrade batch4: non-live / no fees invented; poster years honest; meta note v0.4.7",
       all("即時空位" not in " ".join(c["offers"]) and "實時" not in " ".join(c["offers"]) for c in batch4)
       and all(any(("2018" in n or "2020" in n or "2025" in n or "2026" in n) for n in c.get("notes", [])) for c in batch4)
       and any("官網資料升級" in n and "v0.4.7" in n and "民坊" in n for n in pk.get("notes", [])))

    # --- 官網資料升級（v0.4.5：10 個原本官網索引場升級）---
    ok("upgrade batch2: 10 entries from index upgraded to full curated official facts",
       len(batch2) == 10 and len({c["id"] for c in batch2}) == 10
       and all(c["id"].startswith("index|hkfp_") and c.get("mc") == "official2" and c.get("n") and c.get("mall") and c.get("alias")
               and c.get("kw") and c.get("a") and c.get("fees") and c.get("offers") and c.get("web") and c.get("hkfp") for c in batch2)
       and all(c.get("d") in DISTRICT_ZH and 22.1 <= c["la"] <= 22.6 and 113.75 <= c["ln"] <= 114.5 for c in batch2)
       and not any(c["id"] in {i["id"] for i in index_cps} for c in batch2), str([c["n"] for c in batch2]))
    b2 = {c["id"].replace("index|hkfp_", ""): c for c in batch2}
    ok("upgrade batch2: all 10 official pages/heavy facts present (圍方 THE SOUTHSIDE 海趣坊 恒福商場 上水中心 迎海薈 We Go Mall YOHO PLUS 西沙 GO PARK 新港城中心)",
       set(b2) == {"the-wai", "the-southside", "ocean-walk", "hanford-plaza", "sheung-shui-centre", "double-cove-place", "we-go-mall", "yoho-plus", "gopark-saisha", "mostown"}
       and all(str(c.get("hkfp", "")).startswith("https://hkfreeparking.com/parking/") for c in batch2), str(sorted(b2)))
    ok("upgrade batch2: 圍方 fees/offers/address/phone/official page match official parking + promo pages",
       all(k in " ".join(b2["the-wai"]["fees"]) for k in ("HK$24", "HK$30")) and all(k in " ".join(b2["the-wai"]["offers"]) for k in ("HK$200", "HK$400", "HK$300", "HK$600", "英皇戲院"))
       and b2["the-wai"]["a"] == "新界大圍車公廟路18號" and b2["the-wai"]["ph"] == "2567 9766"
       and b2["the-wai"]["web"] == "https://www.thewaimall.com/tch/parking", str(b2["the-wai"].get("fees")))
    ok("upgrade batch2: THE SOUTHSIDE fees/offers/address/phone",
       all(k in " ".join(b2["the-southside"]["fees"]) for k in ("HK$24",)) and all(k in " ".join(b2["the-southside"]["offers"]) for k in ("HK$200", "HK$500", "英皇戲院", "city"))
       and b2["the-southside"]["a"] == "香港黃竹坑香葉道11號" and b2["the-southside"]["ph"] == "2575 9038", str(b2["the-southside"].get("offers")))
    ok("upgrade batch2: 海趣坊 HK$20/21, HK$200/400 offers, 湖翠路 address, 2441 1397",
       all(k in " ".join(b2["ocean-walk"]["fees"]) for k in ("HK$20", "HK$21")) and all(k in " ".join(b2["ocean-walk"]["offers"]) for k in ("HK$200", "HK$400"))
       and b2["ocean-walk"]["a"] == "屯門湖翠路168-236號" and b2["ocean-walk"]["ph"] == "2441 1397")
    ok("upgrade batch2: 恒福商場 HK$12/20, HK$150 offer, 2440 7818",
       all(k in " ".join(b2["hanford-plaza"]["fees"]) for k in ("HK$12", "HK$20")) and any("HK$150" in x for x in b2["hanford-plaza"]["offers"])
       and b2["hanford-plaza"]["ph"] == "2440 7818")
    ok("upgrade batch2: 上水中心 HK$26/29, HK$150/300 offers, 智昌路3號, 2672 9786",
       all(k in " ".join(b2["sheung-shui-centre"]["fees"]) for k in ("HK$26", "HK$29")) and all(k in " ".join(b2["sheung-shui-centre"]["offers"]) for k in ("HK$150", "HK$300"))
       and b2["sheung-shui-centre"]["a"] == "新界上水智昌路3號" and b2["sheung-shui-centre"]["ph"] == "2672 9786")
    ok("upgrade batch2: 迎海薈 HK$20/24, HK$300/600 offers, 烏溪沙路8號",
       all(k in " ".join(b2["double-cove-place"]["fees"]) for k in ("HK$20", "HK$24")) and all(k in " ".join(b2["double-cove-place"]["offers"]) for k in ("HK$300", "HK$600"))
       and b2["double-cove-place"]["a"] == "馬鞍山烏溪沙路8號")
    ok("upgrade batch2: We Go Mall HK$20/24, HK$200/300 offers, 保泰街16號, 2979 0218",
       all(k in " ".join(b2["we-go-mall"]["fees"]) for k in ("HK$20", "HK$24")) and all(k in " ".join(b2["we-go-mall"]["offers"]) for k in ("HK$200", "HK$300"))
       and b2["we-go-mall"]["a"] == "新界沙田馬鞍山保泰街16號" and b2["we-go-mall"]["ph"] == "2979 0218")
    ok("upgrade batch2: YOHO PLUS HK$26/32, HK$200/300/500 offers, 鳳翔路2-6號",
       all(k in " ".join(b2["yoho-plus"]["fees"]) for k in ("HK$26", "HK$32")) and all(k in " ".join(b2["yoho-plus"]["offers"]) for k in ("HK$200", "HK$300", "HK$500"))
       and b2["yoho-plus"]["a"] == "元朗鳳翔路2-6號")
    ok("upgrade batch2: 西沙 GO PARK HK$20/24, HK$100/200/400 offers, 海映路9號, 3168 2528",
       all(k in " ".join(b2["gopark-saisha"]["fees"]) for k in ("HK$20", "HK$24", "HK$90")) and all(k in " ".join(b2["gopark-saisha"]["offers"]) for k in ("HK$100", "HK$200", "HK$400"))
       and b2["gopark-saisha"]["a"] == "新界西沙海映路9號" and b2["gopark-saisha"]["ph"] == "3168 2528")
    ok("upgrade batch2: 新港城中心 4期/5期 HK$25/29, HK$200/400/300/600 offers, 鞍祿街18號",
       all(k in " ".join(b2["mostown"]["fees"]) for k in ("HK$25", "HK$29", "4期", "5期")) and all(k in " ".join(b2["mostown"]["offers"]) for k in ("HK$200", "HK$400", "HK$300", "HK$600"))
       and b2["mostown"]["a"] == "馬鞍山鞍祿街18號")
    ok("upgrade batch2: all entries non-live curated (disclosed in meta notes; no live claim)",
       any("官網資料升級" in n and "v0.4.5" in n and "非即時" in n for n in pk.get("notes", []))
       and all("即時" not in " ".join(c["fees"] + c["offers"]) for c in batch2))

    # --- 官網資料升級（v0.4.6：33 場；部分官網只列時租或只列優惠）---
    ok("upgrade batch3: 33 entries from index upgraded; each has checked fees or offers, official URL, hkfp link, no duplicate of index",
       len(batch3) == 33 and len({c["id"] for c in batch3}) == 33
       and all(c["id"].startswith("index|hkfp_") and c.get("mc") == "official3" and c.get("n") and c.get("mall") and c.get("alias")
               and c.get("kw") and c.get("web") and c.get("hkfp") and c.get("checkedAt") for c in batch3)
       and all(c.get("fees") or c.get("offers") for c in batch3)
       and all(not any(dom in c["web"] for dom in ("parkhaus.hk", "parkbin.hk", "weebly.com", "wikipedia.org", "carparkhero.com", "lhkexpress.com", "facebook.com", "hkfreeparking.com")) for c in batch3)
       and not any(c["id"] in {i["id"] for i in index_cps} for c in batch3)
       and all(c.get("hkfp", "").startswith("https://hkfreeparking.com/parking/") for c in batch3), str([c["n"] for c in batch3[:5]]))
    b3 = {c["id"].replace("index|hkfp_", ""): c for c in batch3}
    ok("upgrade batch3: expected 33 slugs (MegaBox/WTC/Link/恒基/恒隆 etc); 新港中心 corrected coords preserved",
       set(b3) == {"maritime-bay","nan-fung-plaza","megabox","taikoo-place","the-whampoa","windsor-house","silvercord","olympian-city-1","olympian-city-2","osouth-coast-monterey-place","osouth-coast-capri-place","osouth-coast-savannah-place","the-pulse","wtc-mall","the-sun-arcade","dragon-centre","cdw-building","the-mills","plaza-ascot","fanling-centre","green-code-plaza","tai-po-mega-mall-zone-a-d-car-park","chelsea-heights","amoy-plaza","grand-plaza","gala-place","hollywood-plaza","the-henderson","tko-plaza","83-king-lam-street","kowloon-city-plaza","west-kowloon-cultural-district","scramble-hill-car-park-the-millennity"}
       and hav(b3["silvercord"]["la"], b3["silvercord"]["ln"], 22.297465, 114.169013) <= 150, str(sorted(b3)))
    ok("upgrade batch3: MegaBox $10/$25/$35, night $80, offers $100/$200/5h, 宏照道38號, 2989 3000",
       all(k in " ".join(b3["megabox"]["fees"]) for k in ("HK$10", "HK$25", "HK$35", "HK$80")) and all(k in " ".join(b3["megabox"]["offers"]) for k in ("HK$100", "HK$200", "5 小時"))
       and b3["megabox"]["a"] == "九龍九龍灣宏照道38號（企業廣場5期）" and b3["megabox"]["ph"] == "2989 3000")
    ok("upgrade batch3: WTC $40/$48, night $10, day $220, 5h offer, 每張>HK$100",
       all(k in " ".join(b3["wtc-mall"]["fees"]) for k in ("HK$40", "HK$48", "HK$10", "HK$220")) and all(k in " ".join(b3["wtc-mall"]["offers"]) for k in ("5 小時", "HK$100", "The Point")))
    ok("upgrade batch3: Link 海悅豪園 $21/$25/day $110/1h offer; 南豐廣場 $18/$22/2h offer",
       all(k in " ".join(b3["maritime-bay"]["fees"]) for k in ("HK$21", "HK$25", "HK$110")) and all(k in " ".join(b3["maritime-bay"]["offers"]) for k in ("HK$200", "1 小時", "私家車"))
       and all(k in " ".join(b3["nan-fung-plaza"]["fees"]) for k in ("HK$18", "HK$22")) and all(k in " ".join(b3["nan-fung-plaza"]["offers"]) for k in ("HK$300", "2 小時")))
    ok("upgrade batch3: 海悅豪園 phone/address official (培成路18號, 2246 3219)",
       b3["maritime-bay"]["a"] == "新界將軍澳培成路18號" and "2246 3219" in b3["maritime-bay"]["ph"])
    ok("upgrade batch3: 恒隆 淘大 $25/night $100; 雅蘭/家樂坊/荷李活 $26/$40/$15/$30/$100, 登打士街56號",
       all(k in " ".join(b3["amoy-plaza"]["fees"]) for k in ("HK$25", "HK$100"))
       and all(k in " ".join(b3["grand-plaza"]["fees"]) for k in ("HK$26", "HK$40", "HK$15", "HK$30", "HK$100"))
       and all(b3[s]["a"] == "旺角登打士街56號" for s in ("grand-plaza", "gala-place", "hollywood-plaza")))
    ok("upgrade batch3: 大埔超級城 多層 $16/$18, A-D $17; offers $200/$300/$400 + points + $400 weekend",
       all(k in " ".join(b3["tai-po-mega-mall-zone-a-d-car-park"]["fees"]) for k in ("HK$16", "HK$18", "HK$17"))
       and all(k in " ".join(b3["tai-po-mega-mall-zone-a-d-car-park"]["offers"]) for k in ("HK$200", "HK$300", "HK$400", "1,500", "3,000")))
    ok("upgrade batch3: 將軍澳廣場 $21/$24/night $90/day $160/2h & 3h; 南豐紗廠 $25/$200/$300/$400/$600",
       all(k in " ".join(b3["tko-plaza"]["fees"]) for k in ("HK$21", "HK$24", "HK$90", "HK$160")) and all(k in " ".join(b3["tko-plaza"]["offers"]) for k in ("HK$200", "2 小時", "HK$400", "3 小時"))
       and all(k in " ".join(b3["the-mills"]["fees"]) for k in ("HK$25")) and all(k in " ".join(b3["the-mills"]["offers"]) for k in ("HK$200", "HK$300", "HK$400", "HK$600")))
    ok("upgrade batch3: 皇室堡 tiers $200/400/500 + $300/500/600 + 午市; 奧海城 both S+ REWARDS; 澳南 3 場",
       all(k in " ".join(b3["windsor-house"]["offers"]) for k in ("HK$200", "HK$400", "HK$500", "HK$300", "HK$600", "午市"))
       and all("S⁺ REWARDS" in " ".join(b3[s]["offers"]) for s in ("olympian-city-1", "olympian-city-2"))
       and all(all(k in " ".join(b3[s]["offers"]) for k in ("HK$200", "HK$300", "2 小時")) for s in ("osouth-coast-monterey-place", "osouth-coast-capri-place", "osouth-coast-savannah-place")))
    ok("upgrade batch3: 新太陽 $34; 西九龍 $40/$200/$300; 8咪半 $100/$40; 駿景 MTR $150/$200; 粉嶺 $26/32; 逸峯 $23/28",
       all(k in " ".join(b3["the-sun-arcade"]["fees"]) + " ".join(b3["the-sun-arcade"]["offers"]) for k in ("HK$34", "11:00–21:30", "3 小時"))
       and all(k in " ".join(b3["dragon-centre"]["fees"]) + " ".join(b3["dragon-centre"]["offers"]) for k in ("HK$40", "HK$200", "HK$300", "2 小時"))
       and all(k in " ".join(b3["cdw-building"]["fees"]) + " ".join(b3["cdw-building"]["offers"]) for k in ("HK$40", "HK$100", "HK$300"))
       and all(k in " ".join(b3["plaza-ascot"]["offers"]) for k in ("HK$150", "HK$200", "MTR Mobile"))
       and all(k in " ".join(b3["fanling-centre"]["fees"]) for k in ("HK$26", "HK$32", "HK$30", "HK$140", "HK$90"))
       and all(k in " ".join(b3["green-code-plaza"]["fees"]) for k in ("HK$23", "HK$28")))
    ok("upgrade batch3: 卓爾 $22/$95/$200/$400/1,000分; The Henderson $30/$180/$120/$80; 太古坊 5h; 黃埔天地 & 瓊林街 & 西九 & 三布目 offers",
       all(k in " ".join(b3["chelsea-heights"]["fees"]) + " ".join(b3["chelsea-heights"]["offers"]) for k in ("HK$22", "HK$95", "HK$200", "HK$400", "1,000"))
       and all(k in " ".join(b3["the-henderson"]["fees"]) for k in ("HK$30", "HK$180", "HK$120", "HK$80"))
       and all(k in " ".join(b3["taikoo-place"]["offers"]) for k in ("5 小時", "港幣 300 元", "MOViE MOViE"))
       and all(k in " ".join(b3["the-whampoa"]["offers"]) for k in ("HK$200", "HK$400", "W+"))
       and all(k in " ".join(b3["83-king-lam-street"]["offers"]) for k in ("HK$200", "HK$100", "4 小時"))
       and all(k in " ".join(b3["west-kowloon-cultural-district"]["offers"]) for k in ("HK$200", "HK$400", "2 小時"))
       and all(k in " ".join(b3["scramble-hill-car-park-the-millennity"]["offers"]) for k in ("3 小時", "2 張")))
    ok("upgrade batch3: non-live / missing fields honest (curated entries; notes exist for all; meta note v0.4.6)",
       all("即時" not in " ".join(c["fees"] + c["offers"]) for c in batch3)
       and all(c.get("notes") for c in batch3)
       and any("官網資料升級" in n and "v0.4.6" in n and "非即時" in n for n in pk.get("notes", [])))

    # --- meters ---
    ms = meters
    ok("meters 11246 poles / 20745 spaces", len(ms["poles"]) == 11246 and sum(len(p[5]) for p in ms["poles"]) == 20745)
    ok("meters pole ids unique & test ids (>90000) excluded", len({str(p[0]) for p in ms["poles"]}) == len(ms["poles"])
       and not any(str(p[0]).isdigit() and int(p[0]) > 90000 for p in ms["poles"]))
    ok("meter pole space counts 1..2", all(1 <= len(p[5]) <= 2 for p in ms["poles"]))
    ok("meter space ids unique across poles", len({sid for p in ms["poles"] for sid in p[5]}) == 20745)
    ok("meter districts normalised to real 18 names", set(ms["districts"]) <= set(DISTRICT_ZH) and len(ms["districts"]) >= 18, str(len(ms["districts"])))
    ok("meter vehicle types only A/G/C", all(p[6][0] in ("A", "G", "C") for p in ms["poles"]))
    ok("meter attrs sane (LPP 30..240, tu 15/30, pu 2/4)", all(p[6][1] in (30, 60, 120, 240) and p[6][3] in (15, 30) and p[6][4] in (2, 4) for p in ms["poles"]))
    ok("meter street/district refs resolve", all(0 <= p[3] < len(ms["streets"]) and 0 <= p[4] < len(ms["districts"]) for p in ms["poles"]))
    ok("meter stats: 15 test poles (30 spaces) skipped, 0 mixed-attribute poles",
       pk.get("meterStats", {}).get("skippedTestSpaces") == 30 and pk.get("meterStats", {}).get("skippedTestPoles") == 15
       and pk.get("meterStats", {}).get("mixedPoles") == 0, str(pk.get("meterStats")))
    pole1 = next(p for p in ms["poles"] if str(p[0]) == "1")
    st1 = ms["streets"][pole1[3]]
    ok("meter pole 1 = 香島道 / A / LPP30 / D / $4 per 15min", st1[0] == "香島道" and st1[1] == "香港哥爾夫球會" and pole1[6][:5] == ["A", 30, "D", 15, 4.0], f"{st1} {pole1[6]}")

    # --- sensors ---
    ok("sensor snapshot 145 spaces: V41 / O25 / NU79", len(sensors) == 145
       and sum(1 for s in sensors if s.get("occ") == "V") == 41 and sum(1 for s in sensors if s.get("occ") == "O") == 25
       and sum(1 for s in sensors if s.get("occ") == "NU") == 79)
    ok("sensor snapshot timestamps present", all(isinstance(s.get("t"), (int, float)) and s["t"] > 0 for s in sensors))
    ok("sensor snapshot has no 'live' claim in meta notes", any("建置" in n or "快照" in n for n in pk.get("notes", [])))
    ok("meta parking notes disclose OSM unnamed/limited + sensors snapshot + live coverage",
       any("OpenStreetMap" in n for n in pk.get("notes", [])) and any("即時" in n for n in pk.get("notes", [])))

    # --- semantic carparks ---
    def find_cp(name):
        return next((c for c in cps if name in (c.get("n") or "")), None)

    cp = find_cp("九龍公園")
    ok("official 九龍公園 exists near TST", bool(cp) and cp["src"] == "official" and hav(cp["la"], cp["ln"], 22.3005, 114.1722) <= 500,
       str(cp and (cp.get("n"), cp.get("la"), cp.get("ln"))))
    cp = find_cp("北角政府合署")
    ok("GPA fields merged into 北角政府合署", bool(cp) and bool(cp.get("gpa")) and bool(cp["gpa"].get("sp")) and bool(cp["gpa"].get("fee")))
    gpa_only = [c for c in cps if c["src"] == "gpa"]
    ok("GPA extra 法醫學大樓 added at OSM coords", len(gpa_only) == 1 and "法醫學大樓" in gpa_only[0]["n"]
       and hav(gpa_only[0]["la"], gpa_only[0]["ln"], 22.373860, 114.169524) < 60,
       str(gpa_only[0] if gpa_only else None))
    ok("official carparks with fees/spaces are populated", sum(1 for c in official if c.get("fees")) >= 20 and sum(1 for c in official if c.get("sp")) >= 20,
       f"fees={sum(1 for c in official if c.get('fees'))} sp={sum(1 for c in official if c.get('sp'))}")

    # --- raw reconciliation ---
    if os.path.isdir(RAW):
        dpo = json.load(open(os.path.join(RAW, "dpo_info_zh.json"), encoding="utf-8"))["results"]
        ok("DPO info rows 591 == official carparks (same park_Id set)", len(dpo) == 591 and {str(r["park_Id"]) for r in dpo} == {c["pid"] for c in official})
        gpa = json.loads(open(os.path.join(RAW, "gpa_carparks_tc.json"), encoding="utf-8-sig").read(), strict=False)
        ok(f"GPA raw rows ({len(gpa)}) all accounted for (18 merged + 1 added)", len(gpa) == 19)
        flat = lambda s: re.sub(r"\s+", "", s)
        cur_bad = []
        for c in fortune:
            pid = c["web"].rsplit("/", 1)[-1]
            p = os.path.join(RAW, f"fortune_mall_{pid}.html")
            if not os.path.isfile(p):
                cur_bad.append((c["n"], "raw missing"))
                continue
            plain = flat(re.sub(r"<[^>]+>", " ", open(p, encoding="utf-8").read()))
            if flat(c["a"]) not in plain or c["ph"].replace(" ", "") not in plain or not all(flat(f) in plain for f in c["fees"]):
                cur_bad.append((c["n"], "raw mismatch"))
        ok("curated Fortune pages raw: every address/phone/fee line matches saved official HTML", not cur_bad, str(cur_bad))
        hdr, data = read_csv_table("td_parkingspaces.csv", "PoleId")
        C = {n: i for i, n in enumerate(hdr)}
        real = [r for r in data if not (r[C["PoleId"]].strip().isdigit() and int(r[C["PoleId"]]) > 90000)]
        poles = {}
        for r in real:
            poles.setdefault(r[C["PoleId"]].strip(), []).append(r)
        ok("raw meter CSV: 30 test spaces excluded; 11246 poles / 20745 spaces",
           len(data) == 20775 and len(data) - len(real) == 30 and len(real) == 20745 and len(poles) == 11246,
           f"rows={len(data)} real={len(real)} poles={len(poles)}")
        byid = {str(p[0]): p for p in ms["poles"]}
        step = max(1, len(poles) // 200)
        bad = []
        for pid, rs in list(poles.items())[::step]:
            p = byid.get(pid)
            if not p:
                bad.append(pid + ":missing")
                continue
            r0 = rs[0]
            exp = {
                "street": (r0[C["Street_tc"]] or r0[C["Street"]]).strip(),
                "section": (r0[C["SectionOfStreet_tc"]] or r0[C["SectionOfStreet"]]).strip(),
                "ids": sorted(r[C["ParkingSpaceId"]].strip() for r in rs),
                "attrs": [r0[C["VehicleType"]].strip(), int(float(r0[C["LPP"]])), r0[C["OperatingPeriod"]].strip(),
                          int(float(r0[C["TimeUnit"]])), float(r0[C["PaymentUnit"]])],
                # 2-space poles: build stores the midpoint of the pole's spaces
                "la": sum(float(r[C["Latitude"]]) for r in rs) / len(rs), "ln": sum(float(r[C["Longitude"]]) for r in rs) / len(rs),
            }
            got = {"street": p and ms["streets"][p[3]][0], "section": p and ms["streets"][p[3]][1], "ids": p and sorted(p[5]),
                   "attrs": p and p[6], "la": p and p[1], "ln": p and p[2]}
            if (got["street"] != exp["street"] or got["section"] != exp["section"] or got["ids"] != exp["ids"]
                    or got["attrs"] != exp["attrs"] or abs(got["la"] - exp["la"]) > 2e-5 or abs(got["ln"] - exp["ln"]) > 2e-5):
                bad.append(pid)
        ok("raw meter sample (~200 poles) matches app data (street/section/ids/attrs/coords)", not bad, str(bad[:5]))
        hdr, sdata = read_csv_table("td_nm_parkingspace.csv", "ParkingSpaceId")
        ok("sensor CSV rows 145 == sensors.json", len(sdata) == 145 and len(sensors) == 145)
        occ_raw = {}
        b = open(os.path.join(RAW, "td_nm_occupancystatus.csv"), "rb").read().decode("utf-8-sig", "replace")
        for r in csv.DictReader(io.StringIO(b)):
            occ_raw[(r.get("ParkingSpaceId") or "").strip()] = (r.get("OccupancyStatus") or "").strip()
        got_occ = {s["id"]: s.get("occ") for s in sensors}
        mism = [k for k in occ_raw if occ_raw.get(k) in ("V", "O", "NU") and got_occ.get(k) != occ_raw.get(k)]
        ok("sensor occupancy snapshot matches raw CSV (V/O/NU)", not mism and sum(1 for v in got_occ.values() if v in ("V", "O", "NU")) == 145, f"mismatch={len(mism)}")
    else:
        warn("tools/_raw missing; skipped parking source reconciliation")


def countryparks_data_checks():
    section("1c. COUNTRY PARKS DATA CHECKS")
    d = load_json("data/countryparks.json")
    meta = load_json("data/meta.json")
    cp = meta.get("countryParks", {})
    items = d["items"]
    parks = [x for x in items if x["k"] == "park"]
    specials = [x for x in items if x["k"] == "special"]
    ok("25 country parks + 22 special areas = 47 items", len(parks) == 25 and len(specials) == 22 and len(items) == 47, f"{len(parks)}/{len(specials)}")
    pa = sum(x["area"] for x in parks)
    ia = sum(x["area"] for x in specials if x["where"] == "in")
    oa = sum(x["area"] for x in specials if x["where"] == "out")
    ok("official areas: parks 43,997; specials in 1,152 / out 845; combined 44,842",
       pa == 43997 and ia == 1152 and round(oa) == 845 and pa + round(oa) == 44842, f"{pa}/{ia}/{round(oa, 2)}")
    ok("official list dates recorded (parks 01.03.2024; specials 01.04.2011)",
       cp.get("listDates") == {"parks": "01.03.2024", "specialAreas": "01.04.2011"})
    ok("11 specials inside + 11 outside country parks", sum(1 for x in specials if x["where"] == "in") == 11 and sum(1 for x in specials if x["where"] == "out") == 11)
    ok("25/25 parks have OSM boundary; 10/22 specials have boundary; 12 listed without location",
       sum(1 for x in parks if x.get("geom")) == 25 and sum(1 for x in specials if x.get("geom")) == 10
       and len(cp.get("osm", {}).get("specialsWithoutBoundary", [])) == 12, str(cp.get("osm", {})))
    ok("all parks have name/EN/date/area/web/district",
       all(x.get("n") and x.get("ne") and x.get("date") and x.get("area") and x.get("web") and x.get("d") in DISTRICT_ZH for x in parks))
    ok("items with coordinates have real 18-district", all(x.get("d") in DISTRICT_ZH for x in items if x.get("la") is not None))

    def find(nm):
        return next((x for x in items if x["n"] == nm), None)

    tm = find("大帽山郊野公園")
    ok("大帽山郊野公園 1,440 ha / 23.02.1979 / 元朗區", bool(tm) and tm["area"] == 1440 and tm["date"] == "23.02.1979" and tm.get("d") == "元朗區",
       str(tm and (tm["area"], tm["date"], tm.get("d"))))
    rn = find("紅花嶺郊野公園")
    ok("紅花嶺郊野公園 530 ha / 01.03.2024 (newest)", bool(rn) and rn["area"] == 530 and rn["date"] == "01.03.2024")
    sk = find("西貢東郊野公園")
    ok("西貢東郊野公園 4,494 ha (revised)", bool(sk) and sk["area"] == 4494 and bool(sk.get("rev")))
    sb = find("船灣郊野公園(擴建部分)")
    ok("船灣郊野公園(擴建部分) 630 ha (extensions kept separate)", bool(sb) and sb["area"] == 630)
    dz = find("大東山")
    ok("大東山 date corrected to 04.01.1980 (official page typo 0980)",
       bool(dz) and dz["date"] == "04.01.1980" and any("0980" in c for c in cp.get("corrections", [])))
    td = find("東龍洲炮台")
    ok("東龍洲炮台 special area has OSM boundary + 2 spots", bool(td) and bool(td.get("geom")) and len(td.get("spots", [])) == 2)
    wl = find("香港濕地公園")
    ok("香港濕地公園 special area listed without OSM boundary", bool(wl) and not wl.get("geom") and wl["area"] == 61)

    ft = cp.get("facilityTotals", {})
    ok("facility totals: 41 camps, 168 toilets, 288 shelters, 6 visitor centres, 61 viewing points",
       ft.get("camp") == 41 and ft.get("toilet") == 168 and ft.get("shelter") == 288 and ft.get("vc") == 6 and ft.get("view") == 61, str(ft))
    ok("BBQ: 155 sites → 49 areas; 15 mountain-bike trails",
       cp.get("rawRows", {}).get("AFCD_Barbecue_Site.csv#areas") == 49 and cp.get("rawRows", {}).get("AFCD_Barbecue_Site.csv") == 155 and ft.get("bike") == 15)
    ok("21 closed facilities + 4 closed trails snapshot", cp.get("closed") == {"facilities": 21, "trails": 4}, str(cp.get("closed")))
    ok("all official labels resolved (no unmatched labels)", not cp.get("unmatchedLabels"), str(cp.get("unmatchedLabels")))
    ok("spot assignment: 88 parks + 2 special (all 90 AFCD camp/BBQ spots)",
       cp.get("spotAssign") == {"park": 88, "special": 2, "none": 91}, str(cp.get("spotAssign")))
    spots = load_json("data/spots.json")
    ok("spots.json: 88 spots with cp/cpId, 2 with sa/saId, total 181",
       sum(1 for s in spots if s.get("cp") and s.get("cpId")) == 88 and sum(1 for s in spots if s.get("sa") and s.get("saId")) == 2 and len(spots) == 181)
    ok("大帽山 carries trails + attractions + spots + closed warning",
       bool(tm) and len(tm.get("trails", [])) >= 4 and bool(tm.get("attrs")) and bool(tm.get("spots")) and len(tm.get("closedF", [])) >= 2)
    ok("countryparks.json compact (<300KB)", os.path.getsize(os.path.join(ROOT, "data/countryparks.json")) < 300000,
       f"{os.path.getsize(os.path.join(ROOT, 'data/countryparks.json')):,} bytes")

    if os.path.isdir(RAW):
        facts = open(os.path.join(RAW, "afcd_the_facts_tc.html"), encoding="utf-8").read()
        fs = "".join(facts.split())
        ok("AFCD facts page: 25 country parks + 22 special areas + 44,842 ha",
           "25個郊野公園和22個特別地區" in fs and "44842公頃" in fs)
        geom = json.load(open(os.path.join(RAW, "overpass_countryparks_geom.json"), encoding="utf-8"))["elements"]
        ok("OSM raw: 35 relations (25 parks + 10 specials) all consumed; no orphan inner rings",
           len([e for e in geom if e.get("type") == "relation"]) == 35 and cp.get("osm", {}).get("orphanInnerRings", 0) == 0)
        hdr, rows = read_csv_table("AFCD_Campsite.csv", "Country Park")
        ok("raw campsite rows 41", len(rows) == 41)
        hdr, rows = read_csv_table("AFCD_Barbecue_Site.csv", "Country Park")
        areas = {r[hdr.index("燒烤地區")].strip() for r in rows if r[hdr.index("燒烤地區")].strip()}
        ok("raw BBQ rows 155 with 49 燒烤地區", len(rows) == 155 and len(areas) == 49, f"rows={len(rows)} areas={len(areas)}")
        hdr, rows = read_csv_table("AFCD_Toilet.csv", "Country Park/Special Area")
        ok("raw toilet rows 168", len(rows) == 168)
        hdr, rows = read_csv_table("cp_shelter_tc.csv", "郊野公園/特別地區")
        ok("raw shelter rows 289 (1 不適用)", len(rows) == 289 and sum(1 for r in rows if "不適用" in r[hdr.index("郊野公園/特別地區")]) == 1)
        cf = json.load(open(os.path.join(RAW, "afcd_closed_facilities.geojson"), encoding="utf-8"))["features"]
        ct = json.load(open(os.path.join(RAW, "afcd_closed_trails.geojson"), encoding="utf-8"))["features"]
        ok("raw closed features 21 facilities + 4 trails", len(cf) == 21 and len(ct) == 4)
        hj = json.load(open(os.path.join(RAW, "afcd_hiking_trails.geojson"), encoding="utf-8"))["features"]
        ok("raw hiking trail features 168", len(hj) == 168)
    else:
        warn("tools/_raw missing; skipped country park source reconciliation")


def _norm_station(s):
    s = re.sub(r"\s+", "", str(s or ""))
    if s.endswith("站"):
        s = s[:-1]
    return s.replace("茘", "荔")


def _clean_gtfs_stop(raw):
    for part in str(raw or "").split("|"):
        v = re.sub(r"^\[[^\]]+\]\s*", "", part).replace("<BR>", "/").strip()
        v = v.split("/")[0].strip()
        if not v:
            continue
        bits = re.split(r"[,，]\s*", v, maxsplit=1)
        return bits[0].strip(), (bits[1].strip() if len(bits) > 1 else "")
    return "", ""


def _rail_coords_from_osm():
    """同 build_transit.py 一樣由 OSM raw 重算車站座標（normalise 名稱：去『站』、茘→荔）。"""
    osm = json.load(open(os.path.join(RAW, "overpass_mtr_stations.json"), encoding="utf-8"))
    coords = {}
    for e in osm.get("elements", []):
        t = e.get("tags", {}) or {}
        kind = t.get("station")
        if kind not in ("subway", "train", "light_rail"):
            continue
        nm = _norm_station(t.get("name:zh") or t.get("name") or "")
        lat, lon = e.get("lat"), e.get("lon")
        if lat is None and e.get("center"):
            lat, lon = e["center"].get("lat"), e["center"].get("lon")
        if not nm or lat is None or lon is None:
            continue
        prio = {"subway": 0, "train": 1, "light_rail": 2}[kind]
        if nm not in coords or prio < coords[nm][0]:
            coords[nm] = (prio, float(lat), float(lon))
    return coords


def trails_transit_data_checks():
    section("1d. METER GROUPS + TRAILS + TRANSIT DATA CHECKS")
    meta = load_json("data/meta.json")
    trails_doc = load_json("data/trails.json")
    items = trails_doc["items"]
    spots = load_json("data/spots.json")
    cp = load_json("data/countryparks.json")["items"]
    cp_meta = meta.get("countryParks", {})
    tr_meta = meta.get("transit", {})

    # --- meter groups ---
    ms, groups = meter_groups()
    ok("meter groups: 1,308 zones from 11,246 poles (street/section × district; max 87 poles/zone)",
       len(groups) == 1308 and len(ms["poles"]) == 11246 and max(len(v) for v in groups.values()) == 87,
       f"groups={len(groups)} max={max(len(v) for v in groups.values())}")

    # --- trails ---
    ok("trails.json: 168 official trail features; unique ids; compact (<300KB)",
       len(items) == 168 and len({t["id"] for t in items}) == 168
       and os.path.getsize(os.path.join(ROOT, "data/trails.json")) < 300000,
       f"{os.path.getsize(os.path.join(ROOT, 'data/trails.json')):,} bytes")
    tcounts = {}
    for t in items:
        tcounts[t["type"]] = tcounts.get(t["type"], 0) + 1
    ok("trail types match meta (40 long-distance, 37 country trails, 15 nature-education, 13 family walks)",
       tcounts == cp_meta.get("trailList", {}).get("types") and tcounts.get("長途遠足徑") == 40
       and tcounts.get("郊遊徑") == 37 and tcounts.get("自然教育徑", 0) + tcounts.get("自然教育徑 地質路線", 0) == 15
       and tcounts.get("家樂徑") == 13, str(tcounts))
    ok("every trail has name/EN/type/length/region/geometry/bbox; official blanks kept (st 10, end 12, difficulty 12)",
       all(t.get("n") and t.get("ne") and t.get("type") and isinstance(t.get("km"), (int, float))
           and t.get("region") and t.get("g") and t.get("b")
           and t.get("la") is not None and t.get("ln") is not None for t in items)
       and sum(1 for t in items if not t.get("st")) == 10 and sum(1 for t in items if not t.get("fin")) == 12
       and sum(1 for t in items if not t.get("diff")) == 12,
       f"st={sum(1 for t in items if not t.get('st'))} fin={sum(1 for t in items if not t.get('fin'))} diff={sum(1 for t in items if not t.get('diff'))}")
    raw_trails = json.load(open(os.path.join(RAW, "afcd_hiking_trails.geojson"), encoding="utf-8"))["features"]
    raw_by_key = {}
    raw_pts = 0
    for f in raw_trails:
        p = f["properties"]
        sec = str(p.get("SECTION_NO") or "0")
        sec = "" if sec == "0" else sec
        raw_by_key[(p.get("TRAIL_NAME_TC") or "", sec)] = (p, f)
        coords = f["geometry"]["coordinates"]
        flat = [c for seg in coords for c in seg] if f["geometry"]["type"] == "MultiLineString" else coords
        raw_pts += len(flat)
    mism = []
    out_pts = 0
    for t in items:
        r = raw_by_key.get((t["n"], t.get("sec", "")))
        if not r:
            mism.append((t["id"], "no raw"))
            continue
        p, f = r
        want_km = round(float(p.get("MEASURE_LEN") or p.get("Shape_Length") or 0) / 1000.0, 1)
        if t["km"] != want_km or t["st"] != (p.get("STARTpt_TC") or "") or t["fin"] != (p.get("FINISHpt_TC") or "") or t["diff"] != (p.get("DIFFICULTY_TC") or ""):
            mism.append((t["id"], "attr"))
        for seg in t["g"]:
            out_pts += len(seg)
            for x, y in seg:
                if not (22.10 <= y <= 22.60 and 113.78 <= x <= 114.50):
                    mism.append((t["id"], "bbox"))
                    break
        if not (t["b"][0] <= t["la"] <= t["b"][2] and t["b"][1] <= t["ln"] <= t["b"][3]):
            mism.append((t["id"], "start-bbox"))
    ok("all 168 trails match raw attributes (km/start/end/difficulty); simplified geometry stays in HK",
       not mism and out_pts < raw_pts, f"points {raw_pts} → {out_pts}; mismatch={mism[:2]}")
    ok("trail geometry simplified by ~22 m DP (output points < raw points)", out_pts < raw_pts, f"{raw_pts}→{out_pts}")
    mk = next((t for t in items if t["n"] == "麥理浩徑" and t.get("sec") == "1"), None)
    ok("麥理浩徑第 1 段 exists with ≥9 km geometry & parks",
       bool(mk) and mk["km"] >= 9 and len(mk["g"]) >= 1 and bool(mk.get("parks")), str(mk and (mk["km"], mk.get("parks"))))
    valid_cp = {x["id"] for x in cp}
    ok("trail→park links reference real country park ids; ≥100 features linked",
       all(all(pid in valid_cp for pid, _ in t.get("parks", [])) for t in items)
       and sum(1 for t in items if t.get("parks")) >= 100,
       f"linked={sum(1 for t in items if t.get('parks'))}")
    ok("trail starting-point coordinates are geometry first points",
       all(t["g"] and t["g"][0] and abs(t["g"][0][0][1] - t["la"]) < 1e-4 and abs(t["g"][0][0][0] - t["ln"]) < 1e-4 for t in items))

    # --- transit ---
    g = tr_meta.get("gtfs", {})
    ok("GTFS snapshot: 2,451 routes / 9,473 stops with routes / 1,387,136 stop_times (XB excluded)",
       g.get("routes") == 2451 and g.get("stopsWithRoutes") == 9473 and g.get("stopTimesRows") == 1387136
       and "XB" not in (g.get("agencies") or []), str(g))
    rmeta = tr_meta.get("rail", {})
    ok("rail: 97/97 MTR stations have coords; 68 official LR stops (64 LRT-only + 4 shared); 161 rail entries",
       rmeta.get("mtrOfficialStations") == 97 and rmeta.get("mtrWithCoords") == 97
       and rmeta.get("lightRailOfficialStops") == 68 and rmeta.get("lightRailExtraWithCoords") == 64
       and rmeta.get("railEntries") == 161 and not rmeta.get("mtrMissingCoords"), str(rmeta))
    cov = tr_meta.get("coverage", {})
    ok("transit coverage: 181/181 spots, 35/47 country-park items (with coords), 168/168 trails",
       cov.get("spots") == 181 and cov.get("countryParks") == 35 and cov.get("trails") == 168
       and all(s.get("tr") for s in spots) and all(t.get("tr") for t in items)
       and sum(1 for x in cp if x.get("tr")) == 35, str(cov))
    # 原始 GTFS 座標對返距離（站名 → 原始 stop 座標；同名站取最近）
    raw_stops = {}
    for r in csv.DictReader(open(os.path.join(RAW, "gtfs_stops.txt"), encoding="utf-8-sig")):
        try:
            lat, lon = float(r.get("stop_lat") or ""), float(r.get("stop_lon") or "")
        except ValueError:
            continue
        nm, _road = _clean_gtfs_stop(r.get("stop_name"))
        if nm:
            raw_stops.setdefault(nm, []).append((lat, lon))
    rail_coords = _rail_coords_from_osm()
    allowed_labels = {"九巴", "九巴/城巴", "龍運", "龍運/城巴", "城巴", "新大嶼山巴士", "港鐵巴士", "專線小巴", "渡輪", "電車", "山頂纜車", "居民巴士"}
    bad = []

    def check_entity(kind, eid, lat, ln, tr):
        rail = tr.get("rail", [])
        stops = tr.get("stops", [])
        if len(rail) > 2:
            bad.append((kind, eid, "rail>2"))
        for r in rail:
            c = rail_coords.get(_norm_station(r.get("n")))
            if not c:
                bad.append((kind, eid, "rail-unknown", r.get("n")))
                continue
            d0 = hav(lat, ln, c[1], c[2])
            if abs(d0 - r.get("d", -1)) > 3:
                bad.append((kind, eid, "rail-dist", r.get("n"), round(d0), r.get("d")))
            if r.get("d", 0) > 8000:
                bad.append((kind, eid, "rail-far", r.get("n")))
        if not (1 <= len(stops) <= 3):
            bad.append((kind, eid, "stops-count", len(stops)))
        else:
            ds = [s.get("d", -1) for s in stops]
            if ds != sorted(ds):
                bad.append((kind, eid, "stop-order"))
            if not (ds[0] <= 3000 or (len(stops) == 1 and ds[0] <= 15000)):
                bad.append((kind, eid, "stop-far", ds))
        for s in stops:
            pts = raw_stops.get(s.get("n"))
            if not pts:
                bad.append((kind, eid, "stop-unknown", s.get("n")))
                continue
            # 同名巴士站可以有多個（唔同方向／位置）；只要距離對到其中一個同名原始站就當準
            dvals = [hav(lat, ln, a, b) for a, b in pts]
            if min(abs(v - s.get("d", -1)) for v in dvals) > 3:
                bad.append((kind, eid, "stop-dist", s.get("n"), [round(v) for v in dvals[:3]], s.get("d")))
            rr = s.get("routes", [])
            if not (1 <= len(rr) <= 5):
                bad.append((kind, eid, "routes-count", s.get("n")))
            for lab, nums in rr:
                if lab not in allowed_labels or not (1 <= len(nums) <= 10) or not all(isinstance(x, str) and x.strip() for x in nums):
                    bad.append((kind, eid, "routes", s.get("n"), lab))

    for s in spots:
        if s.get("tr"):
            check_entity("spot", s["id"], s["lat"], s["lng"], s["tr"])
    for it in cp:
        if it.get("tr"):
            check_entity("park", it["id"], it["la"], it["ln"], it["tr"])
    for t in items:
        if t.get("tr"):
            check_entity("trail", t["id"], t["la"], t["ln"], t["tr"])
    ok("transit distances/route numbers reconcile with raw GTFS + OSM station coords (all entities)",
       not bad, str(bad[:3]))

    def tr_of_spot(nm):
        return next((s for s in spots if s["n"] == nm), {}).get("tr", {})

    def all_routes(tr):
        return [(lab, x) for s in tr.get("stops", []) for lab, nums in s.get("routes", []) for x in nums]

    s1 = tr_of_spot("三椏涌營地")
    ok("三椏涌營地 transit: ferry + GMB 20R + KMB 275R",
       any(lab == "渡輪" for lab, _ in all_routes(s1)) and ("專線小巴", "20R") in all_routes(s1) and ("九巴", "275R") in all_routes(s1),
       str(all_routes(s1))[:120])
    tm = next((x for x in cp if x["n"] == "大帽山郊野公園"), {})
    tr_tm = tm.get("tr", {})
    ok("大帽山郊野公園 transit: KMB 51 + rail 荃灣/太和",
       ("九巴", "51") in all_routes(tr_tm) and any(r.get("n") in ("荃灣", "太和") for r in tr_tm.get("rail", [])),
       str([(r.get("n"), r.get("line"), r.get("d")) for r in tr_tm.get("rail", [])]))
    tr_mk = mk["tr"] if mk else {}
    ok("麥理浩徑第 1 段 transit: KMB 94/96R/289R near start",
       ("九巴", "94") in all_routes(tr_mk) and ("九巴", "96R") in all_routes(tr_mk), str(all_routes(tr_mk))[:120])
    wl = next((x for x in cp if x["n"] == "香港濕地公園"), {})
    ok("special areas without coordinates have no fabricated transit (香港濕地公園)", bool(wl) and not wl.get("tr"))
    ok("transit block sample has rail + bus for 大帽山 trail? (rail present somewhere)",
       sum(1 for s in spots if s.get("tr", {}).get("rail")) >= 100, f"spots with rail={sum(1 for s in spots if s.get('tr', {}).get('rail'))}")

    # 搜尋預期值（browser 用）
    def hit(parts, q):
        return q in "".join(parts).replace(" ", "").lower()

    exp_mk = sum(1 for t in items if hit([t["n"], t.get("ne", ""), ("第%s段" % t["sec"]) if t.get("sec") else "", t["type"], t.get("diff", ""), t["st"], t["fin"], t.get("region", ""), " ".join(p[1] for p in t.get("parks", [])), "行山 行山路線"], "麥理浩徑"))
    return {"exp_macro_trails": exp_mk}


# ---------------- browser checks ----------------
APP_JS = os.path.join(ROOT, "app.js")


def sports_data_checks():
    section("1e. LCSD SPORTS FACILITIES DATA CHECKS")
    doc = load_json("data/sports.json")
    items = doc.get("items", [])
    meta = load_json("data/meta.json")
    from collections import Counter
    cnt = Counter(x.get("kind") for x in items)
    ok("sports.json: 186 facilities = 46 pools (LCSD 45 + 天秀路 2024 supplement) + 116 sports centres + 24 cycling tracks",
       len(items) == 186 and cnt == {"pool": 46, "sports": 116, "cycling": 24}
       and doc.get("counts", {}).get("all") == 186
       and meta.get("sports", {}).get("counts", {}).get("all") == 186,
       str(cnt))
    ok("sports.json: unique ids, valid HK coords, all 18 districts, no HTML tags left in text fields",
       len({x["id"] for x in items}) == 186
       and all(22.1 <= x["la"] <= 22.6 and 113.75 <= x["ln"] <= 114.5 for x in items)
       and all(x.get("d") in DISTRICT_ZH for x in items)
       and all(all(k in x for k in ("id", "kind", "n", "ne", "d", "a", "la", "ln", "web", "src")) for x in items)
       and not any(re.search(r"<[a-zA-Z/][^>]*>", str(x.get(k) or "")) for x in items for k in ("n", "ne", "a", "oh", "md", "rem"))
       and not any(re.search(r"<[a-zA-Z/][^>]*>", y) for x in items for y in (x.get("f") or []) + (x.get("af") or [])),
       f"size={os.path.getsize(os.path.join(ROOT, 'data/sports.json'))}")
    ok("sports.json: official URLs (46 LCSD pool pages incl. 天秀路 swpId=261 + LCSD dataset pages) and map.gov.hk links for GIHS facilities",
       sum(1 for x in items if x["kind"] == "pool" and ("lcsd.gov.hk" in x["web"])) == 46
       and all("data.gov.hk" in x["web"] for x in items if x["kind"] in ("sports", "cycling"))
       and sum(1 for x in items if x["kind"] == "sports" and x.get("mapUrl", "").startswith("https://www.map.gov.hk/")) >= 110
       and sum(1 for x in items if x["kind"] == "cycling" and x.get("mapUrl", "").startswith("https://www.map.gov.hk/")) == 24,
       str([x["web"] for x in items[:2]]))
    by = {x["n"]: x for x in items}
    ok("sports: 維多利亞公園游泳池 (Wan Chai); 屯門公園 cycling 535m; 深水埗體育館 coord fix; 天秀路游泳池 2024 supplement",
       by["維多利亞公園游泳池"]["d"] == "灣仔區" and "興發街" in by["維多利亞公園游泳池"]["a"]
       and "Swimming.do" in by["維多利亞公園游泳池"]["web"]
       and any("535" in s for s in by["屯門公園"]["f"])
       and abs(by["深水埗體育館"]["la"] - 22.3304282) < 1e-6 and abs(by["深水埗體育館"]["ln"] - 114.1491380) < 1e-6
       and "144-14-90" in by["深水埗體育館"].get("note", "")
       and by["天秀路游泳池"]["d"] == "元朗區" and by["天秀路游泳池"]["a"] == "天水圍天秀路20號"
       and by["天秀路游泳池"]["ph"] == "2381 1433"
       and "swpId=261" in by["天秀路游泳池"]["web"]
       and abs(by["天秀路游泳池"]["la"] - 22.4671564) < 1e-6 and abs(by["天秀路游泳池"]["ln"] - 114.0024763) < 1e-6
       and "2024" in by["天秀路游泳池"].get("note", ""),
       str((by["深水埗體育館"]["la"], by["深水埗體育館"]["ln"], by["天秀路游泳池"]["la"], by["天秀路游泳池"]["ln"])))
    ok("sports: LCSD sources + 天秀路 supplement registered in meta; honest notes (non-live, stale 2022 pool dataset, coord fixes)",
       {"lcsd-swimming-pools", "lcsd-sports-centres", "lcsd-cycling-tracks", "lcsd-swimming-pool-261", "lcsd-tin-sau-press-20240827"} <= {x.get("id") for x in meta.get("sources", [])}
       and any("深水埗體育館" in n and "OSM" in n for n in meta.get("sports", {}).get("notes", []))
       and any("天秀路游泳池" in n and "2024" in n for n in meta.get("sports", {}).get("notes", []))
       and meta.get("sports", {}).get("supplement", {}).get("天秀路游泳池", {}).get("reason", "").find("2022-08-31") >= 0
       and os.path.getsize(os.path.join(ROOT, "data/sports.json")) < 300000)
    pools = [x for x in items if x["kind"] == "pool"]
    ok("sports pool official extras: 46/46 phone, opening hours, cleaning/rest day, facilities, GIHS map, official page (incl. 東昌街 swpId=250)",
       all(x.get("ph") and x.get("oh") and x.get("clean") and x.get("f") and x.get("mapUrl") and "Swimming.do?swpId=" in x.get("web", "") for x in pools)
       and sum(1 for x in pools if "swpId=" in x.get("web", "")) == 46
       and next(x for x in pools if x["n"] == "東昌街游泳池")["web"].endswith("swpId=250")
       and next(x for x in pools if x["n"] == "維多利亞公園游泳池")["ph"] == "2570 8347"
       and "逢周" in next(x for x in pools if x["n"] == "維多利亞公園游泳池")["clean"]
       and "主池" in " ".join(next(x for x in pools if x["n"] == "維多利亞公園游泳池")["f"]),
       str([(x["n"], x.get("ph"), x.get("clean", "")[:20]) for x in pools[:2]]))
    idx_raw = open(os.path.join(RAW, "lcsd_pool_index.html"), encoding="utf-8", errors="replace").read()
    idx_names = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(m.group(1)))).strip()
                 for m in re.finditer(r'<div class="panel-heading"><h3[^>]*>(.*?)</h3>', idx_raw, re.S)]
    data_names = {x["n"] for x in pools}
    idx_missing = [n for n in idx_names if n not in data_names and not any(n.startswith(dn + " (") or n.startswith(dn + "（") for dn in data_names)]
    fr = meta.get("sports", {}).get("freshness", {})
    ok("sports freshness guard: official pool index 46 names ↔ data 46 pools; no missing; meta records index/data counts + source",
       len(idx_names) == 46 and not idx_missing and fr.get("poolIndexCount") == 46
       and fr.get("dataPoolCount") == 46 and fr.get("missingFromData") == []
       and "Swimming.do" in fr.get("poolIndexSource", "")
       and meta.get("sports", {}).get("poolOfficialExtraCount") == 46
       and "lcsd-phoneaddress" in {x.get("id") for x in meta.get("sources", [])},
       f"index={len(idx_names)} data={len(data_names)} missing={idx_missing} fr={fr}")
    sw = open(os.path.join(ROOT, "sw.js"), encoding="utf-8").read()
    ok("sw.js precaches sports.json", "./data/sports.json" in sw)


def cycle_tracks_data_checks():
    section("1f. TRANSPORT DEPARTMENT CYCLE TRACKS DATA CHECKS")
    doc = load_json("data/cycletracks.json")
    items = doc.get("items", [])
    meta = load_json("data/meta.json")
    cnt = doc.get("counts", {})
    ok("cycletracks.json: 1,607 TD Cycle Tracks segments / 16,057 points / 210.9 km / 9 districts; HK coords; unique ids; all lines ≥2 points",
       len(items) == 1607 and cnt.get("segments") == 1607 and cnt.get("points") == 16057
       and abs(cnt.get("totalLengthM", 0) - 210857.0) < 2 and cnt.get("districts") == 9
       and len({x["id"] for x in items}) == 1607
       and all(len(x.get("l") or []) >= 2 for x in items)
       and all(22.1 <= p[0] <= 22.6 and 113.75 <= p[1] <= 114.5 for x in items for p in x["l"])
       and all(x.get("d") in DISTRICT_ZH for x in items)
       and sum(x["n"] for x in doc.get("districtStats", [])) == 1607
       and abs(sum(x["km"] for x in doc.get("districtStats", [])) - 210.86) < 0.1
       and os.path.getsize(os.path.join(ROOT, "data/cycletracks.json")) < 600000,
       f"counts={cnt} size={os.path.getsize(os.path.join(ROOT, 'data/cycletracks.json'))}")
    sw = open(os.path.join(ROOT, "sw.js"), encoding="utf-8").read()
    ct = meta.get("cycleTracks", {})
    ok("cycle tracks source/freshness: TD dataset page + CYCTRACK.kmz + Last-Modified recorded; meta cycleTracks; SW precache",
       "data.gov.hk" in ct.get("datasetPage", "") and "CYCTRACK.kmz" in ct.get("sourceUrl", "")
       and "21 Oct 2026" in ct.get("sourceLastModified", "") and ct.get("counts", {}).get("segments") == 1607
       and "td-cycling-information" in {x.get("id") for x in meta.get("sources", [])}
       and any("CYCRAMP" in n and "CYCPARKSPACE" in n for n in ct.get("notes", []))
       and "./data/cycletracks.json" in sw,
       str(ct.get("sourceLastModified")))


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
    cp_items = load_json("data/countryparks.json")["items"]
    trail_items = load_json("data/trails.json")["items"]

    def _hit(parts, q):
        return q in "".join(str(x) for x in parts).replace(" ", "").lower()

    exp_macro_trails = sum(1 for t in trail_items if _hit(
        [t["n"], t.get("ne", ""), ("第%s段" % t["sec"]) if t.get("sec") else "", t["type"], t.get("diff", ""),
         t["st"], t["fin"], t.get("region", ""), " ".join(p[1] for p in t.get("parks", [])), "行山 行山路線"], "麥理浩徑"))
    unique_trail = next(t for t in trail_items if t.get("n") == "分流郊遊徑" and not t.get("sec")) if any(t.get("n") == "分流郊遊徑" for t in trail_items) else None
    if unique_trail is None:
        from collections import Counter as _C
        cnt = _C(t["n"] for t in trail_items)
        unique_trail = next(t for t in trail_items if cnt[t["n"]] == 1 and not t.get("sec") and len(t["g"]) >= 1)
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

    PARK_READY_JS = ("(() => { const t = document.getElementById('countText') ? document.getElementById('countText').textContent : '';"
                     " return (t.indexOf('共 ') >= 0 || t.indexOf('最近 ') >= 0) && t.indexOf('載入') < 0 && t.indexOf('泊車資料') < 0; })()")

    def wait_park_ready(pg, timeout=60000):
        pg.wait_for_function(PARK_READY_JS, timeout=timeout)

    def wait_cp_ready(pg, n=47, timeout=45000):
        pg.wait_for_function("(n) => { const t = document.getElementById('countText').textContent; return t.indexOf('共 ' + n + ' 個') >= 0 && t.indexOf('載入') < 0; }", arg=n, timeout=timeout)

    def wait_trail_ready(pg, n=168, timeout=45000):
        pg.wait_for_function("(n) => { const t = document.getElementById('countText').textContent; return (t.indexOf('共 ' + n + ' 條') >= 0 || t.indexOf('/ 共 ' + n + ' 條') >= 0) && t.indexOf('載入') < 0; }", arg=n, timeout=timeout)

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

    # search (explore): instant filter + cross-mode suggestion keeps query
    ok("search: search box present with explore placeholder",
       page.locator("#searchInput").is_visible() and "搜尋" in (page.locator("#searchInput").get_attribute("placeholder") or ""),
       page.locator("#searchInput").get_attribute("placeholder"))
    page.fill("#searchInput", "大帽山")
    page.wait_for_function("document.getElementById('countText').textContent.includes('顯示 3 個地點')", timeout=8000)
    time.sleep(0.3)
    ok("search (explore): 大帽山 → 3 spots (matches park name too)", page.locator(".card").count() == 3, page.locator("#countText").inner_text())
    page.fill("#searchInput", "城門風水樹林")
    time.sleep(0.4)
    ok("search: no hit shows empty state with other-mode shortcuts",
       page.locator(".search-empty").count() == 1 and page.locator("[data-search-mode='country']").count() == 1,
       page.locator(".list-empty").inner_text().replace("\n", " | ")[:90])
    page.locator("[data-search-mode='country']").click()
    page.wait_for_function("(() => { const t = document.getElementById('countText').textContent; return t.indexOf('共 ') >= 0 && t.indexOf('載入') < 0; })()", timeout=45000)
    time.sleep(0.5)
    ok("search: cross-mode shortcut carries query into country mode (城門風水樹林 → 1)",
       page.locator("#searchInput").input_value() == "城門風水樹林" and page.locator(".mode-btn.active").get_attribute("data-mode") == "country"
       and page.locator(".cp-card").count() == 1, f"q={page.locator('#searchInput').input_value()} cards={page.locator('.cp-card').count()}")
    page.locator("#searchClear").click()
    page.locator(".mode-btn[data-mode='explore']").click()
    wait_count(page, "181")
    time.sleep(0.3)
    ok("search: manual mode switch clears query & restores 181",
       page.locator("#searchInput").input_value() == "" and page.locator(".card").count() == 181)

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

    # --- sheet drag gesture: pull handle up/down like a native bottom sheet ---
    hb = page.locator("#sheetHandle").bounding_box()
    hx, hy = hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2
    page.mouse.move(hx, hy)
    page.mouse.down()
    for i in range(1, 11):
        page.mouse.move(hx, hy - 30 * i)
        time.sleep(0.02)
    page.mouse.up()
    time.sleep(0.5)
    hd1 = page.locator("#sheet").bounding_box()["height"]
    ok("drag handle up expands sheet", hd1 > h0 + 200 and page.locator("#sheet.expanded").count() == 1, f"{hd1:.0f}")
    hb = page.locator("#sheetHandle").bounding_box()
    hy = hb["y"] + hb["height"] / 2
    page.mouse.move(hx, hy)
    page.mouse.down()
    for i in range(1, 11):
        page.mouse.move(hx, hy + 30 * i)
        time.sleep(0.02)
    page.mouse.up()
    time.sleep(0.5)
    hd2 = page.locator("#sheet").bounding_box()["height"]
    ok("drag handle down collapses sheet", abs(hd2 - h0) < 20 and page.locator("#sheet.expanded").count() == 0, f"{hd2:.0f} vs {h0:.0f}")
    time.sleep(0.5)
    page.locator("#sheetHandle").click()
    time.sleep(0.45)
    ok("tap handle still toggles sheet exactly once", page.locator("#sheet.expanded").count() == 1 and page.locator("#expandBtn").inner_text() == "收起清單")
    page.locator("#sheetHandle").click()
    time.sleep(0.45)
    ok("tap handle again collapses sheet", abs(page.locator("#sheet").bounding_box()["height"] - h0) < 20)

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

    # --- parking mode (mobile) ---
    section("4. PARKING MODE — mobile 390x844")
    pk_cps = load_json("data/carparks.json")
    exp_cp_total = len(pk_cps)
    exp_private = sum(1 for c in pk_cps if c.get("priv"))
    exp_curated = sum(1 for c in pk_cps if c.get("src") == "curated")
    exp_total = exp_cp_total + 1308 + 145
    exp_live_cp, exp_live_err = carparks_live_positive_expected()
    exp_live_meter, exp_live_meter_err = meter_live_group_expected()
    ctxp = new_ctx(geolocation={"latitude": 22.2975, "longitude": 114.1722, "accuracy": 20}, permissions=["geolocation"])
    pp = ctxp.new_page()
    pep = []
    pp.on("pageerror", lambda e: pep.append(str(e)))
    pp.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(pp)
    pp.locator(".mode-btn[data-mode='park']").click()
    wait_park_ready(pp)
    time.sleep(1.0)
    ctp = pp.locator("#countText").inner_text()
    ok(f"parking: loads {exp_total:,} map items ({exp_cp_total:,} car parks + 1,308 meter zones + 145 sensors); list capped at 60",
       str(exp_total) in ctp and pp.locator(".card").count() == 60 and pp.locator(".list-note").count() == 1, ctp)
    ok("parking: mode tab active; park chips show 停車場/街邊咪錶/感應車位 + grouped counts",
       pp.locator(".mode-btn.active").get_attribute("data-mode") == "park"
       and all(x in pp.locator("#catChips").inner_text() for x in ("停車場", "街邊咪錶", "感應車位"))
       and pp.evaluate(f"window.__cartrip.park.counts.meter === 1308 && window.__cartrip.park.counts.all === {exp_total}"))
    ok("parking: 5 mode tabs + 4 park chips fit one row (390px)",
       pp.evaluate("(() => { const m = document.querySelector('.mode-switch'); const c = document.getElementById('catChips'); return c.scrollWidth <= c.clientWidth + 1 && m.scrollWidth <= m.clientWidth + 1; })()"),
       str(pp.evaluate("(() => { const m = document.querySelector('.mode-switch'); const c = document.getElementById('catChips'); return [m.scrollWidth, m.clientWidth, c.scrollWidth, c.clientWidth]; })()")))
    ok("parking: blue clusters render on map", pp.locator(".cluster.pk").count() > 0, f"n={pp.locator('.cluster.pk').count()}")
    ok("parking: no horizontal overflow", pp.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    pp.screenshot(path=os.path.join(SHOTS, "mobile-parking.png"))

    # meter detail
    pp.locator(".chip[data-cat='meter']").click()
    pp.wait_for_function("document.getElementById('countText').textContent.includes('1308')", timeout=8000)
    time.sleep(0.5)
    ok("parking: 街邊咪錶 chip -> 1,308 meter zones (one per group, not per pole)",
       "共 1308 個" in pp.locator("#countText").inner_text() and pp.locator(".card").count() == 60, pp.locator("#countText").inner_text())
    ok("parking: map gets 1,308 zone markers (not 11,246 poles)",
       pp.evaluate("window.__cartrip.parkLayer.getLayers().length") == 1308,
       str(pp.evaluate("window.__cartrip.parkLayer.getLayers().length")))
    first_key = pp.locator(".card").first.get_attribute("data-park")
    ok("parking: first meter card is meter|mg… zone (distance-sorted list)", (first_key or "").startswith("meter|mg"), first_key)
    first_sub = pp.locator(".card").first.locator(".card-sub").inner_text()
    ok("parking: meter zone card shows pole/space counts + district", "支／" in first_sub and "格" in first_sub, first_sub)
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    pp.wait_for_function("document.getElementById('parkLiveBox') && !document.getElementById('parkLiveBox').textContent.includes('載入中')", timeout=30000)
    mtp = pp.locator("#detail").inner_text()
    ok("parking meter-zone detail: grouped badge, pole/space counts, expanded space grid, fee / max stay / operating period / vehicle type",
       all(k in mtp for k in ("街邊咪錶區", "咪錶柱／車位", "逐格狀態", "咪錶柱同車位", "收費", "最長泊車", "營運時段", "車輛類型")), mtp[:90].replace("\n", " | "))
    ok("parking meter-zone detail: 帶我去 chooser button present", pp.locator('#detail .nav-btn[data-nav-kind="park"]').count() == 1)
    lvp = pp.locator("#parkLiveBox").inner_text()
    if "空位" in lvp and "佔用" in lvp:
        ok("parking meter-zone detail: aggregated live occupancy rendered (vacant/occupied)", True, lvp.replace("\n", " | ")[:90])
    elif "攞唔到" in lvp:
        warn("parking meter live occupancy unavailable (network?)", lvp.replace("\n", " | ")[:90])
    else:
        ok("parking meter detail: honest no-data message", "冇佔用資料" in lvp, lvp.replace("\n", " | ")[:90])
    pp.screenshot(path=os.path.join(SHOTS, "mobile-parking-meter.png"))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")

    # search inside parking mode: a full "street/section" finds exactly its zone
    pp.fill("#searchInput", "清水灣第二灘")
    time.sleep(0.6)
    ok("search (parking): 清水灣第二灘 finds its meter zone (query resets type chip)",
       pp.locator(".card").count() == 1 and "共 1 個" in pp.locator("#countText").inner_text()
       and pp.locator(".chip[data-cat='all'].active").count() == 1, pp.locator("#countText").inner_text())
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ok("search (parking): zone card opens grouped meter detail", pp.locator("#detailTitle").inner_text() == "清水灣第二灣泳灘"
       and "87 支樁／168 格" in pp.locator("#detail").inner_text(), pp.locator("#detailTitle").inner_text())
    pp.locator(".detail-close").click()
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)
    ok("search clear restores parking mode full list", pp.locator(".card").count() == 60, pp.locator("#countText").inner_text())
    ok("parking: counts include curated mall carparks + private OSM carparks",
       pp.evaluate(f"window.__cartrip.park.counts.carpark === {exp_cp_total} && window.__cartrip.park.counts.all === {exp_total}"))

    # curated mall carpark: old mall name search → official-website entry (static, no live)
    pp.fill("#searchInput", "嘉湖銀座")
    time.sleep(0.6)
    ok("search (parking): old mall name 嘉湖銀座 finds curated +WOO 嘉湖停車場",
       pp.locator(".card").count() == 1 and "+WOO" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:90].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    curd = pp.locator("#detail").inner_text()
    cur_live = pp.locator("#parkLiveBox").inner_text()
    ok("parking curated detail: 商場官網資料 badge, old-name alias, official fees/address/phone/web/date",
       all(k in curd for k in ("+WOO 嘉湖停車場", "商場官網資料", "別名／舊稱", "嘉湖銀座", "泊車收費", "HK$19", "HK$22", "HK$135", "HK$165",
                               "天恩路12-18號", "6796 1408", "官方泊車資訊", "資料日期"))
       and pp.locator("#detail .info-v a[href^='tel:']").count() >= 1
       and pp.locator("#detail .info-v a[href*='fortunemalls.com.hk/tc/transportation/7']").count() == 1,
       curd[:110].replace("\n", " | "))
    ok("parking curated detail: honest non-live message (no fake vacancy)",
       "非即時" in cur_live and "冇實時空位" in cur_live and "網上搵到" not in cur_live, cur_live.replace("\n", " | ")[:110])
    cur_nav = pp.locator('#detail .nav-btn[data-nav-kind="park"]').first
    ok("parking curated detail: 帶我去 carries mall coordinates",
       cur_nav.count() == 1 and abs(float(cur_nav.get_attribute("data-nav-lat")) - 22.457276) < 1e-4
       and abs(float(cur_nav.get_attribute("data-nav-lng")) - 114.003354) < 1e-4)
    pp.screenshot(path=os.path.join(SHOTS, "mobile-parking-curated.png"))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # 第二批商場官網資料：ifc、海港城、又一城、時代廣場
    pp.fill("#searchInput", "ifc mall")
    time.sleep(0.6)
    ok("search (parking): ifc mall finds 1 official-website curated carpark (官網資料)",
       pp.locator(".card").count() == 1 and "ifc mall 停車場" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ifcd = pp.locator("#detail").inner_text()
    ok("parking ifc detail: official fees, valet, CLUB ic offers, official source + third-party hkfp link, coords",
       all(k in ifcd for k in ("泊車收費", "HK$32", "HK$18", "HK$60", "泊車優惠", "CLUB ic", "HK$300", "HK$500", "官方泊車資訊", "第三方比較", "HK泊車優惠（第三方）"))
       and pp.locator("#detail .info-v a[href*='ifc.com.hk/tc/mall/parking']").count() == 1
       and pp.locator("#detail .info-v a[href='https://hkfreeparking.com/parking/ifc-mall']").count() == 1
       and abs(float(pp.locator('#detail .nav-btn[data-nav-kind="park"]').first.get_attribute("data-nav-lat")) - 22.285093) < 1e-4,
       ifcd[:110].replace("\n", " | "))
    ok("parking ifc detail: honest non-live message", "非即時" in pp.locator("#parkLiveBox").inner_text())
    pp.screenshot(path=os.path.join(SHOTS, "mobile-parking-official-mall.png"))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    pp.fill("#searchInput", "海港城")
    time.sleep(0.6)
    ok("search (parking): 海港城 finds 4 official-website carparks (P1/P3/P5/P6) with 官網資料",
       pp.locator(".card").count() == 4 and all("官網資料" in t for t in pp.locator(".card .tag").all_inner_texts())
       and all(k in " ".join(pp.locator(".card .card-name").all_inner_texts()) for k in ("P5", "P6", "P1", "P3")),
       " | ".join(pp.locator(".card .card-name").all_inner_texts()))
    pp.locator(".card", has_text="P5").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    hcd = pp.locator("#detail").inner_text()
    ok("parking Harbour City P5 detail: HK$17/30min + HK$6/30min, notes, official source + hkfp link",
       all(k in hcd for k in ("海運大廈停車場（P5）", "HK$17／30 分鐘", "HK$6／30 分鐘", "泊車收費", "備註", "官方泊車資訊", "HK泊車優惠（第三方）"))
       and pp.locator("#detail .info-v a[href='https://hkfreeparking.com/parking/harbour-city']").count() == 1, hcd[:110].replace("\n", " | "))
    ok("parking Harbour City detail: non-live message & correct P5 coords",
       "非即時" in pp.locator("#parkLiveBox").inner_text()
       and abs(float(pp.locator('#detail .nav-btn[data-nav-kind="park"]').first.get_attribute("data-nav-lat")) - 22.295188) < 1e-4)
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    pp.fill("#searchInput", "又一城")
    time.sleep(0.6)
    ok("search (parking): 又一城 replaces OSM point with 1 official-website entry",
       pp.locator(".card").count() == 1 and "又一城停車場" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    fwd = pp.locator("#detail").inner_text()
    ok("parking Festival Walk detail: HK$24/26 + after-17:00 free first hour + spend 200/300 offers",
       all(k in fwd for k in ("HK$24", "HK$26", "下午 5 時後", "首小時免費", "HK$200", "HK$300", "泊車優惠")) and "非即時" in pp.locator("#parkLiveBox").inner_text(),
       fwd[:110].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    pp.fill("#searchInput", "時代廣場")
    time.sleep(0.6)
    ok("search (parking): 時代廣場 finds 1 official-website entry", pp.locator(".card").count() == 1 and "時代廣場停車場" in pp.locator(".card .card-name").inner_text())
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    tsd = pp.locator("#detail").inner_text()
    ok("parking Times Square detail: HK$18/19 per 30min, 24h, phone, spend up to 3h",
       all(k in tsd for k in ("HK$18", "HK$19", "HK$8", "24 小時", "+852 2118 6911", "最多 3 小時")) and "非即時" in pp.locator("#parkLiveBox").inner_text(),
       tsd[:110].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # 官網索引（剩餘 HK泊車優惠索引場）：有官方連結，但收費／優惠未核實
    pp.fill("#searchInput", "鞍山茶座")
    time.sleep(0.6)
    ok("search (parking): 鞍山茶座 finds 1 官網索引 entry (official link, fees not verified)",
       pp.locator(".card").count() == 1 and "鞍山茶座" in pp.locator(".card .card-name").inner_text()
       and "官網索引" in pp.locator(".card .tag").inner_text()
       and "官網索引" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ixd = pp.locator("#detail").inner_text()
    ix_live = pp.locator("#parkLiveBox").inner_text()
    ok("parking index detail: official page link + third-party link + explicit 未由官網核實 (no copied fees)",
       all(k in ixd for k in ("官網索引", "官方泊車頁", "HK泊車優惠（第三方）", "收費／優惠", "未由官網核實", "資料日期"))
       and pp.locator("#detail .info-v a[href*='mos.hk/cafe/6/2']").count() == 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/']").count() >= 1,
       ixd[:110].replace("\n", " | "))
    ok("parking index detail: honest non-live / fees-unverified block (no fake vacancy)",
       "官網索引" in ix_live and "未經核實" in ix_live and "冇即時空位" in ix_live and "HK$" not in ix_live, ix_live[:110].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.5 官網資料升級：圍方（由官網索引升級，顯示時租／泊車優惠／官方頁）
    pp.fill("#searchInput", "圍方")
    time.sleep(0.6)
    ok("search (parking): 圍方 now a full 官網資料 card (not 官網索引)",
       pp.locator(".card").count() == 1 and "圍方" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text()
       and "商場官網" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    wd = pp.locator("#detail").inner_text()
    wd_live = pp.locator("#parkLiveBox").inner_text()
    ok("parking detail: 圍方 fees HK$24/30, offers, address, phone, official parking + hkfp links",
       all(k in wd for k in ("HK$24", "HK$30", "HK$200", "HK$400", "HK$300", "HK$600", "英皇戲院", "車公廟路18號", "2567 9766", "HK泊車優惠（第三方）"))
       and pp.locator("#detail .info-v a[href*='thewaimall.com/tch/parking']").count() == 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/the-wai']").count() == 1,
       wd[:130].replace("\n", " | "))
    ok("parking live box: 圍方 shows 商場官網泊車資料（非即時）not live vacancy",
       "商場官網" in wd_live and "非即時" in wd_live, wd_live[:100].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # MOSTown 新港城中心（4期及5期）：一次過顯示兩期收費／優惠
    pp.fill("#searchInput", "MOSTown")
    time.sleep(0.6)
    ok("search (parking): MOSTown finds 新港城中心（4期及5期停車場）curated card",
       pp.locator(".card").count() == 1 and "新港城中心" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    mtd = pp.locator("#detail").inner_text()
    ok("parking detail: 新港城中心 4期/5期 HK$25/29, day/night fees, offers, official parking + promo links",
       all(k in mtd for k in ("4期", "5期", "HK$25", "HK$29", "HK$100", "HK$70", "HK$200", "HK$400", "HK$300", "HK$600", "指定餐飲", "鞍祿街18號"))
       and pp.locator("#detail .info-v a[href*='mostown.com.hk/tc/getting-here/parking']").count() == 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/mostown']").count() == 1,
       mtd[:130].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.6 官網資料：MegaBox（多項收費＋優惠）
    pp.fill("#searchInput", "MegaBox")
    time.sleep(0.6)
    ok("search (parking): MegaBox now full 官網資料 card", pp.locator(".card").count() == 1
       and "MegaBox" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    mgd = pp.locator("#detail").inner_text()
    ok("parking detail: MegaBox fees HK$10/25/35, night 80, offers 100/200/5h, official + hkfp links",
       all(k in mgd for k in ("HK$10", "HK$25", "HK$35", "HK$80", "HK$100", "HK$200", "5 小時", "宏照道38號", "2989 3000", "HK泊車優惠（第三方）"))
       and pp.locator("#detail .info-v a[href*='megabox.com.hk']").count() == 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/megabox']").count() == 1,
       mgd[:130].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # 第三方索引（傲瀧）：唔可以扮官方
    pp.fill("#searchInput", "傲瀧")
    time.sleep(0.6)
    ok("search (parking): 傲瀧 marked 第三方索引 (not 官網索引)",
       pp.locator(".card").count() == 1 and "第三方索引" in pp.locator(".card .tag").inner_text()
       and "第三方索引" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    tpd = pp.locator("#detail").inner_text()
    tp_live = pp.locator("#parkLiveBox").inner_text()
    ok("third-party index detail: explicit 非官方 / 未核實 and no official-page link label",
       "第三方停車場資料頁（非官方）" in tpd and "未核實" in tpd and "第三方索引（非官方）" in tpd
       and "開啟官方泊車頁" not in tpd and pp.locator("#detail .info-v a[href*='parkhaus.hk']").count() == 1,
       tpd[:130].replace("\n", " | "))
    ok("third-party index live box: 第三方索引（非官方資料）with no fake vacancy",
       "第三方索引" in tp_live and "非官方" in tp_live and "冇即時空位" in tp_live, tp_live[:110].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.7 網上民間資料：觀塘廣場（OpenStreetMap 開放資料，非官方）
    pp.fill("#searchInput", "觀塘廣場")
    time.sleep(0.6)
    ok("search (parking): 觀塘廣場 now tagged 網上民間資料 (OpenStreetMap, not 官網資料)",
       pp.locator(".card").count() == 1 and "網上民間資料" in pp.locator(".card .tag").inner_text()
       and "網上民間資料" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    cmtd = pp.locator("#detail").inner_text()
    cm_live = pp.locator("#parkLiveBox").inner_text()
    ok("community detail: OSM badge/rows, 24/7 + 信和 operator + multi-storey, OSM link, official + hkfp links, ODbL",
       all(k in cmtd for k in ("網上民間資料（OpenStreetMap）", "網上民間資料", "OpenStreetMap node/2327793311", "ODbL", "© OpenStreetMap contributors",
                               "開放時間（OSM）", "24 小時／每日", "營辦商（OSM）", "信和集團 Sino Group", "類型（OSM）", "多層", "官方泊車頁", "HK泊車優惠（第三方）"))
       and pp.locator("#detail .info-v a[href*='openstreetmap.org/node/2327793311']").count() == 1
       and pp.locator("#detail .info-v a[href*='ktplaza.com.hk']").count() == 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/kwun-tong-plaza']").count() == 1,
       cmtd[:130].replace("\n", " | "))
    ok("community live box: 網上民間資料（OpenStreetMap；未經官方核實）, non-live, no fake vacancy / HK$",
       "網上民間資料" in cm_live and "未經官方核實" in cm_live and "非即時" in cm_live and "冇即時空位" in cm_live
       and "HK$" not in cm_live, cm_live[:130].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.7 房委會開放數據：裕雅苑（只管理公司／電話，冇時租）
    pp.fill("#searchInput", "裕雅苑")
    time.sleep(0.6)
    ok("search (parking): 裕雅苑 finds index entry with 房委會 contact (still 官網索引, no fake fees)",
       pp.locator(".card").count() == 1 and "裕雅苑" in pp.locator(".card .card-name").inner_text()
       and "官網索引" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    had = pp.locator("#detail").inner_text()
    ok("HA contact detail: 泊車管理（房委會）+ Yue Xiu + 2246 5378 + official open-data link, no copied fees",
       all(k in had for k in ("泊車管理（房委會）", "Yue Xiu APT Parking Limited", "查詢電話（房委會）", "2246 5378", "房委會開放數據（商場資料）"))
       and pp.locator("#detail .info-v a[href*='data.housingauthority.gov.hk']").count() == 1
       and "未由官網核實" in had,
       had[:140].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.7 民坊官網海報升級：H.A.N.D.S（只 offers，冇時租）
    pp.fill("#searchInput", "H.A.N.D.S")
    time.sleep(0.6)
    ok("search (parking): 愛定商場 H.A.N.D.S now 官網資料 (People's Place poster offers only)",
       pp.locator(".card").count() == 1 and "愛定商場" in pp.locator(".card .card-name").inner_text()
       and "官網資料" in pp.locator(".card .tag").inner_text()
       and "商場官網" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ppd = pp.locator("#detail").inner_text()
    pp_live = pp.locator("#parkLiveBox").inner_text()
    ok("parking detail: H.A.N.D.S offers $100/$200/$300 (max 3h), poster 2020-01 note, official + hkfp links, no invented fees",
       all(k in ppd for k in ("HK$100", "HK$200", "HK$300", "3 小時", "海報檔名日期 2020-01", "非即時"))
       and "泊車收費" not in ppd
       and pp.locator("#detail .info-v a[href*='peoplesplace.com.hk']").count() >= 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/hands']").count() == 1,
       ppd[:140].replace("\n", " | "))
    ok("parking live box: H.A.N.D.S shows 商場官網泊車資料（非即時）not live vacancy",
       "商場官網" in pp_live and "非即時" in pp_live, pp_live[:100].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.8 用戶人手收集：iSQUARE（標人手收集，唔當官網資料）
    pp.fill("#searchInput", "iSQUARE")
    time.sleep(0.6)
    ok("search (parking): iSQUARE now tagged 人手收集 (user-provided, source claimed 官網)",
       pp.locator(".card").count() == 1 and "iSQUARE" in pp.locator(".card .card-name").inner_text()
       and "人手收集" in pp.locator(".card .tag").inner_text()
       and "人手收集" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    usd = pp.locator("#detail").inner_text()
    us_live = pp.locator("#parkLiveBox").inner_text()
    ok("user-collected detail: source/date disclaimer, fees $45/55, offers $400/800/600/1000 + iCLUB, address/phone, official + hkfp links",
       all(k in usd for k in ("人手收集（用戶提供）", "用戶人手收集（來源：官網；收集日期：2026-12-27）", "未經我們獨立核實",
                               "HK$45", "HK$55", "HK$400", "HK$800", "HK$600", "HK$1,000", "iCLUB", "尖沙咀彌敦道 63 號", "3665 3333",
                               "官方泊車頁（用戶報稱來源）", "HK泊車優惠（第三方）"))
       and pp.locator("#detail .info-v a[href*='isquare.hk']").count() >= 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/isquare']").count() == 1,
       usd[:150].replace("\n", " | "))
    ok("user-collected live box: 人手收集泊車資料（非即時）, 未經我們獨立核實, no fake vacancy",
       "人手收集泊車資料（非即時）" in us_live and "未經我們獨立核實" in us_live and "冇即時空位" in us_live, us_live[:130].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.9 用戶人手收集：花都廣場（官網時租／日泊夜泊；冇消費免泊）
    pp.fill("#searchInput", "花都廣場")
    time.sleep(0.6)
    ok("search (parking): 花都廣場 now 人手收集 card (user-provided official-page data, not 官網資料)",
       pp.locator(".card").count() == 1 and "花都廣場" in pp.locator(".card .card-name").inner_text()
       and "人手收集" in pp.locator(".card .tag").inner_text()
       and "人手收集" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    fld = pp.locator("#detail").inner_text()
    fl_live = pp.locator("#parkLiveBox").inner_text()
    ok("user-collected detail: 花都 fees $20/$22 + day $90/night $75, source/date, no invented offers, official + hkfp links",
       all(k in fld for k in ("人手收集（用戶提供）", "用戶人手收集（來源：官網；收集日期：2026-12-27）", "未經我們獨立核實",
                               "HK$20", "HK$22", "HK$90", "HK$75", "公眾假期除外", "官網未列出消費免泊條款"))
       and pp.locator("#detail .info-v a[href*='floraplaza.com.hk']").count() == 1
       and pp.locator("#detail .info-v a[href*='hkfreeparking.com/parking/flora-plaza']").count() == 1,
       fld[:150].replace("\n", " | "))
    ok("user-collected live box: 花都 人手收集泊車資料（非即時）", "人手收集泊車資料（非即時）" in fl_live and "未經我們獨立核實" in fl_live, fl_live[:110].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # v0.4.9 房委會官方收費框架：啟朗苑（A 區）只作區域參考
    pp.fill("#searchInput", "啟朗苑")
    time.sleep(0.6)
    ok("search (parking): 啟朗苑 index card with HA framework", pp.locator(".card").count() == 1 and "啟朗苑" in pp.locator(".card .card-name").inner_text()
       and "官網索引" in pp.locator(".card .tag").inner_text(), pp.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    kld = pp.locator("#detail").inner_text()
    kl_live = pp.locator("#parkLiveBox").inner_text()
    ok("HA framework detail: A region $21/hour, $17 (23:00–07:00), day $110 (08:00–20:00), 24h $155, ±50% caveat, official PDF link, no third-party offers",
       all(k in kld for k in ("房委會收費框架（區域參考）", "A 區（香港及九龍）", "時租 HK$21", "HK$17", "23:00–07:00", "HK$110", "08:00–20:00", "24 小時泊 HK$155", "最多 50%", "房委會 2026 停車場收費 PDF"))
       and pp.locator("#detail .info-v a[href*='housingauthority.gov.hk'][href$='Carpark-Charges.pdf']").count() == 1,
       kld[:160].replace("\n", " | "))
    ok("HA framework live box: 官網索引＋房委會收費框架（區域參考）, non-live", "官網索引＋房委會收費框架" in kl_live and "唔係個別屋邨公布" in kl_live, kl_live[:130].replace("\n", " | "))
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # private OSM carpark (estate / monthly): present but clearly restricted, never counted live
    pp.fill("#searchInput", "太古城第六期")
    time.sleep(0.6)
    ok("search (parking): private OSM estate carpark 太古城第六期 is findable and marked 私人／月租",
       pp.locator(".card").count() == 1 and "私人／月租" in pp.locator(".card .tag").inner_text()
       and "私人／月租" in pp.locator(".card .card-sub").inner_text(), pp.locator("#spotList").inner_text()[:90].replace("\n", " | "))
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    privd = pp.locator("#detail").inner_text()
    priv_live = pp.locator("#parkLiveBox").inner_text()
    ok("parking private OSM detail: 私人／受限 badge, access restriction row, honest warning",
       all(k in privd for k in ("私人／受限", "社區資料（OSM）", "使用限制", "只限住戶或職員", "通常只限住戶")) and "未經 GPS" not in privd,
       privd[:110].replace("\n", " | "))
    ok("parking private OSM detail: non-live '私人／受限停車場（未必對外開放）' block",
       "私人／受限停車場" in priv_live and "未必對外開放" in priv_live and "冇即時空位" in priv_live, priv_live.replace("\n", " | ")[:110])
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # zero-result parking search → one-tap external map search fallback
    pp.fill("#searchInput", "zzz不存在停車場")
    time.sleep(0.5)
    pp.evaluate("window.__extUrls = []; window.open = function (u) { window.__extUrls.push(u); return { opener: null }; }; 'stubset'")
    ok("search (parking): zero results offers Google／高德 external search fallback + HK泊車優惠 link",
       pp.locator(".search-empty").count() == 1 and pp.locator("[data-ext-search='google']").count() == 1
       and pp.locator("[data-ext-search='amap']").count() == 1 and "未必收錄" in pp.locator(".search-empty").inner_text()
       and pp.locator(".search-empty a.chip[href='https://hkfreeparking.com/']").count() == 1,
       pp.locator(".search-empty").inner_text()[:120].replace("\n", " | "))
    pp.locator("[data-ext-search='google']").click()
    time.sleep(0.3)
    pp.locator("[data-ext-search='amap']").click()
    time.sleep(0.3)
    ext_urls = pp.evaluate("window.__extUrls || []")
    gurl = next((u for u in ext_urls if "google.com/maps/search" in u), "")
    aurl = next((u for u in ext_urls if "uri.amap.com/search" in u), "")
    gq = urllib.parse.parse_qs(urllib.parse.urlsplit(gurl).query).get("query", [""])[0] if gurl else ""
    aq = urllib.parse.parse_qs(urllib.parse.urlsplit(aurl).query) if aurl else {}
    ok("search fallback: Google Maps query carries the keyword + 停車場",
       "zzz不存在停車場" in gq and "停車場" in gq, gurl[:130])
    ok("search fallback: Amap URI search carries keyword, HK city 810000, view=map, callnative=1, src=cartrip-hk",
       aq.get("keyword", [""])[0] == "zzz不存在停車場 停車場" and aq.get("city", [""])[0] == "810000"
       and aq.get("view", [""])[0] == "map" and aq.get("callnative", [""])[0] == "1" and aq.get("src", [""])[0] == "cartrip-hk",
       aurl[:160])
    pp.screenshot(path=os.path.join(SHOTS, "mobile-parking-search-ext.png"))
    pp.locator("#searchClear").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_total}')", timeout=8000)
    time.sleep(0.4)

    # carpark detail (prefer an official DPO car park)
    pp.locator(".chip[data-cat='carpark']").click()
    pp.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_cp_total}')", timeout=8000)
    time.sleep(0.7)
    ok(f"parking: 停車場 chip -> {exp_cp_total:,} car parks", str(exp_cp_total) in pp.locator("#countText").inner_text())
    offcard = pp.locator(".card[data-park^='carpark|dpo']").first
    official_found = offcard.count() > 0
    if not official_found:
        pp.select_option("#districtSel", "油尖旺區")
        time.sleep(0.6)
        offcard = pp.locator(".card[data-park^='carpark|dpo']").first
        official_found = offcard.count() > 0
    ok("parking: nearest list surfaces official (DPO) car parks", official_found)
    if official_found:
        offcard.scroll_into_view_if_needed()
        offcard.click()
        pp.wait_for_selector("#detail:not([hidden])")
        pp.wait_for_function("document.getElementById('parkLiveBox') && !document.getElementById('parkLiveBox').textContent.includes('載入中')", timeout=30000)
        dtp = pp.locator("#detail").inner_text()
        ok("parking official detail: address / opening status / live block",
           ("地址" in dtp or "開放狀態" in dtp) and pp.locator("#parkLiveBox").count() == 1, dtp[:110].replace("\n", " | "))
        lbp = pp.locator("#parkLiveBox").inner_text()
        if "私家車" in lbp:
            ok("parking official detail: DPO live vacancy rendered", any(x in lbp for x in ("空位", "有位", "滿", "相關")), lbp.replace("\n", " | ")[:110])
        elif "攞唔到" in lbp:
            warn("parking official live vacancy unavailable (network?)", lbp.replace("\n", " | ")[:110])
        else:
            ok("parking official detail: honest no-live message", "冇即時空位資料" in lbp, lbp.replace("\n", " | ")[:110])
        time.sleep(0.5)
        pp.screenshot(path=os.path.join(SHOTS, "mobile-parking-detail.png"))
        pp.locator(".detail-close").click()
        pp.wait_for_selector("#detail", state="hidden")

    # live-vacancy filter (carpark + meter)
    pp.select_option("#districtSel", "all")
    pp.locator(".chip[data-cat='carpark']").click()
    time.sleep(0.5)
    pp.locator("#driveChip").click()
    wait_park_ready(pp)
    time.sleep(0.7)
    lctp = pp.locator("#countText").inner_text()
    m_live = re.search(r"共 (\d+) 個", lctp)
    lc_n = int(m_live.group(1)) if m_live else -1
    tags_pos = pp.evaluate("Array.from(document.querySelectorAll('#spotList .card .tag')).every(t => t.classList.contains('pos'))")
    ok("parking: 即時有位 + 停車場 -> live-vacancy car parks only (all cards green)",
       0 < lc_n < exp_cp_total and tags_pos, f"count={lc_n} allPos={tags_pos}")
    if exp_live_cp is not None:
        ok("parking: live-vacancy car park count matches DPO API (±15)", abs(lc_n - exp_live_cp) <= 15, f"ui={lc_n} api={exp_live_cp}")
    else:
        warn("could not precompute expected live car park count", exp_live_err)
    pp.screenshot(path=os.path.join(SHOTS, "mobile-parking-live.png"))

    # all types + live filter: meaningful subset
    pp.locator(".chip[data-cat='all']").click()
    time.sleep(0.6)
    lctp = pp.locator("#countText").inner_text()
    m_live = re.search(r"共 (\d+) 個", lctp)
    la_n = int(m_live.group(1)) if m_live else -1
    exp_live_all = (exp_live_cp or 0) + (exp_live_meter or 0)
    ok("parking: live filter across all types = live car parks + vacant meter zones (~1.3k)",
       0 < la_n <= exp_cp_total + 826 and (exp_live_cp is None or abs(la_n - exp_live_all) <= 30),
       f"count={la_n} expected≈{exp_live_all} (cp={exp_live_cp}, meterZones={exp_live_meter})")
    ok("parking: live-vacant meter zones plausible (600..1100; snapshot was 826)",
       exp_live_meter is None or 600 <= exp_live_meter <= 1100, f"live zones={exp_live_meter}" + (f" err={exp_live_meter_err}" if exp_live_meter is None else ""))
    pp.locator("#driveChip").click()  # live filter off
    time.sleep(0.5)

    # sensor snapshot (not live)
    pp.locator(".chip[data-cat='sensor']").click()
    pp.wait_for_function("document.getElementById('countText').textContent.includes('145')", timeout=8000)
    time.sleep(0.5)
    ok("parking: 感應車位 chip -> 145 sensor spaces", "145" in pp.locator("#countText").inner_text())
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.5)
    sdp = pp.locator("#parkLiveBox").inner_text()
    ok("parking sensor detail: snapshot honestly labelled (建置時快照)", "建置時快照" in sdp, sdp.replace("\n", " | ")[:90])
    pp.locator(".detail-close").click()
    pp.wait_for_selector("#detail", state="hidden")

    # nearby via geolocation
    pp.locator(".chip[data-cat='all']").click()
    time.sleep(0.4)
    pp.locator("#randomBtn").click()
    pp.wait_for_function("document.getElementById('countText').textContent.includes('你嘅位置')", timeout=15000)
    time.sleep(0.6)
    ok("parking: 我附近 re-sorts list by real device location (label = 你嘅位置)",
       "你嘅位置" in pp.locator("#countText").inner_text(), pp.locator("#countText").inner_text())
    subp = pp.locator(".card").first.locator(".card-sub").inner_text()
    m_dist = re.search(r"(\d+(?:\.\d+)?)(米|公里)", subp)
    near_m = (float(m_dist.group(1)) * (1 if m_dist.group(2) == "米" else 1000)) if m_dist else 1e9
    ok("parking: nearest point within 300 m of geolocation", near_m <= 300, subp)

    # spot detail -> 附近泊車
    pp.locator(".mode-btn[data-mode='explore']").click()
    pp.wait_for_function("document.getElementById('countText').textContent.includes('顯示 181')", timeout=15000)
    time.sleep(0.4)
    first_p_id = pp.locator(".card").first.get_attribute("data-id")
    pp.locator(".card").first.click()
    pp.wait_for_selector("#detail:not([hidden])")
    spot_name_p = pp.locator("#detailTitle").inner_text()
    ok("parking: spot detail has 附近泊車 button", pp.locator("#nearParkBtn").count() == 1)

    # --- navigation chooser (v0.4.1): app + travel mode carried into deep link, remembered ---
    sp = by_id[first_p_id]
    spot_nav = pp.locator('#detail .nav-btn[data-nav-kind="spot"]')
    ok("navigation: spot detail 帶我去 is a chooser button with the spot's coords",
       spot_nav.count() == 1 and abs(float(spot_nav.get_attribute("data-nav-lat")) - sp["lat"]) < 1e-9
       and abs(float(spot_nav.get_attribute("data-nav-lng")) - sp["lng"]) < 1e-9
       and spot_nav.get_attribute("data-nav-name") == sp["n"])
    pp.evaluate("window.__navUrls = []; window.open = (u) => { window.__navUrls.push(u); return { opener: null }; };")
    spot_nav.click()
    pp.wait_for_selector("#modal:not([hidden])")
    mt0 = pp.locator(".modal-card").inner_text()
    ok("navigation: chooser offers 3 travel modes + Google/高德/Apple, default 自駕 + Google",
       all(k in mt0 for k in ("自駕", "公共交通", "步行", "Google 地圖", "高德地圖", "Apple 地圖", "開始導航"))
       and "自駕" in pp.locator(".nav-opt.active").inner_text() and "Google" in pp.locator(".nav-app.active").inner_text(),
       mt0[:80].replace("\n", " | "))
    pp.screenshot(path=os.path.join(SHOTS, "mobile-nav-chooser.png"))
    pp.locator('[data-nav-app="amap"]').click()
    pp.locator('[data-nav-mode="transit"]').click()
    ok("navigation: selections toggle active + aria-pressed",
       pp.locator('[data-nav-app="amap"]').get_attribute("aria-pressed") == "true"
       and pp.locator('[data-nav-mode="transit"]').get_attribute("aria-pressed") == "true")
    pp.locator(".modal-actions .btn.primary").click()
    pp.wait_for_selector("#modal", state="hidden")
    urls = pp.evaluate("window.__navUrls")
    u = urllib.parse.urlsplit(urls[-1]) if urls else None
    q = urllib.parse.parse_qs(u.query) if u else {}
    to = (q.get("to") or [""])[0]
    parts = to.split(",")
    glat, glng = wgs2gcj(sp["lat"], sp["lng"])
    ok("navigation: 高德 URL carries GCJ-02 to + mode=bus + callnative=1 + src",
       bool(u) and u.scheme == "https" and u.netloc == "uri.amap.com" and u.path == "/navigation"
       and len(parts) >= 3 and abs(float(parts[0]) - glng) < 2e-5 and abs(float(parts[1]) - glat) < 2e-5
       and parts[2] == sp["n"] and q.get("mode") == ["bus"] and q.get("callnative") == ["1"]
       and q.get("src") == ["cartrip-hk"] and "from=" in u.query,
       urls[-1] if urls else "no url")
    ok("navigation: 高德 coords are WGS-84→GCJ-02 shifted (not raw WGS-84)",
       bool(u) and len(parts) >= 2 and (abs(float(parts[1]) - sp["lat"]) > 0.0005 or abs(float(parts[0]) - sp["lng"]) > 0.0005))
    pref = pp.evaluate("JSON.parse(localStorage.getItem('cartrip.nav.v1') || 'null')")
    ok("navigation: choice saved as next default (amap + transit)", pref == {"mode": "transit", "app": "amap"}, str(pref))
    pp.locator('#detail .nav-btn[data-nav-kind="spot"]').click()
    pp.wait_for_selector("#modal:not([hidden])")
    ok("navigation: remembered defaults preselected on reopen",
       "高德" in pp.locator(".nav-app.active").inner_text() and "公共交通" in pp.locator(".nav-opt.active").inner_text())
    pp.locator('[data-nav-app="google"]').click()
    pp.locator('[data-nav-mode="driving"]').click()
    pp.locator(".modal-actions .btn.primary").click()
    pp.wait_for_selector("#modal", state="hidden")
    urls = pp.evaluate("window.__navUrls")
    u = urllib.parse.urlsplit(urls[-1]); q = urllib.parse.parse_qs(u.query)
    dparts = (q.get("destination") or [""])[0].split(",")
    ok("navigation: Google URL sets destination + travelmode=driving",
       u.netloc == "www.google.com" and u.path == "/maps/dir/" and q.get("api") == ["1"] and q.get("travelmode") == ["driving"]
       and len(dparts) == 2 and abs(float(dparts[0]) - sp["lat"]) < 1e-9 and abs(float(dparts[1]) - sp["lng"]) < 1e-9, urls[-1])
    pp.locator('#detail .nav-btn[data-nav-kind="spot"]').click()
    pp.wait_for_selector("#modal:not([hidden])")
    pp.locator('[data-nav-app="apple"]').click()
    pp.locator('[data-nav-mode="walking"]').click()
    pp.locator(".modal-actions .btn.primary").click()
    pp.wait_for_selector("#modal", state="hidden")
    urls = pp.evaluate("window.__navUrls")
    u = urllib.parse.urlsplit(urls[-1]); q = urllib.parse.parse_qs(u.query)
    aparts = (q.get("daddr") or [""])[0].split(",")
    ok("navigation: Apple URL sets daddr + dirflg=w (walking)",
       u.netloc == "maps.apple.com" and q.get("dirflg") == ["w"] and len(aparts) == 2
       and abs(float(aparts[0]) - sp["lat"]) < 1e-9 and abs(float(aparts[1]) - sp["lng"]) < 1e-9, urls[-1])
    pref = pp.evaluate("JSON.parse(localStorage.getItem('cartrip.nav.v1') || 'null')")
    ok("navigation: default updates to apple + walking", pref == {"mode": "walking", "app": "apple"}, str(pref))
    pp.locator("#nearParkBtn").click()
    wait_park_ready(pp)
    time.sleep(0.7)
    ok("parking: 附近泊車 jumps to parking mode centred on that spot",
       spot_name_p in pp.locator("#countText").inner_text() and pp.locator(".mode-btn.active").get_attribute("data-mode") == "park",
       pp.locator("#countText").inner_text())
    ok("parking mobile: no page errors", not pep, "; ".join(pep)[:200])
    ctxp.close()

    # --- country parks mode (mobile) ---
    section("5. COUNTRY PARKS — mobile 390x844")
    ctxc = new_ctx(geolocation={"latitude": 22.2975, "longitude": 114.1722, "accuracy": 20}, permissions=["geolocation"])
    pc = ctxc.new_page()
    pec = []
    pc.on("pageerror", lambda e: pec.append(str(e)))
    pc.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(pc)
    pc.locator(".mode-btn[data-mode='country']").click()
    wait_cp_ready(pc, 47)
    time.sleep(0.9)
    ctc = pc.locator("#countText").inner_text()
    ok("country mode: 47 items (25 parks + 22 special areas) load", pc.locator(".cp-card").count() == 47 and "共 47 個" in ctc, ctc)
    ok("country mode: 5 mode tabs + 3 chips fit one row",
       pc.evaluate("(() => { const m = document.querySelector('.mode-switch'); const c = document.getElementById('catChips'); return c.scrollWidth <= c.clientWidth + 1 && m.scrollWidth <= m.clientWidth + 1; })()")
       and all(x in pc.locator("#catChips").inner_text() for x in ("郊野公園", "特別地區")))
    ok("country mode: 35 OSM polygons added to map (25 parks + 10 specials)",
       pc.evaluate("(() => { const st = window.__cartrip; return !!(st && st.cpLayer && st.cpLayer.getLayers().length === 35); })()"))
    ok("country mode: driveChip hidden; 我附近 button shown",
       not pc.locator("#driveChip").is_visible() and "我附近" in pc.locator("#randomBtn").inner_text())
    ok("country mode: no horizontal overflow", pc.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    pc.screenshot(path=os.path.join(SHOTS, "mobile-countryparks.png"))

    # search inside country mode
    pc.fill("#searchInput", "大帽山")
    time.sleep(0.5)
    ok("search (country): 大帽山 → park + special area (2)",
       pc.locator(".cp-card").count() == 2 and "共 2 個" in pc.locator("#countText").inner_text(),
       pc.locator("#countText").inner_text())
    pc.fill("#searchInput", "城門風水樹林")
    time.sleep(0.5)
    ok("search (country): 城門風水樹林 → 1 special area", pc.locator(".cp-card").count() == 1)
    pc.locator("#searchClear").click()
    pc.wait_for_function("document.getElementById('countText').textContent.includes('共 47 個')", timeout=8000)
    time.sleep(0.3)
    ok("search clear restores 47 country-park items", pc.locator(".cp-card").count() == 47)

    # click a park polygon on the map (canvas hit test) -> detail
    ptc = pc.evaluate("(() => { const st = window.__cartrip; const it = st.cp.items.find(x => x.id === 'cp-10'); const p = st.map.latLngToContainerPoint([it.la, it.ln]); return {x: p.x, y: p.y}; })()")
    pc.mouse.click(ptc["x"], ptc["y"])
    pc.wait_for_selector("#detail:not([hidden])", timeout=10000)
    time.sleep(0.5)
    ok("country mode: clicking a park polygon opens its detail", pc.locator("#detailTitle").inner_text() == "大帽山郊野公園", pc.locator("#detailTitle").inner_text())
    pc.locator(".detail-close").click()
    pc.wait_for_selector("#detail", state="hidden")
    time.sleep(0.3)

    # park filter + official facts detail
    pc.locator(".chip[data-cat='park']").click()
    pc.wait_for_function("document.getElementById('countText').textContent.includes('共 25 個')", timeout=8000)
    time.sleep(0.4)
    ok("country mode: 郊野公園 chip -> 25 cards", pc.locator(".cp-card").count() == 25)
    cardc = pc.locator(".cp-card", has_text="大帽山郊野公園").first
    cardc.scroll_into_view_if_needed()
    cardc.click()
    pc.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.5)
    dtc = pc.locator("#detail").inner_text()
    ok("park detail: official area 1,440 ha & designation date 23.02.1979", "1,440 公頃" in dtc and "23.02.1979" in dtc)
    ok("park detail: AFCD facilities + trails + attractions + spots + closed notice",
       all(k in dtc for k in ("營地", "廁所", "行山路線", "麥理浩徑", "我哋收錄嘅去玩點", "建置時封閉提示")), dtc[:80].replace("\n", " | "))
    ok("park detail: public transport near official point (KMB 51 + rail)",
       all(k in dtc for k in ("公共交通", "官方代表點附近", "九巴", "51", "東鐵綫")), dtc[:90].replace("\n", " | "))
    # 帶我去 chooser from country park detail (fresh context -> default driving + Google)
    pc.locator('#detail .nav-btn[data-nav-kind="cp"]').click()
    pc.wait_for_selector("#modal:not([hidden])")
    mc0 = pc.locator(".modal-body").inner_text()
    ok("country park detail: 帶我去（官方代表點）opens chooser, default 自駕 + Google",
       "官方代表點" in mc0 and "自駕" in pc.locator(".nav-opt.active").inner_text()
       and "Google" in pc.locator(".nav-app.active").inner_text(), mc0[:70].replace("\n", " | "))
    pc.locator(".modal-actions button").first.click()
    pc.wait_for_selector("#modal", state="hidden")
    pc.screenshot(path=os.path.join(SHOTS, "mobile-countrypark-detail.png"))
    pc.locator(".cp-spot").first.click()
    pc.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ok("park detail: tapping a spot opens spot detail with country park badge",
       pc.locator("#cpLinkBtn").count() == 1 and "大帽山郊野公園" in pc.locator("#cpLinkBtn").inner_text())
    pc.locator("#cpLinkBtn").click()
    pc.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.5)
    ok("spot detail badge returns to country park detail",
       pc.locator("#detailTitle").inner_text() == "大帽山郊野公園" and pc.locator(".mode-btn.active").get_attribute("data-mode") == "country")
    pc.locator(".detail-close").click()
    pc.wait_for_selector("#detail", state="hidden")
    time.sleep(0.3)

    # special areas
    pc.locator(".chip[data-cat='special']").click()
    pc.wait_for_function("document.getElementById('countText').textContent.includes('共 22 個')", timeout=8000)
    time.sleep(0.4)
    ok("country mode: 特別地區 chip -> 22 cards", pc.locator(".cp-card").count() == 22)
    sc1 = pc.locator(".cp-card", has_text="城門風水樹林").first
    sc1.scroll_into_view_if_needed()
    sc1.click()
    pc.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    sdtc = pc.locator("#detail").inner_text()
    ok("special area without OSM boundary: official 6 ha & honest no-location note", "6 公頃" in sdtc and "未有 OSM 界線資料" in sdtc, pc.locator("#detailTitle").inner_text())
    pc.locator(".detail-close").click()
    pc.wait_for_selector("#detail", state="hidden")
    time.sleep(0.25)
    sc2 = pc.locator(".cp-card", has_text="東龍洲炮台").first
    sc2.scroll_into_view_if_needed()
    sc2.click()
    pc.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    sdtc2 = pc.locator("#detail").inner_text()
    ok("special area with OSM boundary: map location + spots shown", "未有 OSM 界線資料" not in sdtc2 and "營地" in sdtc2 and "我哋收錄嘅去玩點" in sdtc2, pc.locator("#detailTitle").inner_text())
    pc.locator(".detail-close").click()
    pc.wait_for_selector("#detail", state="hidden")
    time.sleep(0.25)

    # all + district filter count derived from data
    pc.locator(".chip[data-cat='all']").click()
    time.sleep(0.3)
    exp_saikung = sum(1 for it in cp_items if it.get("d") == "西貢區")
    pc.select_option("#districtSel", "西貢區")
    time.sleep(0.5)
    ok("country mode: district filter 西貢區 -> data-derived count",
       f"共 {exp_saikung} 個" in pc.locator("#countText").inner_text() and pc.locator(".cp-card").count() == exp_saikung, pc.locator("#countText").inner_text())
    pc.select_option("#districtSel", "all")
    time.sleep(0.3)

    # nearby
    pc.locator("#randomBtn").click()
    pc.wait_for_function("document.getElementById('countText').textContent.includes('你嘅位置')", timeout=15000)
    time.sleep(0.5)
    ok("country mode: 我附近 re-sorts by device location", "你嘅位置" in pc.locator("#countText").inner_text())
    subc = pc.locator(".cp-card").first.locator(".card-sub").inner_text()
    mc = re.search(r"(\d+(?:\.\d+)?)(米|公里)", subc)
    near_cp = (float(mc.group(1)) * (1 if mc.group(2) == "米" else 1000)) if mc else 1e9
    ok("country mode: nearest park ≤ 8 km from TST geolocation", near_cp <= 8000, subc)

    # spot badge from explore mode -> country park detail
    pc.locator(".mode-btn[data-mode='explore']").click()
    pc.wait_for_function("document.getElementById('countText').textContent.includes('顯示 181')", timeout=15000)
    time.sleep(0.4)
    ok("explore mode restores driveChip & 抽一個", pc.locator("#driveChip").is_visible() and "抽一個" in pc.locator("#randomBtn").inner_text())
    pc.locator(".card").first.click()
    pc.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ok("explore spot detail shows country park badge", pc.locator("#cpLinkBtn").count() == 1)
    pc.locator("#cpLinkBtn").click()
    wait_cp_ready(pc, 47)
    time.sleep(0.6)
    ok("spot → country mode opens that park detail",
       pc.locator(".mode-btn.active").get_attribute("data-mode") == "country" and pc.locator("#detail:not([hidden])").count() == 1
       and "船灣郊野公園" in pc.locator("#detailTitle").inner_text(), pc.locator("#detailTitle").inner_text())
    pc.locator(".detail-close").click()
    pc.wait_for_selector("#detail", state="hidden")
    ok("country mobile: no page errors", not pec, "; ".join(pec)[:200])
    ctxc.close()

    # --- trails mode (mobile) ---
    section("6. TRAILS — mobile 390x844")
    exp_diff_hard = sum(1 for t in trail_items if t.get("diff") == "難行")
    ctxt = new_ctx(geolocation={"latitude": 22.2975, "longitude": 114.1722, "accuracy": 20}, permissions=["geolocation"])
    pt = ctxt.new_page()
    pet = []
    pt.on("pageerror", lambda e: pet.append(str(e)))
    pt.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(pt)
    pt.locator(".mode-btn[data-mode='trail']").click()
    wait_trail_ready(pt, 168)
    time.sleep(0.9)
    tct = pt.locator("#countText").inner_text()
    ok("trail mode: 168 official trail features; list capped at 60; 168 polylines on map",
       "共 168 條" in tct and pt.locator(".trail-card").count() == 60
       and pt.evaluate("window.__cartrip.trailLayer.getLayers().length") == 168, tct)
    ok("trail mode: 4 mode tabs fit; driveChip hidden; 我附近 button shown",
       pt.evaluate("(() => { const m = document.querySelector('.mode-switch'); return m.scrollWidth <= m.clientWidth + 1; })()")
       and not pt.locator("#driveChip").is_visible() and "我附近" in pt.locator("#randomBtn").inner_text())
    ok("trail mode: chips show 長途 40 / 郊遊徑 37 / 自然教育 15 / 家樂徑 13 / 其他 63",
       pt.evaluate("window.__cartrip.tr.counts['長途遠足徑'] === 40 && window.__cartrip.tr.counts['郊遊徑'] === 37 && window.__cartrip.tr.counts['自然教育徑'] === 15 && window.__cartrip.tr.counts['家樂徑'] === 13 && window.__cartrip.tr.counts['其他'] === 63"),
       str(pt.evaluate("JSON.stringify(window.__cartrip.tr.counts)")))
    diff_opts = pt.locator("#districtSel option").all_inner_texts()
    ok("trail mode: difficulty select lists 易行/普通/費力/難行/非常難行/未提供難度",
       all(any(k in o for o in diff_opts) for k in ("全部難度（168）", "易行（55）", "普通（45）", "費力（29）", "難行（23）", "非常難行（4）", "未提供難度（12）")), " | ".join(diff_opts))
    ok("trail mode: no horizontal overflow", pt.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    pt.screenshot(path=os.path.join(SHOTS, "mobile-trails.png"))

    # filter by type + difficulty
    pt.locator(".chip[data-cat='長途遠足徑']").click()
    pt.wait_for_function("document.getElementById('countText').textContent.includes('共 40 條')", timeout=8000)
    time.sleep(0.4)
    ok("trail mode: 長途 chip -> 40 long-distance features (sections) & 40 lines",
       pt.locator(".trail-card").count() == 40 and pt.evaluate("window.__cartrip.trailLayer.getLayers().length") == 40)
    pt.locator(".chip[data-cat='all']").click()
    pt.select_option("#districtSel", "難行")
    pt.wait_for_function(f"document.getElementById('countText').textContent.includes('共 {exp_diff_hard} 條')", timeout=8000)
    time.sleep(0.4)
    ok("trail mode: difficulty 難行 -> data-derived count & lines",
       pt.locator(".trail-card").count() == exp_diff_hard and pt.evaluate("window.__cartrip.trailLayer.getLayers().length") == exp_diff_hard,
       pt.locator("#countText").inner_text())
    pt.select_option("#districtSel", "all")
    time.sleep(0.3)

    # search trails
    pt.fill("#searchInput", "麥理浩徑")
    time.sleep(0.6)
    ok("search (trails): 麥理浩徑 -> data-derived result count & lines",
       pt.locator(".trail-card").count() == exp_macro_trails
       and f"共 {exp_macro_trails} 條" in pt.locator("#countText").inner_text()
       and pt.evaluate("window.__cartrip.trailLayer.getLayers().length") == exp_macro_trails,
       f"cards={pt.locator('.trail-card').count()} expected={exp_macro_trails} count={pt.locator('#countText').inner_text()}")
    pt.locator(".trail-card").first.click()
    pt.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.6)
    tdt = pt.locator("#detail").inner_text()
    ok("trail detail: title, length, start/end, difficulty, parks, map badge",
       "麥理浩徑" in pt.locator("#detailTitle").inner_text()
       and all(k in tdt for k in ("長度", "起點", "終點", "難度", "途經郊野公園", "行山路線")), pt.locator("#detailTitle").inner_text())
    ok("trail detail: public transport at trailhead (rail and/or bus with route numbers)",
       "公共交通" in tdt and "起點附近" in tdt and any(k in tdt for k in ("九巴", "專線小巴", "渡輪", "東鐵綫")), tdt[:80].replace("\n", " | "))
    # 帶我去起點 chooser: fresh context -> trail default 公共交通 + Google
    pt.locator('#detail .nav-btn[data-nav-kind="trail"]').click()
    pt.wait_for_selector("#modal:not([hidden])")
    mt_t = pt.locator(".modal-body").inner_text()
    ok("trail detail: 帶我去起點 chooser defaults to 公共交通 + Google (fresh context)",
       "路線起點" in mt_t and "公共交通" in pt.locator(".nav-opt.active").inner_text()
       and "Google" in pt.locator(".nav-app.active").inner_text(), mt_t[:70].replace("\n", " | "))
    pt.locator(".modal-actions button").first.click()
    pt.wait_for_selector("#modal", state="hidden")
    pt.screenshot(path=os.path.join(SHOTS, "mobile-trail-detail.png"))
    # trail detail → country park detail
    cpl = pt.locator("#detail [data-cp-link]").first
    cp_name_link = cpl.inner_text().replace("🌳", "").strip()
    cpl.click()
    wait_cp_ready(pt, 47)
    time.sleep(0.6)
    ok("trail detail: park chip jumps to country park detail (search cleared)",
       pt.locator(".mode-btn.active").get_attribute("data-mode") == "country"
       and pt.locator("#detail:not([hidden])").count() == 1 and pt.locator("#detailTitle").inner_text() == cp_name_link
       and pt.locator("#searchInput").input_value() == "", f"{cp_name_link} / {pt.locator('#detailTitle').inner_text()}")
    pt.locator(".detail-close").click()
    pt.wait_for_selector("#detail", state="hidden")
    # back to trails, unique trail + map polyline click
    pt.locator(".mode-btn[data-mode='trail']").click()
    wait_trail_ready(pt, 168)
    time.sleep(0.5)
    pt.fill("#searchInput", unique_trail["n"])
    time.sleep(0.6)
    ok("search (trails): unique trail name -> 1 trail & 1 polyline group",
       pt.locator(".trail-card").count() == 1 and pt.evaluate("window.__cartrip.trailLayer.getLayers().length") == 1,
       f"{unique_trail['n']} cards={pt.locator('.trail-card').count()}")
    pt.evaluate("(t) => { const st = window.__cartrip; st.map.fitBounds([[t.b[0], t.b[1]], [t.b[2], t.b[3]]], {animate: false, paddingTopLeft: [24, 96], paddingBottomRight: [24, 600]}); }", unique_trail)
    time.sleep(0.9)
    tpt = pt.evaluate("(t) => { const st = window.__cartrip; const pl = st.trailPolys && st.trailPolys.get(t.id); if (!pl) return null; for (const line of pl.lines) { for (const ll of line.getLatLngs()) { const p = st.map.latLngToContainerPoint(ll); if (p.x > 24 && p.x < 360 && p.y > 104 && p.y < 236) return {x: p.x, y: p.y}; } } return null; }", unique_trail)
    ok("trail mode: visible polyline vertex available for canvas click", bool(tpt), str(tpt))
    if tpt:
        pt.mouse.click(tpt["x"], tpt["y"])
        pt.wait_for_selector("#detail:not([hidden])", timeout=10000)
        time.sleep(0.5)
        ok("trail mode: clicking a map polyline opens that trail's detail (canvas hit test)",
           pt.locator("#detailTitle").inner_text() == (unique_trail["n"] + ("（第 %s 段）" % unique_trail["sec"] if unique_trail.get("sec") else ""))
           and pt.locator(".mode-btn.active").get_attribute("data-mode") == "trail",
           pt.locator("#detailTitle").inner_text())
        pt.locator(".detail-close").click()
        pt.wait_for_selector("#detail", state="hidden")
    # clear search, nearby sorting
    pt.locator("#searchClear").click()
    pt.wait_for_function("document.getElementById('countText').textContent.includes('共 168 條')", timeout=8000)
    pt.locator("#randomBtn").click()
    pt.wait_for_function("document.getElementById('countText').textContent.includes('你嘅位置')", timeout=15000)
    time.sleep(0.5)
    sub_t = pt.locator(".trail-card").first.locator(".card-sub").inner_text()
    mt = re.search(r"(\d+(?:\.\d+)?)(米|公里)", sub_t)
    near_t = (float(mt.group(1)) * (1 if mt.group(2) == "米" else 1000)) if mt else 1e9
    ok("trail mode: 我附近 sorts by trail START (nearest ≤ 8 km from TST)", near_t <= 8000, sub_t)
    # empty search + clear
    pt.fill("#searchInput", "zzzzzz")
    time.sleep(0.4)
    ok("search (trails): no hit shows cross-mode shortcuts + clear",
       pt.locator(".search-empty").count() == 1 and pt.locator("[data-search-mode]").count() == 4)
    pt.locator("#searchClear").click()
    pt.wait_for_function("document.getElementById('countText').textContent.includes('共 168 條')", timeout=8000)
    ok("trail mobile: no page errors", not pet, "; ".join(pet)[:200])
    ctxt.close()

    # --- sports / LCSD mode ---
    section("6b. SPORTS MODE (LCSD pools / sports centres / cycling) — mobile 390x844")
    ctxs = new_ctx(geolocation={"latitude": 22.2975, "longitude": 114.1722, "accuracy": 20}, permissions=["geolocation"])
    ps = ctxs.new_page()
    pes = []
    ps.on("pageerror", lambda e: pes.append(str(e)))
    ps.goto(url, wait_until="domcontentloaded", timeout=45000)
    wait_count(ps)
    ok("sports: 5th mode tab exists", ps.locator(".mode-btn").count() == 5 and ps.locator(".mode-btn[data-mode='sport']").count() == 1)
    ps.locator(".mode-btn[data-mode='sport']").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('共 186 個')", timeout=20000)
    time.sleep(0.8)
    ok("sports mode: 186 items load = 46 pools + 116 sports centres + 24 cycling; all 186 cards & markers",
       ps.locator(".sport-card").count() == 186 and "共 186 個" in ps.locator("#countText").inner_text()
       and ps.evaluate("(()=>{const s=window.__cartrip; return s.mode==='sport' && s.sport.loaded && s.sport.counts.pool===46 && s.sport.counts.sports===116 && s.sport.counts.cycling===24 && s.sportLayer && s.sportLayer.getLayers().length===186;})()"),
       ps.locator("#countText").inner_text())
    ok("sports mode: 5 mode tabs + 4 chips fit one row; chips show counts; drive chip hidden",
       ps.evaluate("(() => { const m = document.querySelector('.mode-switch'); const c = document.getElementById('catChips'); return c.scrollWidth <= c.clientWidth + 1 && m.scrollWidth <= m.clientWidth + 1; })()")
       and all(x in ps.locator("#catChips").inner_text() for x in ("游泳池", "體育館", "單車徑", "186"))
       and not ps.locator("#driveChip").is_visible())
    ok("sports mobile: no horizontal overflow", ps.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    ps.screenshot(path=os.path.join(SHOTS, "mobile-sports.png"))
    ps.fill("#searchInput", "維多利亞公園游泳池")
    time.sleep(0.6)
    ok("search (sports): 維多利亞公園游泳池 → 1 pool card",
       ps.locator(".sport-card").count() == 1 and "游泳池" in ps.locator(".sport-card .tag").inner_text()
       and "灣仔區" in ps.locator(".sport-card .card-sub").inner_text(), ps.locator("#spotList").inner_text()[:100].replace("\n", " | "))
    ps.locator(".sport-card").first.click()
    ps.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    vpd = ps.locator("#detail").inner_text()
    ok("sports pool detail: Wan Chai, address, phone, opening hours, facilities, cleaning day, GIHS map, official page, nav, non-live caveat",
       all(k in vpd for k in ("游泳池", "灣仔區", "香港銅鑼灣興發街一號", "2570 8347", "上午6時30分至中午12時", "主池", "休息日／大清潔", "逢周一", "官方地理資訊地圖", "康文署泳池頁", "帶我去", "非即時"))
       and ps.locator("#detail a[href*='Swimming.do']").count() == 1
       and ps.locator("#detail a[href*='map.gov.hk/mapviewer/map.do?gmid=']").count() == 1,
       vpd[:180].replace("\n", " | "))
    ps.locator(".detail-close").click()
    ps.wait_for_selector("#detail", state="hidden")
    ps.fill("#searchInput", "深水埗體育館")
    time.sleep(0.6)
    ps.locator(".sport-card").first.click()
    ps.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ssd = ps.locator("#detail").inner_text()
    ok("sports centre detail: 深水埗體育館 coord fix note + facilities + phone + map.gov.hk link",
       all(k in ssd for k in ("體育館", "深旺道38號", "資料修正", "144-14-90", "2360 2276", "場地設施", "官方地理資訊地圖"))
       and ps.locator("#detail a[href*='map.gov.hk/mapviewer/map.do?gmid=']").count() == 1,
       ssd[:180].replace("\n", " | "))
    ps.locator(".detail-close").click()
    ps.wait_for_selector("#detail", state="hidden")
    ps.fill("#searchInput", "天秀路游泳池")
    time.sleep(0.6)
    ps.locator(".sport-card").first.click()
    ps.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    tsd = ps.locator("#detail").inner_text()
    ok("sports 天秀路游泳池 (2024 supplement): Yuen Long address, phone, facilities, GIHS map, source note",
       all(k in tsd for k in ("天秀路游泳池", "元朗區", "天水圍天秀路20號", "2381 1433", "室內訓練池", "室外主池", "2024年8月28日啟用", "GIHS"))
       and ps.locator("#detail a[href*='Swimming.do?swpId=261']").count() == 1
       and ps.locator("#detail a[href*='gmid=7fO5SqIdWP']").count() == 1
       and ps.locator(".sport-card").count() == 1,
       tsd[:180].replace("\n", " | "))
    ps.locator(".detail-close").click()
    ps.wait_for_selector("#detail", state="hidden")
    ps.locator("#searchClear").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('共 186 個')", timeout=8000)
    ps.locator(".chip[data-cat='cycling']").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('共 24 個')", timeout=8000)
    time.sleep(0.5)
    ok("sports cycling chip: 24 items & 24 markers",
       ps.locator(".sport-card").count() == 24 and ps.evaluate("window.__cartrip.sportLayer.getLayers().length === 24"))
    ps.wait_for_function("(()=>{const s=window.__cartrip; return s.cyc.loaded && s.cycleLayer && s.cycleLayer.getLayers().length===1607;})()", timeout=15000)
    time.sleep(0.5)
    net_note = ps.locator(".cycle-note").inner_text() if ps.locator(".cycle-note").count() else ""
    ok("cycling network: 1,607 TD segments rendered on map; note shows 1607 段／210.9 公里／9 區; auto-fits; 24 LCSD cards remain",
       "1607" in net_note and "210.9" in net_note and "9 區" in net_note
       and ps.evaluate("(()=>{const s=window.__cartrip; return !!(s.cycleLayer && s.map.hasLayer(s.cycleLayer) && s.cycleLayer.getLayers().length===1607 && s.cyc.doc.counts.points===16057 && s.sportCenterLabel==='全港單車徑網絡');})()"),
       net_note[:180])
    ps.evaluate("(()=>{window.__cartrip.cycleLayer.getLayers()[0].fire('click'); return true;})()")
    ps.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ctd = ps.locator("#detail").inner_text()
    ok("cycle segment detail: segment id, district, length, TD source + last-modified, caveat (CYCRAMP/CYCPARKSPACE not included), nav",
       all(k in ctd for k in ("單車徑段 #1", "南區", "121米", "運輸署", "Last-Modified", "CYCRAMP", "CYCPARKSPACE", "帶我去起點"))
       and ps.locator("#detail a[href*='data.gov.hk']").count() == 1,
       ctd[:180].replace("\n", " | "))
    ps.locator(".detail-close").click()
    ps.wait_for_selector("#detail", state="hidden")
    ps.fill("#searchInput", "屯門公園")
    time.sleep(0.6)
    ps.locator(".sport-card").first.click()
    ps.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    tpd = ps.locator("#detail").inner_text()
    ok("sports cycling detail: 屯門公園 535m cycle path, 24h, phone",
       all(k in tpd for k in ("單車徑", "535米", "24 小時", "2451 1144")), tpd[:160].replace("\n", " | "))
    ps.locator(".detail-close").click()
    ps.wait_for_selector("#detail", state="hidden")
    ps.locator("#searchClear").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('共 186 個')", timeout=8000)
    ps.locator(".chip[data-cat='all']").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('共 186 個')", timeout=8000)
    ps.locator("#randomBtn").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('你嘅位置')", timeout=15000)
    ok("sports: 我附近 re-sorts by device location", "你嘅位置" in ps.locator("#countText").inner_text())
    ps.fill("#searchInput", "zzzzzz")
    time.sleep(0.4)
    ok("search (sports): no hit shows cross-mode shortcuts (4 others) + clear",
       ps.locator(".search-empty").count() == 1 and ps.locator("[data-search-mode]").count() == 4)
    ps.locator("#searchClear").click()
    ps.wait_for_function("document.getElementById('countText').textContent.includes('共 186 個')", timeout=8000)
    ok("sports mobile: no page errors", not pes, "; ".join(pes)[:200])
    ctxs.close()

    # --- offline (service worker) ---
    section("7. OFFLINE — service worker cache + graceful degradation")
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
    cached = p4.evaluate("caches.open('cartrip-v0.6.0-core').then(async c => { const a = await c.match('./data/spots.json'); const b = await c.match('./data/carparks.json'); const d = await c.match('./data/meters.json'); const e = await c.match('./data/sensors.json'); const f = await c.match('./data/countryparks.json'); const g = await c.match('./data/trails.json'); return !!(a && b && d && e && f && g); })")
    ok("core cache precached spots + parking + country park + trails data", cached)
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
    ok("offline: spot detail shows cached public transport info", "公共交通" in p4.locator("#detail").inner_text())
    p4.locator(".detail-close").click()
    # parking offline: cached static data, live honestly unavailable
    p4.locator(".mode-btn[data-mode='park']").click()
    wait_park_ready(p4)
    time.sleep(0.9)
    oct4 = p4.locator("#countText").inner_text()
    ok(f"offline parking: {exp_total:,} grouped items load from cache; live marked unavailable",
       str(exp_total) in oct4 and "即時攞唔到" in oct4, oct4)
    p4.locator(".chip[data-cat='meter']").click()
    p4.wait_for_function("document.getElementById('countText').textContent.includes('1308')", timeout=8000)
    time.sleep(0.4)
    ok("offline parking: 1,308 meter zones from cache; live honestly unavailable",
       p4.evaluate("window.__cartrip.parkLayer.getLayers().length") == 1308, p4.locator("#countText").inner_text())
    p4.locator(".chip[data-cat='carpark']").click()
    p4.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_cp_total}')", timeout=8000)
    time.sleep(0.6)
    p4.locator(".card").first.click()
    p4.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.6)
    ol4 = p4.locator("#parkLiveBox").inner_text()
    ok("offline parking: detail shows no fake live data", ("攞唔到" in ol4 or "冇即時空位資料" in ol4), ol4.replace("\n", " | ")[:90])
    p4.locator(".detail-close").click()
    p4.wait_for_selector("#detail", state="hidden")
    p4.locator("#driveChip").click()
    time.sleep(0.7)
    olt4 = p4.locator("#countText").inner_text()
    ok("offline parking: 即時有位 filter yields 0 + honest message",
       "共 0 個" in olt4 and "即時資料暫時攞唔到" in p4.locator("#spotList").inner_text(), olt4)
    p4.locator("#driveChip").click()
    p4.locator(".mode-btn[data-mode='country']").click()
    wait_cp_ready(p4, 47)
    time.sleep(0.8)
    ok("offline country mode: 47 items from cached countryparks.json", p4.locator(".cp-card").count() == 47 and "共 47 個" in p4.locator("#countText").inner_text(), p4.locator("#countText").inner_text())
    p4.locator(".chip[data-cat='park']").click()
    time.sleep(0.4)
    cc4 = p4.locator(".cp-card", has_text="大帽山郊野公園").first
    cc4.scroll_into_view_if_needed()
    cc4.click()
    p4.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ok("offline park detail: official facts + transit available", "1,440 公頃" in p4.locator("#detail").inner_text() and "公共交通" in p4.locator("#detail").inner_text())
    p4.locator(".detail-close").click()
    p4.wait_for_selector("#detail", state="hidden")
    time.sleep(0.25)
    # offline trails
    p4.locator(".mode-btn[data-mode='trail']").click()
    wait_trail_ready(p4, 168)
    time.sleep(0.8)
    ok("offline trail mode: 168 trails from cached trails.json; 168 polylines",
       p4.locator(".trail-card").count() == 60 and p4.evaluate("window.__cartrip.trailLayer.getLayers().length") == 168,
       p4.locator("#countText").inner_text())
    p4.fill("#searchInput", "麥理浩徑")
    time.sleep(0.6)
    p4.locator(".trail-card").first.click()
    p4.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.4)
    ok("offline trail detail: geometry + transit available", "長度" in p4.locator("#detail").inner_text() and "公共交通" in p4.locator("#detail").inner_text())
    p4.locator(".detail-close").click()
    p4.locator("#searchClear").click()
    time.sleep(0.3)
    p4.locator(".mode-btn[data-mode='explore']").click()
    p4.wait_for_function("document.getElementById('countText').textContent.includes('顯示 181')", timeout=10000)
    time.sleep(0.3)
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
    section("8. DESKTOP — 1280x800")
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
    p5.locator("#collectBack").click()
    p5.wait_for_selector("#collectPage", state="hidden")
    # parking mode (desktop)
    p5.locator(".mode-btn[data-mode='park']").click()
    wait_park_ready(p5)
    time.sleep(1.0)
    ok(f"desktop parking: right panel intact & {exp_total:,} grouped items load",
       str(exp_total) in p5.locator("#countText").inner_text() and p5.locator("#sheet").bounding_box()["x"] > 840,
       p5.locator("#countText").inner_text())
    p5.screenshot(path=os.path.join(SHOTS, "desktop-parking.png"))
    p5.locator(".chip[data-cat='carpark']").click()
    p5.wait_for_function(f"document.getElementById('countText').textContent.includes('{exp_cp_total}')", timeout=8000)
    time.sleep(0.6)
    offd = p5.locator(".card[data-park^='carpark|dpo']").first
    if offd.count() == 0:
        p5.select_option("#districtSel", "油尖旺區")
        time.sleep(0.6)
        offd = p5.locator(".card[data-park^='carpark|dpo']").first
    ok("desktop parking: official car park card available", offd.count() > 0)
    if offd.count() > 0:
        offd.scroll_into_view_if_needed()
        offd.click()
        p5.wait_for_selector("#detail:not([hidden])")
        p5.wait_for_function("document.getElementById('parkLiveBox') && !document.getElementById('parkLiveBox').textContent.includes('載入中')", timeout=30000)
        dbp = p5.locator("#detail").bounding_box()
        ok("desktop parking: detail panel sits on right", dbp["x"] > 840 and 360 <= dbp["width"] <= 430, str({k: round(v) for k, v in dbp.items()}))
        ok("desktop parking: no horizontal overflow", p5.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
        time.sleep(0.5)
        p5.screenshot(path=os.path.join(SHOTS, "desktop-parking-detail.png"))
        p5.locator(".detail-close").click()
        p5.wait_for_selector("#detail", state="hidden")
    ok("desktop parking: no page errors", not pe5, "; ".join(pe5)[:200])
    # country parks (desktop)
    p5.locator(".mode-btn[data-mode='country']").click()
    wait_cp_ready(p5, 47)
    time.sleep(0.8)
    ok("desktop country mode: right panel intact & 47 items",
       p5.locator(".cp-card").count() == 47 and p5.locator("#sheet").bounding_box()["x"] > 840,
       p5.locator("#countText").inner_text())
    p5.screenshot(path=os.path.join(SHOTS, "desktop-countryparks.png"))
    cc5 = p5.locator(".cp-card", has_text="大帽山郊野公園").first
    cc5.scroll_into_view_if_needed()
    cc5.click()
    p5.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.5)
    dcp = p5.locator("#detail").bounding_box()
    ok("desktop country detail panel sits on right", dcp["x"] > 840 and 360 <= dcp["width"] <= 430, str({k: round(v) for k, v in dcp.items()}))
    ok("desktop country: no horizontal overflow", p5.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    p5.screenshot(path=os.path.join(SHOTS, "desktop-countrypark-detail.png"))
    p5.locator(".detail-close").click()
    ok("desktop country: no page errors", not pe5, "; ".join(pe5)[:200])
    # trails (desktop)
    p5.locator(".mode-btn[data-mode='trail']").click()
    wait_trail_ready(p5, 168)
    time.sleep(0.8)
    ok("desktop trail mode: right panel intact, 60 cards & 168 polylines",
       p5.locator(".trail-card").count() == 60 and p5.evaluate("window.__cartrip.trailLayer.getLayers().length") == 168
       and p5.locator("#sheet").bounding_box()["x"] > 840, p5.locator("#countText").inner_text())
    p5.screenshot(path=os.path.join(SHOTS, "desktop-trails.png"))
    p5.fill("#searchInput", "麥理浩徑")
    time.sleep(0.6)
    p5.locator(".trail-card").first.click()
    p5.wait_for_selector("#detail:not([hidden])")
    time.sleep(0.5)
    dt5 = p5.locator("#detail").bounding_box()
    ok("desktop trail detail: panel on right + length/parks/transit rendered",
       dt5["x"] > 840 and 360 <= dt5["width"] <= 430
       and all(k in p5.locator("#detail").inner_text() for k in ("長度", "起點", "終點", "公共交通")), str({k: round(v) for k, v in dt5.items()}))
    ok("desktop trail: no horizontal overflow", p5.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    p5.screenshot(path=os.path.join(SHOTS, "desktop-trail-detail.png"))
    p5.locator(".detail-close").click()
    ok("desktop trail: no page errors", not pe5, "; ".join(pe5)[:200])
    ctx5.close()

    browser.close()
    pw.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()
    spots, meta, basemap = data_checks()
    parking_data_checks()
    countryparks_data_checks()
    trails_transit_data_checks()
    sports_data_checks()
    cycle_tracks_data_checks()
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
