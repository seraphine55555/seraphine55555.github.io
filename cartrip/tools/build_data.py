# -*- coding: utf-8 -*-
"""車遊香港：把官方開放數據 + OSM 整理成 app 用嘅 data/*.json。

跑法（要用有 pyproj 嘅 interpreter）：
    C:\\Users\\Administrator\\.dsh\\tools\\playwright-venv\\Scripts\\python.exe tools\\build_data.py

輸入（tools/_raw/，由 fetch_sources.py 下載）：
    AFCD_Campsite.csv, AFCD_Barbecue_Site.csv, AFCD_Toilet.csv, cp_shelter_tc.csv,
    AFCD_Visitor_Centre_tc.csv, lcsd_bbqs.json, lcsd_beaches.json,
    overpass_fishing_parking.json, td_carpark_basic.json,
    hksar_18_district_boundary.json
輸出：
    data/spots.json, data/basemap.json, data/carparks.json, data/meta.json
"""
import csv
import io
import json
import math
import os
import sys
from datetime import datetime, timezone, timedelta

from pyproj import Transformer

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw")
OUT = os.path.normpath(os.path.join(HERE, "..", "data"))
os.makedirs(OUT, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------- helpers ----------
def read_csv(fn):
    b = open(os.path.join(RAW, fn), "rb").read()
    for enc in ("utf-8-sig", "utf-8", "big5hkscs", "cp950", "utf-16"):
        try:
            t = b.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError("cannot decode " + fn)
    rows = list(csv.reader(io.StringIO(t)))
    return rows[0], rows[1:]


def clean(s):
    if s is None:
        return ""
    return " ".join(str(s).split()).strip()


def nan_ok(v):
    return v not in ("", "N/A", "N.A.", "n/a", "-", "NIL")


def num(v, default=None):
    try:
        return float(str(v).strip())
    except Exception:
        return default


def fix_latlng(a, b):
    """官方 CSV 有啲欄名調轉；用香港範圍 (lat 22.1-22.6, lng 113.8-114.5) 校正。"""
    a, b = num(a), num(b)
    if a is None or b is None:
        return None
    if 22.0 <= a <= 22.7 and 113.7 <= b <= 114.6:
        return a, b
    if 22.0 <= b <= 22.7 and 113.7 <= a <= 114.6:
        return b, a
    return None


def dms(v):
    """'114-5-42' / '22-26-29' -> decimal degrees。

    康文署來源有錯資料協調（例如 '113-99-128'：分/秒 >= 60），呢種情況
    唔可以憑空 normalize，回傳 None 交由 caller 剔除。
    """
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    neg = s.startswith("-")
    s = s.lstrip("-")
    parts = [p for p in s.replace(":", "-").replace(" ", "-").split("-") if p != ""]
    try:
        d = float(parts[0])
        m = float(parts[1]) if len(parts) > 1 else 0.0
        sec = float(parts[2]) if len(parts) > 2 else 0.0
    except ValueError:
        return None
    if m >= 60 or sec >= 60:
        return None
    val = d + m / 60.0 + sec / 3600.0
    return -val if neg else val


def hav(lat1, lng1, lat2, lng2):
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(a)))


def load_districts():
    g = json.load(open(os.path.join(RAW, "hksar_18_district_boundary.json"), encoding="utf-8-sig"))
    out = []
    for f in g["features"]:
        pr = f["properties"]
        geom = f["geometry"]
        polys = []
        if geom["type"] == "Polygon":
            polys = [geom["coordinates"]]
        elif geom["type"] == "MultiPolygon":
            polys = geom["coordinates"]
        for poly in polys:
            out.append({
                "zh": pr.get("地區", ""),
                "en": pr.get("District", ""),
                "rings": poly,  # [outer, hole...]
            })
    return out, g


