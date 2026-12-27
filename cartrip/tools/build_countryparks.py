# -*- coding: utf-8 -*-
"""車遊香港 — 郊野公園資料 build（25 個郊野公園 + 22 個特別地區）。

跑法（要在 build_data.py / build_parking.py 之後跑；會更新 spots.json 同 meta.json）：
    C:\\Users\\Administrator\\.dsh\\tools\\playwright-venv\\Scripts\\python.exe tools\\build_countryparks.py

輸入（tools/_raw/）：
    afcd_the_facts_tc.html / afcd_the_facts_en.html  漁護署「郊野公園及特別地區概覽」官方列表（面積／劃定日期／連結）
    afcd_country_parks_points.geojson                漁護署 25 個郊野公園代表點（CSDI）
    overpass_countryparks_geom.json                  OSM 郊野公園／特別地區界線（25 + 10）
    AFCD_*.csv / afcd_*.csv                          漁護署設施開放數據（營地、燒烤場、廁所、涼亭、遊客中心、觀景台、加水站、晨運園地、茶水亭、樹木研習徑、越野單車徑、距離柱）
    afcd_attractions.geojson / afcd_hiking_trails.geojson / afcd_closed_*.geojson（CSDI）
    hksar_18_district_boundary.json（或 data/basemap.json）18 區界
    data/spots.json（去玩點；會寫入 cp/sa 欄位）

輸出：
    data/countryparks.json   25 個郊野公園 + 22 個特別地區（官方面積／日期／設施統計／OSM 界線／景點／行山徑／封閉提示／去玩點）
    data/meta.json           加 countryParks 段、來源、備註
    data/spots.json          加 cp/cpId（所屬郊野公園）或 sa/saId（所屬特別地區）
"""
import csv
import html as htmllib
import io
import json
import math
import os
import re
import sys
import urllib.parse
from datetime import datetime, timezone, timedelta

from pyproj import Geod

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
RAW = os.path.join(HERE, "_raw")
DATA = os.path.join(ROOT, "data")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = "https://www.afcd.gov.hk/tc_chi/country/cou_lea/the_facts.html"
DISTRICT_ZH = ["中西區", "灣仔區", "東區", "南區", "油尖旺區", "深水埗區", "九龍城區", "黃大仙區", "觀塘區",
               "荃灣區", "屯門區", "元朗區", "北區", "大埔區", "沙田區", "西貢區", "離島區", "葵青區"]
GEOD = Geod(ellps="WGS84")
SIMPLIFY_TOL = 0.0003  # ~33 米（同 18 區界 basemap 的 0.00045 相近但精細少少）
TRAIL_SIMPLIFY_TOL = 0.0002  # ~22 米（行山徑線條；168 條 paths 輸出約 400KB 內）
TZ = timezone(timedelta(hours=8))


# ---------------- file helpers ----------------
def read_text(fn):
    b = open(os.path.join(RAW, fn), "rb").read()
    for enc in ("utf-8-sig", "utf-8", "big5hkscs", "cp950"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    raise RuntimeError("cannot decode " + fn)


def csv_table(fn, header_key):
    rows = list(csv.reader(io.StringIO(read_text(fn))))
    hi = None
    for i, r in enumerate(rows[:8]):
        if any(c.strip() == header_key for c in r):
            hi = i
            break
    if hi is None:
        raise RuntimeError(f"header with {header_key!r} not found in {fn}")
    hdr = [c.strip() for c in rows[hi]]
    data = []
    for r in rows[hi + 1:]:
        if not any(c.strip() for c in r):
            continue
        if len(r) < len(hdr):
            r = r + [""] * (len(hdr) - len(r))
        data.append(r)
    return hdr, data


def parse_area(s):
    v = float(str(s).replace(" ", "").replace(",", ""))
    return int(v) if abs(v - round(v)) < 1e-9 else v


def parse_date(s):
    s = str(s).strip()
    rev = ("修訂" in s) or ("revised" in s.lower()) or ("修訂" in s)
    m = re.search(r"\d{2}\.\d{2}\.\d{4}", s)
    d = m.group(0) if m else s
    fixed = None
    if d.endswith(".0980"):
        fixed = d
        d = d[:-4] + "1980"
    return d, rev, fixed


def rows_of_html(fn):
    t = read_text(fn)
    out = []
    for m in re.finditer(r"<tr[^>]*>(.*?)</tr>", t, re.S):
        cells = []
        for c in re.finditer(r"<t[dh][^>]*>(.*?)</t[dh]>", m.group(1), re.S):
            txt = re.sub(r"<[^>]+>", "", c.group(1))
            txt = htmllib.unescape(txt)
            txt = re.sub(r"\s+", " ", txt).strip()
            href = re.search(r'href="([^"]+)"', c.group(1))
            cells.append((txt, href.group(1) if href else None))
        if cells:
            out.append(cells)
    return out


def parse_facts(fn):
    rows = rows_of_html(fn)
    parks, specials, totals = [], [], []
    i, n = 0, len(rows)
    while i < n:
        r = rows[i]
        first = r[0][0]
        if len(r) == 3 and first in ("郊 野 公 園", "Country Park"):
            i += 1
            while i < n:
                rr = rows[i]
                cells = [c[0] for c in rr]
                if any(x.replace(" ", "") in ("合計", "Total") for x in cells):
                    totals.append(cells)
                    break
                if len(rr) == 3 and cells[0]:
                    parks.append({"name": cells[0], "date": cells[1], "area": cells[2], "href": rr[0][1]})
                i += 1
        elif len(r) == 3 and first in ("特 別 地 區", "Special Area"):
            i += 1
            where = None
            while i < n:
                rr = rows[i]
                cells = [c[0] for c in rr]
                t = cells[0] if cells else ""
                if len(rr) == 1:
                    ts = t.replace(" ", "")
                    if ("範圍內" in ts) or ("Within Country Park" in t):
                        where = "in"
                    elif ("範圍外" in ts) or ("Outside Country Park" in t):
                        where = "out"
                    i += 1
                    continue
                if len(rr) == 3:
                    if any(x.replace(" ", "") in ("合計", "Total") for x in cells):
                        totals.append(cells)
                        i += 1
                        if where == "out":
                            break
                        continue
                    if cells[0]:
                        specials.append({"where": where, "name": cells[0], "date": cells[1], "area": cells[2], "href": rr[0][1]})
                i += 1
        i += 1
    return parks, specials, totals


# ---------------- name matching ----------------
def squash(s):
    return re.sub(r"\s+", "", s or "")


def norm_text(s):
    s = (s or "").lower().replace("（", "(").replace("）", ")").replace("部份", "部分")
    return squash(s)


def station_key(name):
    """統一名稱：去「郊野公園／特別地區」後綴、ext. / 擴建部分、括號、空格。"""
    n = (name or "").lower()
    n = n.replace("（", "(").replace("）", ")").replace("部份", "部分")
    n = squash(n).replace(".", "")
    n = n.replace("warer", "water")
    n = n.replace("郊野公園", "").replace("countrypark", "")
    n = n.replace("特別地區", "").replace("specialarea", "")
    n = n.replace("自然護理區", "").replace("naturereserve", "")
    n = n.replace("擴建部分", "ext").replace("extension", "ext").replace("(ext)", "ext")
    n = re.sub(r"[()\-\s/_]", "", n)
    return n


def label_kind(label):
    s = (label or "").lower()
    if ("特別地區" in (label or "")) or ("自然護理區" in (label or "")) or ("special area" in s) or ("nature reserve" in s):
        return "special"
    return "park"


def park_pair_key(name):
    n = norm_text(name)
    ext = ("擴建部分" in n) or ("extension" in n)
    n = n.replace("郊野公園", "").replace("countrypark", "").replace("擴建部分", "").replace("extension", "")
    n = re.sub(r"[()\s.]", "", n)
    return (n, ext)


# ---------------- geometry helpers ----------------
def point_in_ring(pt, ring):
    x, y = pt
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def ring_bbox(ring):
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return (min(xs), min(ys), max(xs), max(ys))


def parts_bbox(parts):
    bbs = [p["bbox"] for p in parts]
    return (min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs))