def point_in_ring(lat, lng, ring):
    x, y = lng, lat
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def district_of(lat, lng, districts):
    for d in districts:
        rings = d["rings"]
        if point_in_ring(lat, lng, rings[0]):
            in_hole = any(point_in_ring(lat, lng, h) for h in rings[1:])
            if not in_hole:
                return d["zh"], d["en"]
    return "", ""


# ---------- Douglas-Peucker for basemap ----------
def _sq_seg_dist(p, a, b):
    x, y = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return (x - ax) ** 2 + (y - ay) ** 2
    t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    px, py = ax + t * dx, ay + t * dy
    return (x - px) ** 2 + (y - py) ** 2


def dp(points, tol):
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    tol2 = tol * tol
    while stack:
        s, e = stack.pop()
        if e <= s + 1:
            continue
        best, idx = -1.0, s
        for i in range(s + 1, e):
            d = _sq_seg_dist(points[i], points[s], points[e])
            if d > best:
                best, idx = d, i
        if best > tol2:
            keep[idx] = True
            stack.append((s, idx))
            stack.append((idx, e))
    return [p for i, p in enumerate(points) if keep[i]]


def simplify_ring(ring, tol):
    if ring[0] == ring[-1]:
        ring = ring[:-1]
    # close ring for DP, then open again
    closed = ring + [ring[0]]
    simp = dp(closed, tol)
    if simp[0] != simp[-1]:
        simp.append(simp[0])
    return simp


def simplify_basemap(tol):
    src = json.load(open(os.path.join(RAW, "hksar_18_district_boundary.json"), encoding="utf-8-sig"))
    feats = []
    for f in src["features"]:
        geom = f["geometry"]
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        new_polys = []
        for poly in polys:
            new_polys.append([[[round(x, 5), round(y, 5)] for x, y in simplify_ring(r, tol)] for r in poly])
        pr = f["properties"]
        feats.append({
            "type": "Feature",
            "properties": {"zh": pr.get("地區", ""), "en": pr.get("District", "")},
            "geometry": {"type": "MultiPolygon" if len(new_polys) > 1 else "Polygon",
                         "coordinates": new_polys if len(new_polys) > 1 else new_polys[0]},
        })
    fc = {"type": "FeatureCollection", "features": feats}
    return fc


# ---------- load sources ----------
def load_camps(districts):
    h, rows = read_csv("AFCD_Campsite.csv")
    out = []
    for r in rows:
        if len(r) < 18:
            continue
        ll = fix_latlng(r[16], r[17])
        if not ll:
            print("  skip camp (bad latlng):", r[:3])
            continue
        lat, lng = ll
        dzh, _ = district_of(lat, lng, districts)
        x = []
        if nan_ok(clean(r[7])):
            x.append(["水源", clean(r[7])])
        if nan_ok(clean(r[9])):
            tents = clean(r[9])
            tent_map = {"Less than 20": "少於 20 個", "20 - 50": "20 至 50 個", "More than 50": "多於 50 個"}
            x.append(["營位", tent_map.get(tents, tents)])
        if nan_ok(clean(r[11])):
            x.append(["開放時間", clean(r[11])])
        out.append({
            "id": None, "cat": "camp",
            "n": clean(r[2]) or clean(r[0]), "ne": clean(r[0]),
            "p": clean(r[5]) if clean(r[5]) not in ("N/A",) else "",
            "pe": clean(r[4]) if clean(r[4]) not in ("N/A",) else "",
            "lat": round(lat, 6), "lng": round(lng, 6),
            "d": dzh,
            "a": clean(r[3]),
            "x": x,
            "ph": clean(r[13]) if nan_ok(clean(r[13])) else clean(r[12]),
            "w": clean(r[15]) if clean(r[15]).startswith("http") else clean(r[14]),
        })
    return out