def in_parts(x, y, parts, bbox):
    if x < bbox[0] or x > bbox[2] or y < bbox[1] or y > bbox[3]:
        return False
    for p in parts:
        b = p["bbox"]
        if x < b[0] or x > b[2] or y < b[1] or y > b[3]:
            continue
        if point_in_ring((x, y), p["outer"]):
            if not any(point_in_ring((x, y), h) for h in p["inner"]):
                return True
    return False


def make_parts(parts):
    out = []
    for p in parts:
        out.append({"outer": p["outer"], "inner": p["inner"], "bbox": ring_bbox(p["outer"])})
    return out


def assemble_rings(ways):
    pool = []
    for w in ways:
        pts = [(round(q[0], 7), round(q[1], 7)) for q in w if len(q) >= 2]
        if len(pts) >= 2:
            pool.append(pts)
    used = [False] * len(pool)
    rings = []
    for i in range(len(pool)):
        if used[i]:
            continue
        used[i] = True
        ring = pool[i][:]
        guard = 0
        while ring[0] != ring[-1] and len(ring) >= 2 and guard < 20000:
            guard += 1
            end = ring[-1]
            hit = None
            for j, w in enumerate(pool):
                if used[j]:
                    continue
                if w[0] == end:
                    hit = (j, w)
                    break
                if w[-1] == end:
                    hit = (j, list(reversed(w)))
                    break
            if hit is None:
                break
            used[hit[0]] = True
            ring.extend(hit[1][1:])
        if len(ring) >= 3:
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            rings.append(ring)
    return rings


def relation_parts(rel):
    outers, inners = [], []
    for m in rel.get("members", []):
        if m.get("type") != "way":
            continue
        geom = m.get("geometry") or []
        pts = [(q["lon"], q["lat"]) for q in geom]
        if "geometry" not in m or len(pts) < 2:
            continue
        (inners if m.get("role") == "inner" else outers).append(pts)
    outer_rings = assemble_rings(outers)
    inner_rings = assemble_rings(inners)
    parts = [{"outer": r, "inner": []} for r in outer_rings]
    orphan = 0
    for r in inner_rings:
        pt = r[0]
        placed = False
        for p in parts:
            if point_in_ring(pt, p["outer"]):
                p["inner"].append(r)
                placed = True
                break
        if not placed:
            orphan += 1
    return parts, orphan


def dp_simplify(pts, tol):
    if len(pts) <= 2:
        return pts[:]

    def perp(p, a, b):
        ax, ay = a
        bx, by = b
        px, py = p
        dx, dy = bx - ax, by - ay
        if dx == 0 and dy == 0:
            return math.hypot(px - ax, py - ay)
        t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        return math.hypot(px - (ax + t * dx), py - (ay + t * dy))

    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        md, mi = 0.0, -1
        for i in range(a + 1, b):
            d = perp(pts[i], pts[a], pts[b])
            if d > md:
                md, mi = d, i
        if md > tol and mi > 0:
            keep[mi] = True
            stack.append((a, mi))
            stack.append((mi, b))
    return [pts[i] for i in range(len(pts)) if keep[i]]


def simplify_ring(ring, tol):
    pts = ring[:-1] if ring[0] == ring[-1] else ring[:]
    out = dp_simplify(pts, tol) if len(pts) >= 4 else pts
    if len(out) < 4:
        out = pts
    out = [[round(p[0], 5), round(p[1], 5)] for p in out]
    out.append(out[0][:])
    return out


def ring_area_ha(ring):
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    area, _ = GEOD.polygon_area_perimeter(lons, lats)
    return abs(area) / 10000.0


def parts_area_ha(parts):
    total = 0.0
    for p in parts:
        total += ring_area_ha(p["outer"])
        for h in p["inner"]:
            total -= ring_area_ha(h)
    return total


def geom_bbox(geom):
    xs, ys = [], []
    for poly in geom["coordinates"]:
        for ring in poly:
            for q in ring:
                xs.append(q[0])
                ys.append(q[1])
    return [min(ys), min(xs), max(ys), max(xs)]


def geom_area_centroid(parts):
    """最大 outer ring 的面積加權中心 → 用嚟查 18 區。"""
    best, best_mag = None, 0.0
    for p in parts:
        ring = p["outer"]
        a = cx = cy = 0.0
        for i in range(len(ring) - 1):
            x0, y0 = ring[i]
            x1, y1 = ring[i + 1]
            cr = x0 * y1 - x1 * y0
            a += cr
            cx += (x0 + x1) * cr
            cy += (y0 + y1) * cr
        a *= 0.5
        if abs(a) > best_mag:
            best_mag = abs(a)
            best = (cx / (6 * a), cy / (6 * a)) if a != 0 else ring[0]
    return best