def load_bbq_afcd(districts):
    h, rows = read_csv("AFCD_Barbecue_Site.csv")
    tr = Transformer.from_crs("EPSG:2326", "EPSG:4326", always_xy=True)
    groups = {}
    order = []
    for r in rows:
        if len(r) < 14:
            continue
        e, n = num(r[12]), num(r[13])
        if e is None or n is None:
            continue
        lng, lat = tr.transform(e, n)
        area_zh = clean(r[5]) or clean(r[2])
        area_en = clean(r[3]) or clean(r[2])
        key = area_zh
        if key not in groups:
            groups[key] = {"zh": area_zh, "en": area_en, "p": clean(r[7]), "pe": clean(r[6]),
                           "sites": [], "w": clean(r[11]) if clean(r[11]).startswith("http") else clean(r[10]),
                           "phone": clean(r[9]) if nan_ok(clean(r[9])) else clean(r[8])}
            order.append(key)
        groups[key]["sites"].append({"lat": lat, "lng": lng, "name_zh": clean(r[4]), "name_en": clean(r[2])})
    out = []
    for key in order:
        g = groups[key]
        pts = g["sites"]
        lat = sum(p["lat"] for p in pts) / len(pts)
        lng = sum(p["lng"] for p in pts) / len(pts)
        dzh, _ = district_of(lat, lng, districts)
        x = [["場地", f"{len(pts)} 個燒烤場地"]]
        out.append({
            "id": None, "cat": "bbq",
            "n": g["zh"], "ne": g["en"],
            "p": g["p"] if g["p"] not in ("N/A",) else "", "pe": g["pe"] if g["pe"] not in ("N/A",) else "",
            "lat": round(lat, 6), "lng": round(lng, 6),
            "d": dzh,
            "a": "",
            "x": x,
            "ph": g["phone"] if nan_ok(g["phone"]) else "",
            "w": g["w"] if g["w"].startswith("http") else "",
            "grp": "afcd",
            "sites": [{"lat": round(p["lat"], 6), "lng": round(p["lng"], 6), "zh": p["name_zh"]} for p in pts],
        })
    return out


def load_bbq_lcsd(districts):
    j = json.load(open(os.path.join(RAW, "lcsd_bbqs.json"), encoding="utf-8-sig"))
    out = []
    for r in j:
        lat = dms(r.get("Latitude"))
        lng = dms(r.get("Longitude"))
        if lat is None or lng is None or not (22.0 <= lat <= 22.7):
            print("  skip lcsd bbq (bad latlng):", r.get("Name_en"), r.get("Longitude"), r.get("Latitude"))
            continue
        dzh, _ = district_of(lat, lng, districts)
        x = []
        if clean(r.get("Facilities_b5")):
            x.append(["設施", clean(r.get("Facilities_b5"))])
        if clean(r.get("Ancillary_facilities_cn")):
            x.append(["輔助設施", clean(r.get("Ancillary_facilities_cn"))])
        if clean(r.get("Opening_hours_cn")):
            x.append(["開放時間", clean(r.get("Opening_hours_cn"))])
        if clean(r.get("Remarks_cn")):
            x.append(["備註", clean(r.get("Remarks_cn"))])
        out.append({
            "id": None, "cat": "bbq",
            "n": clean(r.get("Name_cn")) or clean(r.get("Name_en")), "ne": clean(r.get("Name_en")),
            "p": "", "pe": "",
            "lat": round(lat, 6), "lng": round(lng, 6),
            "d": dzh or clean(r.get("District_cn")),
            "a": clean(r.get("Address_cn")),
            "x": x,
            "ph": clean(r.get("Phone")),
            "w": "",
            "grp": "lcsd",
        })
    return out