def load_basemap_districts():
    bm = json.load(open(os.path.join(DATA, "basemap.json"), encoding="utf-8"))
    out = []
    for f in bm["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = []
        for poly in polys:
            for ring in poly:
                rings.append([(q[0], q[1]) for q in ring])
        out.append((f["properties"]["zh"], rings))
    return out


def district_of(x, y, districts):
    for name, rings in districts:
        inside = False
        for ring in rings:
            if point_in_ring((x, y), ring):
                inside = not inside
        if inside:
            return name
    return None


# ---------------- main ----------------
def main():
    built_at = datetime.now(TZ).isoformat(timespec="seconds")
    tc_parks, tc_specials, tc_totals = parse_facts("afcd_the_facts_tc.html")
    en_parks, en_specials, en_totals = parse_facts("afcd_the_facts_en.html")
    print("AFCD table rows:", len(tc_parks), len(tc_specials), "| EN:", len(en_parks), len(en_specials))
    assert len(tc_parks) == len(en_parks) == 25, (len(tc_parks), len(en_parks))
    assert len(tc_specials) == len(en_specials) == 22, (len(tc_specials), len(en_specials))

    csdi_pts = json.load(open(os.path.join(RAW, "afcd_country_parks_points.geojson"), encoding="utf-8"))["features"]
    assert len(csdi_pts) == 25
    csdi_by_key = {}
    for f in csdi_pts:
        p = f["properties"]
        csdi_by_key[park_pair_key(p["NAME_TC"])] = (p, f["geometry"]["coordinates"])

    corrections = []
    items = []
    park_by_csdi = {}
    for i, row in enumerate(tc_parks):
        key = park_pair_key(row["name"])
        if key not in csdi_by_key:
            raise RuntimeError(f"cannot map park row {row['name']} ({key})")
        prop, coords = csdi_by_key[key]
        date, rev, fixed = parse_date(row["date"])
        if fixed:
            corrections.append(f"郊野公園「{prop['NAME_TC']}」劃定日期官方表記 {fixed}，本 App 當 {date}（明顯手誤）")
        it = {
            "id": "cp-%02d" % prop["OBJECTID"],
            "k": "park",
            "n": prop["NAME_TC"],
            "ne": prop["NAME_EN"],
            "area": parse_area(row["area"]),
            "date": date,
            "la": round(coords[1], 6),
            "ln": round(coords[0], 6),
            "web": urllib.parse.urljoin(BASE_URL, row["href"]) if row["href"] else None,
        }
        if rev:
            it["rev"] = True
        items.append(it)
        park_by_csdi[prop["OBJECTID"]] = it

    for i, row in enumerate(tc_specials):
        en = en_specials[i]
        date, rev, fixed = parse_date(row["date"])
        if fixed:
            corrections.append(f"特別地區「{row['name']}」劃定日期官方表記 {fixed}，本 App 當 {date}（明顯手誤）")
        it = {
            "id": "sa-%02d" % (i + 1),
            "k": "special",
            "n": squash(row["name"]),
            "ne": en["name"],
            "area": parse_area(row["area"]),
            "date": date,
            "where": row["where"],
            "web": urllib.parse.urljoin(BASE_URL, row["href"]) if row["href"] else None,
            "la": None, "ln": None,
        }
        if rev:
            it["rev"] = True
        items.append(it)

    # official totals validation
    parks_ha = sum(x["area"] for x in items if x["k"] == "park")
    in_ha = sum(x["area"] for x in items if x["k"] == "special" and x["where"] == "in")
    out_ha = sum(x["area"] for x in items if x["k"] == "special" and x["where"] == "out")
    assert round(parks_ha, 6) == 43997, parks_ha
    assert round(in_ha, 6) == 1152, in_ha
    assert round(out_ha) == 845, out_ha  # 官方合計行寫 845，逐項加起係 844.66
    print("official areas: parks=%s in=%s out=%s total=%s (official 44842)" % (parks_ha, in_ha, out_ha, parks_ha + out_ha))

    lookup = {}
    for it in items:
        for nm in (it["n"], it["ne"]):
            k = (it["k"], station_key(nm))
            if k in lookup and lookup[k] != it["id"]:
                raise RuntimeError(f"label key collision {k}: {lookup[k]} vs {it['id']}")
            lookup[k] = it["id"]

    # 少數官方 CSV 用設施／地點名而唔係公園名；人工對照（有官方位置佐證）
    LABEL_ALIAS = {
        "獅子會自然教育中心": ("special", "蕉坑"),      # 位於蕉坑特別地區（封閉設施 2 項）
        "荃錦營地": ("park", "大帽山郊野公園"),          # 大帽山郊野公園荃錦營地
    }
    STAMP_ALIAS = {
        "東龍洲特別地區": ("special", "東龍洲炮台"),    # 去玩印章名 → 官方特別地區名
    }

    def resolve_label(label):
        s = (label or "").strip()
        if not s or s.upper() in ("N/A", "N.A.") or "不適用" in s or "不适用" in s:
            return None
        if s in LABEL_ALIAS:
            kind, nm = LABEL_ALIAS[s]
            return lookup.get((kind, station_key(nm)))
        return lookup.get((label_kind(s), station_key(s)))

    unmatched = {}

    def note_unmatched(label, ds):
        s = (label or "").strip()
        if not s or s.upper() in ("N/A", "N.A.") or "不適用" in s or "不适用" in s:
            return
        unmatched.setdefault(s, set()).add(ds)

    # --- districts ---
    districts = load_basemap_districts()
    for it in items:
        if it["k"] == "park" and it["la"] is not None:
            it["d"] = district_of(it["ln"], it["la"], districts)

    # --- OSM boundaries ---
    osm = json.load(open(os.path.join(RAW, "overpass_countryparks_geom.json"), encoding="utf-8"))["elements"]
    osm_rels = [e for e in osm if e.get("type") == "relation"]
    used_osm = set()
    osm_info = {}

    # 先配對郊野公園：OSM 名稱同時包含「擴建」同「主名稱」時，用最長（最具體）嘅官方名勝出
    park_rel = {}
    for e in osm_rels:
        tags = e.get("tags", {})
        nm = norm_text(tags.get("name") or tags.get("name:en") or "")
        cands = [it for it in items if it["k"] == "park" and nm.startswith(norm_text(it["n"]))]
        if not cands:
            continue
        best = max(cands, key=lambda it: len(norm_text(it["n"])))
        if best["id"] in park_rel:
            raise RuntimeError("OSM relation matched twice for " + best["n"])
        park_rel[best["id"]] = e

    for it in items:
        rel = None
        if it["k"] == "park":
            rel = park_rel.get(it["id"])
        else:
            target_norm = norm_text(it["n"])
            # 特別地區：先睇未配對嘅 relation，取最長符合嘅官方名
            cand_rels = []
            for e in osm_rels:
                if e["id"] in used_osm or any(e["id"] == r["id"] for r in park_rel.values()):
                    continue
                tags = e.get("tags", {})
                nm = norm_text(tags.get("name") or tags.get("name:en") or "")
                if nm.startswith(target_norm):
                    cand_rels.append(e)
            if cand_rels:
                rel = cand_rels[0]
        if not rel:
            continue
        raw_parts, orphan = relation_parts(rel)
        if not raw_parts:
            continue
        used_osm.add(rel["id"])
        raw_simple = make_parts(raw_parts)
        bbox = parts_bbox(raw_simple)
        it["osm"] = rel["id"]
        it["b"] = [round(bbox[1], 5), round(bbox[0], 5), round(bbox[3], 5), round(bbox[2], 5)]
        geom_coords = []
        for p in raw_parts:
            poly = [simplify_ring(p["outer"], SIMPLIFY_TOL)]
            for h in p["inner"]:
                poly.append(simplify_ring(h, SIMPLIFY_TOL))
            geom_coords.append(poly)
        it["geom"] = {"type": "MultiPolygon", "coordinates": geom_coords}
        it["_parts"] = raw_simple
        it["_bbox"] = parts_bbox(raw_simple)
        if orphan:
            osm_info.setdefault("orphanInnerRings", 0)
            osm_info["orphanInnerRings"] += orphan
        it["_osmHa"] = parts_area_ha(raw_parts)
        if it["k"] == "special" and it["la"] is None:
            c = geom_area_centroid(raw_parts)
            if c:
                it["la"] = round(c[1], 6)
                it["ln"] = round(c[0], 6)
                it["d"] = district_of(c[0], c[1], districts)

    parks_osm = sum(1 for x in items if x["k"] == "park" and x.get("geom"))
    specials_osm = sum(1 for x in items if x["k"] == "special" and x.get("geom"))
    print("OSM matched: parks=%d/25 specials=%d/22 | unused relations=%d" % (parks_osm, specials_osm, len([e for e in osm if e.get("type") == "relation" and e["id"] not in used_osm])))
    assert parks_osm == 25, "not all country parks matched to OSM"

    park_items = [x for x in items if x["k"] == "park"]
    special_items = [x for x in items if x["k"] == "special"]

    def locate(x, y):
        for it in park_items:
            if it.get("_parts") and in_parts(x, y, it["_parts"], it["_bbox"]):
                return it
        for it in special_items:
            if it.get("_parts") and in_parts(x, y, it["_parts"], it["_bbox"]):
                return it
        return None

    # --- stats containers ---
    FIELDS = ["camp", "bbq", "toilet", "shelter", "vc", "view", "water", "mw", "kiosk", "tree", "post", "bike", "trail", "attr"]
    f = {}
    for it in items:
        it["f"] = {k: 0 for k in FIELDS}
        it.setdefault("bikes", [])
        f[it["id"]] = it["f"]
    bbq_areas = {}
    for it in items:
        bbq_areas[it["id"]] = set()
    raw_totals = {}

    def rows_count(fn, key, field, label_col=None):
        hdr, data = csv_table(fn, key)
        col = hdr.index(label_col or key)
        n = 0
        for r in data:
            lab = r[col] if col < len(r) else ""
            idx = resolve_label(lab)
            if idx:
                f[idx][field] += 1
                n += 1
            else:
                note_unmatched(lab, fn)
        raw_totals[fn] = len(data)
        print("  %-34s rows=%4d counted=%4d" % (fn, len(data), n))

    rows_count("AFCD_Campsite.csv", "Country Park", "camp")
    # BBQ: distinct 燒烤地區 per park (155 sites → 49 areas)
    hdr, data = csv_table("AFCD_Barbecue_Site.csv", "Country Park")
    pcol = hdr.index("Country Park")
    acol = hdr.index("燒烤地區") if "燒烤地區" in hdr else None
    for r in data:
        idx = resolve_label(r[pcol])
        if not idx:
            note_unmatched(r[pcol], "AFCD_Barbecue_Site.csv")
            continue
        bbq_areas[idx].add((r[acol] if acol is not None and acol < len(r) else "") or r[hdr.index("Chi. Name")])
    for it in items:
        it["f"]["bbq"] = len(bbq_areas[it["id"]])
    raw_totals["AFCD_Barbecue_Site.csv"] = len(data)
    raw_totals["AFCD_Barbecue_Site.csv#areas"] = len({a for s in bbq_areas.values() for a in s})
    print("  %-34s rows=%4d areas=%4d" % ("AFCD_Barbecue_Site.csv", len(data), raw_totals["AFCD_Barbecue_Site.csv#areas"]))
    rows_count("AFCD_Toilet.csv", "Country Park/Special Area", "toilet")
    rows_count("cp_shelter_tc.csv", "郊野公園/特別地區", "shelter")
    rows_count("AFCD_Visitor_Centre_tc.csv", "郊野公園/特別地區", "vc")
    rows_count("afcd_viewing_points_tc.csv", "郊野公園/特別地區", "view")
    rows_count("afcd_refreshment_kiosk_tc.csv", "郊野公園/特別地區", "kiosk")
    rows_count("afcd_morning_walker_garden.csv", "郊野公園", "mw")
    rows_count("afcd_water_dispenser_tc.csv", "建築物/設施地址 - 街道", "water")

    # 越野單車徑：count rows + keep names
    hdr, data = csv_table("afcd_mountain_bike_trail_tc.csv", "郊野公園/特別地區")
    pcol = hdr.index("郊野公園/特別地區")
    ncol = hdr.index("中文名")
    n_bike = 0
    for r in data:
        idx = resolve_label(r[pcol])
        if not idx:
            note_unmatched(r[pcol], "afcd_mountain_bike_trail_tc.csv")
            continue
        it = next(x for x in items if x["id"] == idx)
        it["f"]["bike"] += 1
        it["bikes"].append(r[ncol].strip())
        n_bike += 1
    raw_totals["afcd_mountain_bike_trail_tc.csv"] = len(data)
    print("  %-34s rows=%4d counted=%4d" % ("afcd_mountain_bike_trail_tc.csv", len(data), n_bike))

    # 樹木研習徑解說牌（PIP）
    hdr, data = csv_table("afcd_tree_walks_tc.csv", "樹木研習徑")
    latc, lonc = hdr.index("緯度小數度 (N)"), hdr.index("經度小數度 (E)")
    tree_ok = tree_skipped = 0
    for r in data:
        try:
            y, x = float(r[latc]), float(r[lonc])
        except Exception:
            tree_skipped += 1
            continue
        it = locate(x, y)
        if it:
            it["f"]["tree"] += 1
            tree_ok += 1
        else:
            tree_skipped += 1
    raw_totals["afcd_tree_walks_tc.csv"] = len(data)
    print("  %-34s rows=%4d in-park=%4d skipped=%4d" % ("afcd_tree_walks_tc.csv", len(data), tree_ok, tree_skipped))

    # 距離柱（PIP）
    hdr, data = csv_table("AFCD_Distance_Post.csv", "路徑名稱")
    latc = hdr.index("Latitude Decimal Degree(DD.DDD)")
    lonc = hdr.index("Longitude Decimal Degree(DD.DDD)")
    post_ok = post_skip = 0
    for r in data:
        try:
            y, x = float(r[latc]), float(r[lonc])
        except Exception:
            post_skip += 1
            continue
        it = locate(x, y)
        if it:
            it["f"]["post"] += 1
            post_ok += 1
        else:
            post_skip += 1
    raw_totals["AFCD_Distance_Post.csv"] = len(data)
    print("  %-34s rows=%4d in-park=%4d skipped=%4d" % ("AFCD_Distance_Post.csv", len(data), post_ok, post_skip))

    # 景點（PIP）
    attrs = json.load(open(os.path.join(RAW, "afcd_attractions.geojson"), encoding="utf-8"))["features"]
    attr_ok = attr_skip = 0
    for feat in attrs:
        x, y = feat["geometry"]["coordinates"][:2]
        it = locate(x, y)
        if not it:
            attr_skip += 1
            continue
        p = feat["properties"]
        it.setdefault("attrs", []).append([p.get("NAME_TC") or "", p.get("LOCATION_TC") or "", p.get("WEBSITE") or ""])
        it["f"]["attr"] += 1
        attr_ok += 1
    raw_totals["afcd_attractions.geojson"] = len(attrs)
    print("  %-34s rows=%4d in-park=%4d skipped=%4d" % ("afcd_attractions.geojson", len(attrs), attr_ok, attr_skip))

    # 行山徑（用取樣點 PIP；長途遠足徑分段）；同時建立獨立 trails.json 用嘅完整清單（包括樹木研習徑）
    trails = json.load(open(os.path.join(RAW, "afcd_hiking_trails.geojson"), encoding="utf-8"))["features"]
    trail_assigned = 0
    trail_items = []
    for feat in trails:
        p = feat["properties"]
        ttype = p.get("TYPE_TC") or ""
        geom = feat.get("geometry") or {}
        gtype = geom.get("type") or ""
        gcoords = geom.get("coordinates") or []
        if gtype == "MultiLineString":
            raw_parts = gcoords
            flat = [c for seg in gcoords for c in seg]
        else:
            raw_parts = [gcoords]
            flat = gcoords
        flat = [c for c in flat if isinstance(c, (list, tuple)) and len(c) >= 2]
        if not flat:
            continue
        step = max(1, len(flat) // 160)
        samples = flat[::step]
        hits = {}
        for x, y in samples:
            for it in park_items:
                if it.get("_parts") and in_parts(x, y, it["_parts"], it["_bbox"]):
                    hits[it["id"]] = hits.get(it["id"], 0) + 1
                    break
        park_ids = []
        for it in park_items:
            h = hits.get(it["id"], 0)
            if h < 2 or h < 0.12 * len(samples):
                continue
            park_ids.append(it["id"])
            if ttype == "樹木研習徑":
                continue
            sec = str(p.get("SECTION_NO") or "0")
            km = round(float(p.get("MEASURE_LEN") or p.get("Shape_Length") or 0) / 1000.0, 1)
            it.setdefault("_trail_rows", []).append({
                "n": p.get("TRAIL_NAME_TC") or "", "t": ttype, "d": p.get("DIFFICULTY_TC") or "",
                "km": km, "sec": "" if sec == "0" else sec,
            })
        if park_ids and ttype != "樹木研習徑":
            trail_assigned += 1
        # 完整路線記錄（地圖用；簡化幾何）
        sections = []
        for seg in raw_parts:
            pts = [c for c in (seg or []) if isinstance(c, (list, tuple)) and len(c) >= 2]
            if len(pts) < 2:
                continue
            simp = dp_simplify(pts, TRAIL_SIMPLIFY_TOL) if len(pts) > 2 else pts
            if len(simp) < 2:
                simp = pts
            sections.append([[round(float(x), 5), round(float(y), 5)] for x, y in simp])
        if not sections:
            continue
        allpts = [pt for seg in sections for pt in seg]
        lats = [pt[1] for pt in allpts]
        lngs = [pt[0] for pt in allpts]
        start = sections[0][0]
        sec = str(p.get("SECTION_NO") or "0")
        if sec == "0":
            sec = ""
        web = (p.get("WEBSITE") or "").strip()
        if "/trail/info/id/" not in web or web.rstrip("/").endswith("/id"):
            web = "https://www.hiking.gov.hk/trail"
        trail_items.append({
            "id": "tr-%03d" % int(p.get("OBJECTID") or (len(trail_items) + 1)),
            "n": p.get("TRAIL_NAME_TC") or "", "ne": p.get("TRAIL_NAME_EN") or "",
            "sec": sec, "type": ttype, "diff": p.get("DIFFICULTY_TC") or "",
            "km": round(float(p.get("MEASURE_LEN") or p.get("Shape_Length") or 0) / 1000.0, 1),
            "st": p.get("STARTpt_TC") or "", "fin": p.get("FINISHpt_TC") or "",
            "region": p.get("REGION_TC") or "",
            "la": round(float(start[1]), 6), "ln": round(float(start[0]), 6),
            "b": [round(min(lats), 6), round(min(lngs), 6), round(max(lats), 6), round(max(lngs), 6)],
            "parks": [[it["id"], it["n"]] for it in park_items if it["id"] in park_ids],
            "web": web, "tel": p.get("TEL") or "", "g": sections,
        })
    for it in items:
        rows = it.pop("_trail_rows", [])
        if not rows:
            continue
        groups = {}
        for r in rows:
            g = groups.setdefault((r["n"], r["t"]), {"km": 0.0, "sec": [], "diff": []})
            g["km"] += r["km"]
            if r["sec"]:
                g["sec"].append(r["sec"])
            if r["d"] and r["d"] not in g["diff"]:
                g["diff"].append(r["d"])
        out = []
        for (n, t), g in groups.items():
            secs = []
            for s in g["sec"]:
                if s not in secs:
                    secs.append(s)
            secs.sort(key=lambda z: (len(z), z))
            out.append([n, t, "/".join(g["diff"]), round(g["km"], 1), ",".join(secs)])
        out.sort(key=lambda z: (-z[3], z[0]))
        it["trails"] = out[:16]
        it["trailTotal"] = len(out)
        it["f"]["trail"] = len(out)
    raw_totals["afcd_hiking_trails.geojson"] = len(trails)
    print("  %-34s rows=%4d assigned=%4d" % ("afcd_hiking_trails.geojson", len(trails), trail_assigned))

    # 封閉設施 / 封閉路段（CSDI 快照）
    def iso_date(s):
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", str(s or "").strip())
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else str(s or "")

    closed_f = json.load(open(os.path.join(RAW, "afcd_closed_facilities.geojson"), encoding="utf-8"))["features"]
    ncf = 0
    for feat in closed_f:
        p = feat["properties"]
        idx = resolve_label(p.get("LOCATION_TC"))
        if not idx:
            note_unmatched(p.get("LOCATION_TC"), "afcd_closed_facilities.geojson")
            continue
        it = next(x for x in items if x["id"] == idx)
        it.setdefault("closedF", []).append([p.get("FACILITY_TYPE_TC") or "設施", iso_date(p.get("EFFECTIVE_DATE")), p.get("STATUS_TC") or ""])
        ncf += 1
    closed_t = json.load(open(os.path.join(RAW, "afcd_closed_trails.geojson"), encoding="utf-8"))["features"]
    nct = 0
    for feat in closed_t:
        p = feat["properties"]
        idx = resolve_label(p.get("LOCATION_TC"))
        if not idx:
            note_unmatched(p.get("LOCATION_TC"), "afcd_closed_trails.geojson")
            continue
        it = next(x for x in items if x["id"] == idx)
        it.setdefault("closedT", []).append([p.get("TRAIL_NAME_TC") or "路段", iso_date(p.get("EFFECTIVE_DATE")), p.get("STATUS_TC") or ""])
        nct += 1
    print("closed facilities/trails:", ncf, nct)

    # 去玩點 → 所屬郊野公園／特別地區
    spots = json.load(open(os.path.join(DATA, "spots.json"), encoding="utf-8"))
    assign = {"park": 0, "special": 0, "none": 0}
    for s in spots:
        s.pop("cp", None)
        s.pop("cpId", None)
        s.pop("sa", None)
        s.pop("saId", None)
        it = locate(s["lng"], s["lat"])
        if not it and s.get("p") and (s["cat"] == "camp" or (s["cat"] == "bbq" and s.get("grp") == "afcd")):
            # 漁護署營地／燒烤場：OSM 界線有時唔包海岸／島嶼邊位，用官方「所屬郊野公園」印章名補返
            stamp = s["p"].strip()
            kind, nm = STAMP_ALIAS.get(stamp, (label_kind(stamp), stamp))
            idx = lookup.get((kind, station_key(nm)))
            if idx:
                it = next(x for x in items if x["id"] == idx)
        if not it:
            assign["none"] += 1
            continue
        if it["k"] == "park":
            s["cp"] = it["n"]
            s["cpId"] = it["id"]
            it.setdefault("spots", []).append(s["id"])
            assign["park"] += 1
        else:
            disp = it["n"] if (it["n"].endswith("特別地區") or it["n"].endswith("自然護理區")) else it["n"] + "特別地區"
            s["sa"] = disp
            s["saId"] = it["id"]
            it.setdefault("spots", []).append(s["id"])
            assign["special"] += 1
    print("spots assigned:", assign)

    # --- cleanup + write ---
    osm_ha_by_id = {it["id"]: it.get("_osmHa") for it in items if it.get("_osmHa") is not None}
    for it in items:
        for key in [k for k in it.keys() if k.startswith("_")]:
            it.pop(key, None)
        if not it.get("bikes"):
            it.pop("bikes", None)
        if not it.get("attrs"):
            it.pop("attrs", None)
        if not it.get("trails"):
            it.pop("trails", None)
        if "trailTotal" in it and not it.get("trails"):
            it.pop("trailTotal", None)
        if not it.get("spots"):
            it.pop("spots", None)

    # sort: parks in official table order, then specials inside → outside
    parks_sorted = [it for it in items if it["k"] == "park"]
    specials_sorted = [it for it in items if it["k"] == "special"]
    ordered = parks_sorted + specials_sorted

    out = {
        "v": 1,
        "builtAt": built_at,
        "officialPage": BASE_URL,
        "items": ordered,
    }
    p = os.path.join(DATA, "countryparks.json")
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote countryparks.json:", f"{os.path.getsize(p):,}", "bytes")

    # trails.json（行山模式：全部 168 條 features；起點／終點／長度／難度／途經公園／簡化幾何）
    trail_items.sort(key=lambda t: t["id"])
    trail_types = {}
    for t in trail_items:
        trail_types[t["type"]] = trail_types.get(t["type"], 0) + 1
    tdoc = {
        "v": 1, "builtAt": built_at, "items": trail_items,
        "notes": ["漁護署郊野公園行山徑（CSDI，168 條 features；長途遠足徑按官方分段）。"],
    }
    tp = os.path.join(DATA, "trails.json")
    with open(tp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(tdoc, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote trails.json:", f"{os.path.getsize(tp):,}", "bytes", "items", len(trail_items), "types", trail_types)

    # spots.json
    sp = os.path.join(DATA, "spots.json")
    with open(sp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(spots, fh, ensure_ascii=False, separators=(",", ":"))
    print("updated spots.json:", f"{os.path.getsize(sp):,}", "bytes")

    # --- meta ---
    meta_path = os.path.join(DATA, "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    field_totals = {k: sum(it["f"].get(k, 0) for it in items) for k in FIELDS}
    specials_without = [it["n"] for it in specials_sorted if not it.get("geom")]
    meta["countryParks"] = {
        "builtAt": built_at,
        "listDates": {"parks": "01.03.2024", "specialAreas": "01.04.2011"},
        "counts": {"parks": 25, "specials": 22, "specialsIn": 11, "specialsOut": 11},
        "areasHa": {"parks": parks_ha, "specialsIn": in_ha, "specialsOut": out_ha, "total": parks_ha + out_ha},
        "osm": {"parksWithBoundary": parks_osm, "specialsWithBoundary": specials_osm,
                "specialsWithoutBoundary": specials_without, "orphanInnerRings": osm_info.get("orphanInnerRings", 0)},
        "facilityTotals": field_totals,
        "trailList": {"count": len(trail_items), "types": trail_types},
        "rawRows": raw_totals,
        "closed": {"facilities": ncf, "trails": nct},
        "spotAssign": assign,
        "unmatchedLabels": {k: sorted(v) for k, v in unmatched.items()},
        "corrections": corrections,
        "notes": [
            "官方列表：漁護署「郊野公園及特別地區概覽」— 25 個郊野公園（列表日期 01.03.2024）＋ 22 個特別地區（11 個在郊野公園範圍內、11 個在外；列表日期 01.04.2011）。面積同劃定日期照官方表列；郊野公園合計 43,997 公頃、園內特別地區 1,152 公頃、園外特別地區 845 公頃，郊野公園及特別地區共 44,842 公頃（園內特別地區面積已包含在郊野公園內，唔重複計）。",
            "界線：OpenStreetMap（© OpenStreetMap contributors）郊野公園 relation（boundary=national_park）；25 個郊野公園全部有界線，22 個特別地區得 10 個有界線（其餘 12 個只列官方面積／日期，地圖冇位置，詳情會註明）。界線只作顯示，經 Douglas–Peucker 0.0003° 簡化；面積用官方數字，唔係由 OSM 量度。",
            "設施數目：漁護署郊野公園開放數據（營地、燒烤場、廁所、涼亭、遊客中心、觀景台、加水站、晨運園地、茶水亭、越野單車徑）按官方所在公園標籤歸類；燒烤場以「燒烤地區」計（155 個燒烤地點合併成 49 區）。樹木研習徑解說牌、距離柱、景點用 OSM 界線做點在多邊形內判定；行山徑用取樣點判定（一條徑可途經多個公園，長途遠足徑保留分段）。邊界附近可能歸錯或少數；數字只供參考。",
            "封閉提示：郊野公園封閉設施（21 項）同封閉路段（4 項）係建置時嘅空間數據共享平台快照；官方『預計重開日期』欄位有亂碼，所以只顯示生效日期同『暫時封閉』狀態，出發前請查漁護署『郊野樂行』最新公告。",
            "特別地區：官方表『在郊野公園範圍內之特別地區』冇列明所屬郊野公園，亦冇界線，所以本 App 唔會擅自配對；有 OSM 界線嘅 10 個先會顯示在地圖。",
            "地名：郊野公園用 25 個官方名稱（包括 4 個擴建部分）；去玩模式收集頁嘅 22 個『郊野公園印章』沿用原本去玩點資料，同郊野公園模式嘅 25 個公園口徑唔同。",
            "去玩點歸屬：漁護署營地／燒烤場以官方『所屬郊野公園』為準（OSM 界線唔包部分海岸位時用印章名補返）；康文署燒烤場／泳灘同 OSM 釣點就以 OSM 界線判定，唔在公園界內就唔會計入。",
            "修正：官方特別地區表『大東山』劃定日期寫成 04.01.0980（明顯手誤），本 App 顯示 04.01.1980；其餘日期照原文。",
        ],
    }
    have = {x["id"] for x in meta.get("sources", [])}
    new_sources = [
        {"id": "afcd-cp-list", "name": "漁護署 郊野公園及特別地區概覽（25 郊野公園／22 特別地區：面積、劃定日期、官方介紹）", "url": BASE_URL, "licence": "漁護署網站資料，只供參考"},
        {"id": "afcd-cp-facilities", "name": "漁護署 郊野公園設施開放數據（營地、燒烤場、廁所、涼亭、遊客中心、觀景台、加水站、晨運園地、茶水亭、越野單車徑、樹木研習徑、距離柱）", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-campsite", "licence": "data.gov.hk 開放數據條款"},
        {"id": "csdi-cp-trails", "name": "漁護署 郊野公園行山徑（空間數據共享平台）", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-hikingtrailscp", "licence": "data.gov.hk 開放數據條款"},
        {"id": "csdi-cp-attractions", "name": "漁護署 郊野公園景點（空間數據共享平台）", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-cpattractioncsdi", "licence": "data.gov.hk 開放數據條款"},
        {"id": "csdi-cp-closed", "name": "漁護署 郊野公園封閉設施及封閉路段（空間數據共享平台，建置時快照）", "url": "https://data.gov.hk/tc-data/dataset/hk-afcd-afcdlist-cpclosedtrailcsdi", "licence": "data.gov.hk 開放數據條款"},
        {"id": "osm-cp-boundary", "name": "OpenStreetMap 郊野公園／特別地區界線（© OpenStreetMap contributors）", "url": "https://www.openstreetmap.org/copyright", "licence": "ODbL"},
    ]
    for s in new_sources:
        if s["id"] not in have:
            meta.setdefault("sources", []).append(s)
    with open(meta_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(meta, fh, ensure_ascii=False, separators=(",", ":"))
    print("updated meta.json countryParks section")

    # report
    print("countries:", len(parks_sorted), "parks;", len(specials_sorted), "specials")
    print("facilityTotals:", field_totals)
    print("rawRows:", raw_totals)
    print("specialsWithoutBoundary:", specials_without)
    if unmatched:
        print("UNMATCHED labels:")
        for k, v in sorted(unmatched.items()):
            print("   ", k, "|", sorted(v))
    if corrections:
        print("corrections:", corrections)
    # OSM area sanity vs official
    diffs = []
    for it in parks_sorted:
        if osm_ha_by_id.get(it["id"]) is not None:
            d = (osm_ha_by_id[it["id"]] - it["area"]) / it["area"] * 100
            diffs.append((abs(d), it["n"], d))
    diffs.sort(reverse=True)
    print("OSM area vs official (top 6 abs diff):")
    for _, n, d in diffs[:6]:
        print("   %+.1f%% %s" % (d, n))
    print("OSM total area parks: %.0f ha vs official %d ha" % (sum(v or 0 for k, v in osm_ha_by_id.items() if k.startswith("cp-")), parks_ha))


if __name__ == "__main__":
    main()