def load_beaches(districts):
    j = json.load(open(os.path.join(RAW, "lcsd_beaches.json"), encoding="utf-8-sig"))
    out = []
    for f in j["features"]:
        pr = f["properties"]
        g = f["geometry"]
        if g["type"] == "Point":
            lng, lat = g["coordinates"][0], g["coordinates"][1]
        else:
            # fallback: LATITUDE/LONGITUDE properties
            lat, lng = num(pr.get("LATITUDE")), num(pr.get("LONGITUDE"))
        if lat is None or lng is None:
            continue
        ll = fix_latlng(lat, lng)
        if not ll:
            print("  skip beach (bad latlng):", pr.get("NAME_TC"))
            continue
        lat, lng = ll
        dzh, _ = district_of(lat, lng, districts)
        out.append({
            "id": None, "cat": "beach",
            "n": clean(pr.get("NAME_TC")), "ne": clean(pr.get("NAME_EN")),
            "p": "", "pe": "",
            "lat": round(lat, 6), "lng": round(lng, 6),
            "d": dzh,
            "a": clean(pr.get("ADDRESS_TC")),
            "x": [],
            "ph": "", "w": "",
            "grp": "lcsd",
        })
    return out


def load_fishing(districts):
    j = json.load(open(os.path.join(RAW, "overpass_fishing_parking.json"), encoding="utf-8"))
    out = []
    for e in j["elements"]:
        t = e.get("tags", {})
        if t.get("leisure") != "fishing":
            continue
        if t.get("access") in ("private", "no"):
            continue
        c = e.get("center") or {"lat": e.get("lat"), "lon": e.get("lon")}
        lat, lng = c.get("lat"), c.get("lon")
        if lat is None or lng is None:
            continue
        name = t.get("name:zh") or t.get("name") or t.get("name:en") or "未命名釣點"
        ne = t.get("name:en") or t.get("name") or ""
        if any(s["n"] == name and hav(s["lat"], s["lng"], lat, lng) < 250 for s in out):
            continue
        dzh, _ = district_of(lat, lng, districts)
        x = []
        if t.get("access"):
            x.append(["使用限制", t["access"]])
        if t.get("fee"):
            x.append(["收費", t["fee"]])
        x.append(["資料", "OpenStreetMap 使用者標記，非官方名單"])
        out.append({
            "id": None, "cat": "fishing",
            "n": name, "ne": ne,
            "p": "", "pe": "",
            "lat": round(lat, 6), "lng": round(lng, 6),
            "d": dzh,
            "a": "",
            "x": x,
            "ph": "", "w": "",
            "grp": "osm",
        })
    return out


# ---------- parking & facilities ----------
def load_parking():
    j = json.load(open(os.path.join(RAW, "overpass_fishing_parking.json"), encoding="utf-8"))
    osm = []
    for e in j["elements"]:
        t = e.get("tags", {})
        if t.get("amenity") != "parking":
            continue
        if t.get("access") in ("private", "no") or t.get("parking") in ("private", "staff", "residents"):
            continue
        c = e.get("center") or {"lat": e.get("lat"), "lon": e.get("lon")}
        lat, lng = c.get("lat"), c.get("lon")
        if lat is None or lng is None:
            continue
        name = t.get("name:zh") or t.get("name") or ""
        cap = num(t.get("capacity"))
        osm.append({"lat": lat, "lng": lng, "name": name, "cap": cap, "fee": t.get("fee", ""), "src": "osm"})
    td_basic = json.load(open(os.path.join(RAW, "td_carpark_basic.json"), encoding="utf-8-sig"))["car_park"]
    td = []
    for cp in td_basic:
        lat, lng = num(cp.get("latitude")), num(cp.get("longitude"))
        if lat is None or lng is None:
            continue
        td.append({"id": cp.get("park_id"), "lat": lat, "lng": lng, "name": cp.get("name_tc") or cp.get("name_en") or "",
                   "name_en": cp.get("name_en") or "", "district": cp.get("district_tc") or "", "src": "td"})
    return osm, td


def load_facilities():
    toilets = []
    h, rows = read_csv("AFCD_Toilet.csv")
    for r in rows:
        if len(r) < 13:
            continue
        ll = fix_latlng(r[11], r[12])
        if ll:
            toilets.append({"lat": ll[0], "lng": ll[1], "name": clean(r[3])})
    shelters = []
    h, rows = read_csv("cp_shelter_tc.csv")
    for r in rows:
        if len(r) < 4:
            continue
        lat, lng = num(r[1]), num(r[2])
        if lat is not None and lng is not None:
            shelters.append({"lat": lat, "lng": lng})
    vc = []
    h, rows = read_csv("AFCD_Visitor_Centre_tc.csv")
    for r in rows:
        if len(r) < 6:
            continue
        ll = fix_latlng(r[4], r[5])
        if ll:
            vc.append({"lat": ll[0], "lng": ll[1], "name": clean(r[0]), "hours": clean(r[6]) + "-" + clean(r[7]),
                       "notes": clean(r[8])})
    return toilets, shelters, vc


def main():
    districts, _ = load_districts()
    print("districts loaded:", len(districts))

    spots = []
    spots += load_camps(districts)
    spots += load_bbq_afcd(districts)
    spots += load_bbq_lcsd(districts)
    spots += load_beaches(districts)
    spots += load_fishing(districts)
    print("raw spots:", len(spots))

    # 只保留喺 18 區界內嘅點（會剔走深圳境內嘅 OSM 標記）
    inside = []
    for s in spots:
        dzh, _ = district_of(s["lat"], s["lng"], districts)
        if not dzh:
            print(f"  skip outside HK districts: {s['cat']} {s['n']} ({s['lat']},{s['lng']})")
            continue
        s["d"] = dzh
        inside.append(s)
    spots = inside

    # sort within category for stable ids
    cat_order = {"camp": "camp", "bbq": "bbq", "fishing": "fish", "beach": "beach"}
    spots.sort(key=lambda s: (list(cat_order.values()).index(cat_order[s["cat"]]), s["n"]))
    counters = {}
    for s in spots:
        pfx = cat_order[s["cat"]]
        counters[pfx] = counters.get(pfx, 0) + 1
        s["id"] = f"{pfx}-{counters[pfx]:02d}"

    osm_parking, td_parking = load_parking()
    toilets, shelters, vc = load_facilities()
    print(f"parking: osm={len(osm_parking)} td={len(td_parking)}; toilets={len(toilets)} shelters={len(shelters)} vc={len(vc)}")

    for s in spots:
        lat, lng = s["lat"], s["lng"]
        # nearest public parking (OSM or TD)
        best = None
        for p in osm_parking:
            d = hav(lat, lng, p["lat"], p["lng"])
            if best is None or d < best["m"]:
                best = {"m": d, "n": p["name"], "s": "osm"}
        for p in td_parking:
            d = hav(lat, lng, p["lat"], p["lng"])
            if best is None or d < best["m"]:
                best = {"m": d, "n": p["name"], "s": "td"}
        if best:
            s["pk"] = {"m": int(round(best["m"])), "n": best["n"], "s": best["s"]}
        # nearest TD (live vacancy)
        best_td = None
        for p in td_parking:
            d = hav(lat, lng, p["lat"], p["lng"])
            if best_td is None or d < best_td["d"]:
                best_td = {"i": p["id"], "n": p["name"], "d": int(round(d))}
        if best_td and best_td["d"] <= 3000:
            s["td"] = best_td
        # facilities
        t = sum(1 for x in toilets if hav(lat, lng, x["lat"], x["lng"]) <= 400)
        sh = sum(1 for x in shelters if hav(lat, lng, x["lat"], x["lng"]) <= 300)
        s["f"] = {"t": t, "s": sh}
        s["vc"] = min((int(round(hav(lat, lng, x["lat"], x["lng"]))) for x in vc), default=None)

    # strip empty optional fields
    for s in spots:
        for k in ("ph", "w", "a", "vc", "td", "grp", "sites"):
            if s.get(k) in ("", None, [], {}):
                s.pop(k, None)

    counts = {}
    for s in spots:
        counts[s["cat"]] = counts.get(s["cat"], 0) + 1
    counts["total"] = len(spots)

    # basemap simplification
    basemap = simplify_basemap(0.00045)
    pts = 0
    for f in basemap["features"]:
        def cnt(geom):
            n = 0
            def walk(x):
                nonlocal n
                if isinstance(x, list) and x and isinstance(x[0], (int, float)):
                    n += 1
                elif isinstance(x, list):
                    for y in x:
                        walk(y)
            walk(geom["coordinates"])
            return n
        pts += cnt(f["geometry"])

    meta = {
        "name": "車遊香港",
        "builtAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "counts": counts,
        "nearestParkingNote": "最近停車場以 OSM amenity=parking（剔除 private/no）同運輸署實時車位停車場計算，距離為兩點直線距離，唔係實際行車或步行路線。",
        "dropped": [
            {"name": "銀鑛灣瀑布花園", "source": "康文署燒烤場", "reason": "來源座標 DMS 分/秒 >= 60（113-99-128 / 22-27-32），無法可靠定位，已剔除"},
            {"name": "渔乐园超市", "source": "OpenStreetMap 釣點", "reason": "座標喺香港 18 區界外（深圳境內），已剔除"},
        ],
        "notes": [
            "郊野公園設施（露營／燒烤／廁所／涼亭）以漁護署開放數據為準；燒烤場地按官方『燒烤地區』合併為一點，並保留場地數目。",
            "泳灘、康文署燒烤場以康文署開放數據為準。",
            "釣點來自 OpenStreetMap 使用者標記，唔係官方名單，數量少、可能過時。",
            "自駕可達性＝最近公眾停車場嘅直線距離（OSM + 運輸署），唔係實際路線；山地直線距離可能低估真實步行時間。",
            "資料只供參考，出發前請查漁護署／康文署最新公告同現場路牌。",
        ],
        "sources": [
            {"id": "afcd-campsite", "name": "漁護署 郊野公園露營地點", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-campsite", "licence": "data.gov.hk 開放數據條款"},
            {"id": "afcd-bbq", "name": "漁護署 郊野公園燒烤地點", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-bbq-site", "licence": "data.gov.hk 開放數據條款"},
            {"id": "lcsd-bbq", "name": "康文署 燒烤場", "url": "https://data.gov.hk/tc-data/dataset/hk-lcsd-facility-facility-bbqs", "licence": "data.gov.hk 開放數據條款"},
            {"id": "lcsd-beach", "name": "康文署 泳灘", "url": "https://data.gov.hk/tc-data/dataset/hk-lcsd-facility-facility-beaches", "licence": "data.gov.hk 開放數據條款"},
            {"id": "afcd-toilet", "name": "漁護署 郊野公園廁所", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-toilet", "licence": "data.gov.hk 開放數據條款"},
            {"id": "afcd-shelter", "name": "漁護署 郊野公園涼亭", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-shelter-country-park", "licence": "data.gov.hk 開放數據條款"},
            {"id": "td-carpark", "name": "運輸署 停車場空置車位", "url": "https://data.gov.hk/tc-data/dataset/hk-td-tis_5-real-time-parking-vacancy-data", "licence": "data.gov.hk 開放數據條款"},
            {"id": "osm", "name": "OpenStreetMap（© OpenStreetMap contributors）", "url": "https://www.openstreetmap.org/copyright", "licence": "ODbL 1.0"},
            {"id": "had-boundary", "name": "民政事務總署 區界", "url": "https://data.gov.hk/tc-data/dataset/hk-had-json1-hong-kong-administrative-boundaries", "licence": "data.gov.hk 開放數據條款"},
            {"id": "hko", "name": "香港天文台 開放數據 API", "url": "https://data.weather.gov.hk/weatherAPI/opendata/", "licence": "HKO 開放數據條款"},
        ],
    }

    for fn, obj in (("spots.json", spots), ("basemap.json", basemap), ("meta.json", meta)):
        p = os.path.join(OUT, fn)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        print(f"  wrote {fn}: {os.path.getsize(p):,} bytes")
    print("counts:", counts, "basemap points:", pts)


if __name__ == "__main__":
    main()
