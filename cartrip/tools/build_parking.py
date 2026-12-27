# -*- coding: utf-8 -*-
"""車遊香港 — 泊車資料 build（停車場 / 街邊咪錶 / 感應車位）。

跑法（要在 build_data.py 之後跑，因為會更新 data/meta.json）：
    C:\\Users\\Administrator\\.dsh\\tools\\playwright-venv\\Scripts\\python.exe tools\\build_parking.py

輸入（tools/_raw/）：
    dpo_info_zh.json          運輸署＋東九龍一站式停車場基本資料（591）
    gpa_carparks_tc.json      政府產業署公眾停車場（19）
    overpass_fishing_parking.json  OSM 停車場（amenity=parking）
    td_parkingspaces.csv      全港咪錶車位（PoleId / ParkingSpaceId / 地址 / 車種 / LPP / 收費）
    td_nm_parkingspace.csv    無咪錶感應車位位置
    td_nm_occupancystatus.csv 感應車位佔用狀態（建置時快照；來源唔支援 CORS，runtime 取唔到）
輸出：
    data/carparks.json  官方 591 + GPA 1（未能配對嘅）＋ OSM（有名字或有用標籤）
    data/meters.json    11,246 支咪錶柱 / 20,745 個車位（測試咪錶已剔除）
    data/sensors.json   感應車位（建置時快照）
    data/meta.json      加 parking 段、來源、註釋、剔除紀錄
"""
import csv
import io
import json
import math
import os
import re
import sys
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
RAW = os.path.join(HERE, "_raw")
DATA = os.path.join(ROOT, "data")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DISTRICT_ZH = ["中西區", "灣仔區", "東區", "南區", "油尖旺區", "深水埗區", "九龍城區", "黃大仙區", "觀塘區",
               "荃灣區", "屯門區", "元朗區", "北區", "大埔區", "沙田區", "西貢區", "離島區", "葵青區"]
CENTRE_ZH = [d[:-1] for d in DISTRICT_ZH]  # 有啲數據來源區名冇「區」字


# ---------------- helpers ----------------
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
        if header_key in r:
            hi = i
            break
    if hi is None:
        raise RuntimeError(f"header with {header_key} not found in {fn}")
    hdr = [c.strip() for c in rows[hi]]
    data = []
    for r in rows[hi + 1:]:
        if not any(c.strip() for c in r):
            continue
        if len(r) < len(hdr):
            r = r + [""] * (len(hdr) - len(r))
        data.append(r)
    return hdr, data


def clean(s):
    return " ".join(str(s or "").split()).strip()


def num(v, default=None):
    try:
        return float(str(v).strip())
    except Exception:
        return default


def hav(lat1, lng1, lat2, lng2):
    R = 6371000.0
    r = math.pi / 180
    p1, p2 = lat1 * r, lat2 * r
    dp, dl = (lat2 - lat1) * r, (lng2 - lng1) * r
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(a)))


def norm_district(name, lat, lng, districts):
    s = clean(name)
    if s in DISTRICT_ZH:
        return s
    if s in CENTRE_ZH:
        return s + "區"
    if s and s + "區" in DISTRICT_ZH:
        return s + "區"
    # 用 18 區界 polygon 推斷
    if lat is not None and lng is not None:
        for d in districts:
            if point_in_poly(lng, lat, d["polys"]):
                return d["zh"]
    return ""


def point_in_ring(x, y, ring):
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


def point_in_poly(lng, lat, polys):
    # polys: list of polygons, each = [outer, hole...]
    for poly in polys:
        if point_in_ring(lng, lat, poly[0]):
            if not any(point_in_ring(lng, lat, h) for h in poly[1:]):
                return True
    return False


def load_districts():
    g = json.load(open(os.path.join(DATA, "basemap.json"), encoding="utf-8"))
    out = []
    for f in g["features"]:
        geom = f["geometry"]
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        out.append({"zh": f["properties"]["zh"], "polys": polys})
    return out


def parse_dmy_time(s):
    """感應車位時間格式：D/M/YYYY H:MM:SS（香港時間）→ epoch ms。"""
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{1,2}):(\d{1,2})", str(s or ""))
    if not m:
        return None
    d, mo, y, hh, mm, ss = [int(x) for x in m.groups()]
    try:
        dt = datetime(y, mo, d, hh, mm, ss, tzinfo=timezone(timedelta(hours=8)))
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


# ---------------- official car parks (DPO one-stop info, zh_TW) ----------------
def load_official():
    # DPO 一站式資料將冇 open/closed 資料嘅 TD 停車場標成 CLOSED（實測 利園一期／二期等都俾標 CLOSED），
    # 唔可以當成「已關閉」。用運輸署 basic_info 嘅 opening_status 校正 TD 停車場：
    #   OPEN/open → OPEN；None → ''（未知）。東九龍 25 個（數字 park_Id）保留 DPO 狀態。
    td_status = {}
    try:
        tb = json.load(open(os.path.join(RAW, "td_carpark_basic.json"), encoding="utf-8-sig")).get("car_park", [])
        for x in tb:
            s = str(x.get("opening_status") or "").strip().lower()
            td_status[str(x.get("park_id"))] = "OPEN" if s == "open" else ""
    except Exception as e:
        print("  WARN: cannot read td_carpark_basic.json for status override:", e)
    j = json.load(open(os.path.join(RAW, "dpo_info_zh.json"), encoding="utf-8-sig"))
    res = j.get("results") or []
    out = []
    for r in res:
        pid = str(r.get("park_Id"))
        la, ln = num(r.get("latitude")), num(r.get("longitude"))
        if la is None or ln is None:
            continue
        hl = []
        for h in r.get("heightLimits") or []:
            hv = num(h.get("height"))
            if hv is not None and hv > 0:
                hl.append([round(hv, 2), clean(h.get("remark"))])
        fees = []
        VEHS = [("privateCar", "私家車／客貨車"), ("LGV", "輕型貨車"), ("HGV", "重型貨車"),
                ("coach", "旅遊巴"), ("motorCycle", "電單車"), ("CV", "貨櫃車")]
        for vk, vlabel in VEHS:
            v = r.get(vk)
            if not isinstance(v, dict):
                continue
            for ch in (v.get("hourlyCharges") or [])[:3]:
                price = ch.get("price")
                if price is None and ch.get("usageThresholds"):
                    price = (ch["usageThresholds"][0] or {}).get("price")
                parts = [vlabel + "："]
                if price is not None:
                    parts.append(f"每小時 ${price:g}" if isinstance(price, (int, float)) else f"${price}")
                ps, pe = ch.get("periodStart"), ch.get("periodEnd")
                if ps and pe:
                    parts.append(f"（{ps}–{pe}）")
                rm = clean(ch.get("remark"))
                if rm:
                    parts.append(" " + rm[:80])
                fees.append("".join(parts))
            if len(fees) >= 8:
                break
        sp = {}
        if r.get("nature"):  # 東九龍 25 個先有靜態泊位數
            for vk, short in (("privateCar", "P"), ("LGV", "L"), ("HGV", "H"), ("coach", "C"), ("motorCycle", "M")):
                v = r.get(vk)
                if isinstance(v, dict) and isinstance(v.get("space"), (int, float)) and v["space"] > 0:
                    sp[short] = int(v["space"])
        oh = []
        for o in (r.get("openingHours") or [])[:4]:
            ps, pe = o.get("periodStart"), o.get("periodEnd")
            if ps or pe:
                oh.append(f"{ps or '?'}–{pe or '?'}")
        cp = {
            "id": "dpo|" + pid, "src": "official", "pid": pid,
            "n": clean(r.get("name")),
            "a": clean(r.get("displayAddress")),
            "la": round(la, 6), "ln": round(ln, 6),
            "d": norm_district(r.get("district"), la, ln, DISTRICTS),
            "st": clean(r.get("opening_status")),
            "nat": clean(r.get("nature")),
            "ct": clean(r.get("carpark_Type")),
            "ph": clean(r.get("contactNo")),
            "web": clean(r.get("website")),
            "hl": hl,
            "fees": fees[:8],
            "sp": sp,
            "fac": r.get("facilities") or [],
            "pay": r.get("paymentMethods") or [],
            "oh": oh,
        }
        if pid in td_status:
            cp["st"] = td_status[pid]  # 包括 tdc 同 tds 前綴嘅運輸署停車場
        # 清理空欄位
        out.append({k: v for k, v in cp.items() if v not in ("", [], {}, None)})
    return out


# ---------------- GPA enrichment ----------------
GPA_EXTRA_COORDS = {
    # OSM way 853635286（新界（沙田）法醫學大樓 building，座標取自 OSM）
    "新界(沙田)法醫學大樓": (22.373860, 114.169524),
}


def load_gpa(official):
    raw = open(os.path.join(RAW, "gpa_carparks_tc.json"), "rb").read().decode("utf-8-sig")
    rows = json.loads(raw, strict=False)
    merged = 0
    added = 0
    unmatched = []
    for g in rows:
        nm = clean(g.get("停車場名稱"))
        if not nm:
            continue
        hit = None
        for cp in official:
            cn = clean(cp.get("n"))
            if nm and (nm in cn or cn in nm):
                hit = cp
                break
        fee = clean(g.get("停車收費資料"))
        hours = clean(g.get("開放時間"))
        ev = sum(int(num(g.get(k)) or 0) for k in ("標準充電器", "標準兼中速充電器", "中速充電器", "快速充電器"))
        gpa = {
            "sp": clean(g.get("停車場規模(含殘疾人士停車位)")),
            "h": num(g.get("高度限制(米)")),
            "oh": hours,
            "fee": fee,
            "ph": clean(g.get("停車場查詢熱線(如適用)")),
            "ev": ev,
            "dis": int(num(g.get("殘疾人士停車位數量")) or 0),
        }
        gpa = {k: v for k, v in gpa.items() if v not in ("", None, 0)}
        if hit is not None:
            hit["gpa"] = gpa
            merged += 1
            continue
        if nm in GPA_EXTRA_COORDS:
            la, ln = GPA_EXTRA_COORDS[nm]
            cp = {
                "id": "gpa|" + nm, "src": "gpa", "n": nm,
                "a": clean(g.get("停車場地址")), "la": la, "ln": ln,
                "d": norm_district(g.get("區域"), la, ln, DISTRICTS),
                "gpa": gpa, "coordNote": "座標取自 OpenStreetMap 建築位置",
            }
            official.append(cp)
            added += 1
        else:
            unmatched.append(nm)
    return merged, added, unmatched


# ---------------- OSM car parks ----------------
def osm_parking():
    j = json.load(open(os.path.join(RAW, "overpass_fishing_parking.json"), encoding="utf-8"))
    return [e for e in j["elements"] if e.get("tags", {}).get("amenity") == "parking"]


def osm_usable(e):
    t = e.get("tags", {})
    if t.get("access") in ("private", "no", "delivery", "permit"):
        return False
    if t.get("motor_vehicle") == "no" or t.get("vehicle") == "no":
        return False
    if t.get("parking") in ("bicycle", "motorcycle"):
        return False
    return True


def osm_rich(e):
    t = e.get("tags", {})
    if any(t.get(k) not in (None, "", "no") for k in ("capacity", "fee", "charge", "operator", "opening_hours", "maxheight", "covered")):
        return True
    if t.get("parking") in ("multi-storey", "underground", "street_side", "lane"):
        return True
    if t.get("building") in ("parking", "yes"):
        return True
    return False


def osm_name(e):
    t = e.get("tags", {})
    return clean(t.get("name:zh") or t.get("name") or t.get("name:zh-Hant") or "")


# 私人／受限場只收「似住宅、商廈、月租停車場」嘅具名項目；以下係巴士廠、車房、卸貨區、
# 的士／高爾夫球車等候區、政府／警署／職員專用等明顯唔係俾人泊車嘅設施。
PRIVATE_SKIP_TOKENS = (
    "車廠", "車房", "巴士", "城巴", "九巴", "龍運", "冠忠", "粵港", "貨櫃", "卸貨",
    "loading", "depot", "garage", "coach", "taxi", "的士", "高爾夫", "golf",
    "訓練", "training", "考試", "testing", "警署", "police", "職員", "staff",
    "物流", "1j1", "候籌", "緩衝", "缓冲", "貨車", "truck", "lorry",
    "深圳市", "华侨城", "華僑城", "中場", "infield", "轉機", "park & fly", "park&fly",
    "arena", "體藝", "体艺", "mosque", "清真", "多層停車場",
)


def load_osm_parking(official):
    stats = {"total": 0, "restricted": 0, "nearOfficial": 0, "selfDup": 0, "unnamedPlain": 0, "outside": 0,
             "keptNamed": 0, "keptUnnamed": 0, "privateKept": 0, "privateSkipped": 0}
    off_coords = [(c["la"], c["ln"]) for c in official]
    usable = []
    for e in osm_parking():
        stats["total"] += 1
        if not osm_usable(e):
            stats["restricted"] += 1
            continue
        c = e.get("center") or {"lat": e.get("lat"), "lon": e.get("lon")}
        la, ln = c.get("lat"), c.get("lon")
        if la is None or ln is None:
            continue
        usable.append((e, la, ln))
    named_kept = []
    kept = []
    out = []
    for e, la, ln in usable:
        nm = osm_name(e)
        ne = clean(e.get("tags", {}).get("name:en") or "")
        if not nm and not osm_rich(e):
            stats["unnamedPlain"] += 1
            continue
        if any(hav(la, ln, oa, ob) <= 80 for oa, ob in off_coords):
            stats["nearOfficial"] += 1
            continue
        if nm and any(nm == osm_name(o[0]) and hav(la, ln, o[1], o[2]) <= 80 for o in named_kept):
            stats["selfDup"] += 1
            continue
        if not nm:
            # 無名但有用標籤：太近已收嘅停車場就當重複
            if any(hav(la, ln, o[1], o[2]) <= 60 for o in kept):
                stats["selfDup"] += 1
                continue
        d = norm_district("", la, ln, DISTRICTS)
        if not d:
            stats["outside"] += 1
            continue
        t = e.get("tags", {})
        cp = {
            "id": "osm|" + e["type"][0] + str(e["id"]), "src": "osm",
            "n": nm, "ne": ne, "la": round(la, 6), "ln": round(ln, 6), "d": d,
            "cp": int(num(t.get("capacity"))) if num(t.get("capacity")) else None,
            "fee": clean(t.get("fee")), "ch": clean(t.get("charge")),
            "acc": clean(t.get("access")), "pk": clean(t.get("parking")),
            "oh": clean(t.get("opening_hours")), "mh": clean(t.get("maxheight")),
            "op": clean(t.get("operator")), "cov": clean(t.get("covered")),
            "bld": clean(t.get("building")), "sf": clean(t.get("surface")),
            "pkname": clean(e.get("tags", {}).get("name") or ""),
        }
        cp = {k: v for k, v in cp.items() if v not in ("", None, [], {})}
        out.append(cp)
        kept.append((e, la, ln))
        if nm:
            named_kept.append((e, la, ln))
            stats["keptNamed"] += 1
        else:
            stats["keptUnnamed"] += 1

    # 第二輪：具名私人／受限停車場（住戶、職員、月租、送貨等）。另類標示，唔當公眾場。
    for e in osm_parking():
        t = e.get("tags", {})
        if t.get("access") not in ("private", "no", "delivery", "permit"):
            continue
        if t.get("motor_vehicle") == "no" or t.get("vehicle") == "no":
            stats["privateSkipped"] += 1
            continue
        if t.get("parking") in ("bicycle", "motorcycle"):
            stats["privateSkipped"] += 1
            continue
        nm = osm_name(e)
        if not nm:
            stats["privateSkipped"] += 1
            continue
        blob = " ".join([nm, clean(t.get("name:en") or ""), clean(t.get("operator") or "")]).lower()
        if any(tok in blob for tok in PRIVATE_SKIP_TOKENS):
            stats["privateSkipped"] += 1
            continue
        c = e.get("center") or {"lat": e.get("lat"), "lon": e.get("lon")}
        la, ln = c.get("lat"), c.get("lon")
        if la is None or ln is None:
            continue
        if any(hav(la, ln, oa, ob) <= 80 for oa, ob in off_coords):
            stats["privateSkipped"] += 1
            continue
        if any(nm == osm_name(o[0]) and hav(la, ln, o[1], o[2]) <= 80 for o in named_kept):
            stats["privateSkipped"] += 1
            continue
        d = norm_district("", la, ln, DISTRICTS)
        if not d:
            stats["privateSkipped"] += 1
            continue
        cp = {
            "id": "osm|" + e["type"][0] + str(e["id"]), "src": "osm",
            "n": nm, "ne": clean(t.get("name:en") or ""), "la": round(la, 6), "ln": round(ln, 6), "d": d,
            "cp": int(num(t.get("capacity"))) if num(t.get("capacity")) else None,
            "fee": clean(t.get("fee")), "ch": clean(t.get("charge")),
            "acc": clean(t.get("access")), "pk": clean(t.get("parking")),
            "oh": clean(t.get("opening_hours")), "mh": clean(t.get("maxheight")),
            "op": clean(t.get("operator")), "cov": clean(t.get("covered")),
            "bld": clean(t.get("building")), "sf": clean(t.get("surface")),
            "pkname": clean(e.get("tags", {}).get("name") or ""),
            "priv": 1,
        }
        cp = {k: v for k, v in cp.items() if v not in ("", None, [], {})}
        out.append(cp)
        kept.append((e, la, ln))
        named_kept.append((e, la, ln))
        stats["privateKept"] += 1
    return out, stats


# ---------------- metered parking spaces ----------------
def parse_meter_timestamp_epoch(s):
    # runtime 都會用同一邏輯（JS）；呢度只用嚟做 sanity check，唔寫入 data
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})(?:\s*(AM|PM))?", str(s or ""), re.I)
    if not m:
        return None
    mo, d, y, hh, mm, ss, ap = m.groups()
    hh = int(hh)
    if ap:
        ap = ap.upper()
        if ap == "PM" and hh != 12:
            hh += 12
        if ap == "AM" and hh == 12:
            hh = 0
    try:
        dt = datetime(int(y), int(mo), int(d), hh, int(mm), int(ss), tzinfo=timezone(timedelta(hours=8)))
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def build_meters():
    hdr, data = csv_table("td_parkingspaces.csv", "PoleId")
    C = {n: i for i, n in enumerate(hdr)}
    skipped_test_spaces = 0
    skipped_test_poles = set()
    real = []
    for r in data:
        pid = r[C["PoleId"]].strip()
        if not pid:
            continue
        if pid.isdigit() and int(pid) > 90000:  # 內部測試 / 即將投入服務
            skipped_test_spaces += 1
            skipped_test_poles.add(pid)
            continue
        real.append(r)
    bypole = {}
    order = []
    for r in real:
        p = r[C["PoleId"]].strip()
        if p not in bypole:
            bypole[p] = []
            order.append(p)
        bypole[p].append(r)
    try:
        order.sort(key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
    except Exception:
        pass
    streets_index = {}
    streets = []
    districts = []
    d_index = {}
    poles = []
    mixed = 0
    for p in order:
        rows = bypole[p]
        attrs = set()
        for r in rows:
            attrs.add((r[C["VehicleType"]].strip().upper(), int(num(r[C["LPP"]]) or 0),
                       r[C["OperatingPeriod"]].strip(), int(num(r[C["TimeUnit"]]) or 0),
                       float(num(r[C["PaymentUnit"]]) or 0)))
        if len(attrs) > 1:
            mixed += 1
        vt, lpp, op, tu, pu = sorted(attrs)[0]
        st = clean(rows[0][C["Street_tc"]])
        se = clean(rows[0][C["SectionOfStreet_tc"]])
        lat = sum(float(r[C["Latitude"]]) for r in rows) / len(rows)
        lng = sum(float(r[C["Longitude"]]) for r in rows) / len(rows)
        d = norm_district(rows[0][C["District_tc"]], lat, lng, DISTRICTS)
        if (st, se) not in streets_index:
            streets_index[(st, se)] = len(streets)
            streets.append([st, se])
        if d not in d_index:
            d_index[d] = len(districts)
            districts.append(d)
        poles.append([p, round(lat, 6), round(lng, 6), streets_index[(st, se)], d_index[d],
                      [r[C["ParkingSpaceId"]].strip() for r in rows], [vt, lpp, op, tu, pu]])
    obj = {"v": 1, "districts": districts, "streets": streets, "poles": poles}
    stats = {"poles": len(poles), "spaces": len(real), "skippedTestSpaces": skipped_test_spaces,
             "skippedTestPoles": len(skipped_test_poles), "mixedPoles": mixed,
             "streets": len(streets), "emptyStreet": sum(1 for x in poles if streets[x[3]][0] == "")}
    return obj, stats


# ---------------- non-metered sensor spaces ----------------
def build_sensors():
    hdr, data = csv_table("td_nm_parkingspace.csv", "ParkingSpaceId")
    C = {n: i for i, n in enumerate(hdr)}
    occ = {}
    ohdr, odata = csv_table("td_nm_occupancystatus.csv", "ParkingSpaceId")
    OC = {n: i for i, n in enumerate(ohdr)}
    for r in odata:
        occ[r[OC["ParkingSpaceId"]].strip()] = (r[OC["OccupancyStatus"]].strip().upper(),
                                                 parse_dmy_time(r[OC["OccupancyDateChanged"]]))
    out = []
    for r in data:
        sid = r[C["ParkingSpaceId"]].strip()
        la, ln = num(r[C["Latitude"]]), num(r[C["Longitude"]])
        if not sid or la is None or ln is None:
            continue
        st = clean(r[C["Street_tc"]])
        se = clean(r[C["SectionOfStreet_tc"]])
        d = norm_district(r[C["District_tc"]], la, ln, DISTRICTS)
        oc, ts = occ.get(sid, (None, None))
        out.append({"id": sid, "f": clean(r[C["FeatureID"]]), "la": round(la, 6), "ln": round(ln, 6),
                    "st": st, "se": se, "d": d, "vt": clean(r[C["VehicleType"]]).upper(),
                    "occ": oc, "t": ts})
    stats = {"spaces": len(out), "withOcc": sum(1 for x in out if x["occ"]), "missingOcc": sum(1 for x in out if not x["occ"])}
    return out, stats


# ---------------- main ----------------
def main():
    global DISTRICTS
    DISTRICTS = load_districts()
    official = load_official()
    n_official_before = len(official)
    gpa_merged, gpa_added, gpa_unmatched = load_gpa(official)
    osm, osm_stats = load_osm_parking(official)
    carparks = official + osm

    meters, meter_stats = build_meters()
    sensors, sensor_stats = build_sensors()

    # ---- sanity ----
    assert len({c["id"] for c in carparks}) == len(carparks), "duplicate carpark ids"
    for c in carparks:
        assert 22.10 <= c["la"] <= 22.60 and 113.75 <= c["ln"] <= 114.50, ("carpark out of HK", c.get("n"), c["la"], c["ln"])
    for p in meters["poles"]:
        assert 22.10 <= p[1] <= 22.60 and 113.75 <= p[2] <= 114.50, ("meter out of HK", p[0], p[1], p[2])
        assert p[6][0] in ("A", "G", "C"), ("bad vehicle type", p)
    for s in sensors:
        assert 22.10 <= s["la"] <= 22.60 and 113.75 <= s["ln"] <= 114.50, ("sensor out of HK", s["id"])

    built_at = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    counts = {
        "dpoOfficial": n_official_before, "gpaMerged": gpa_merged, "gpaAdded": gpa_added,
        "osmKept": len(osm), "osmPrivateKept": sum(1 for c in osm if c.get("priv")),
        "osmPublicKept": sum(1 for c in osm if not c.get("priv")),
        "carparksTotal": len(carparks),
        "meterPoles": meter_stats["poles"], "meterSpaces": meter_stats["spaces"],
        "sensorSpaces": sensor_stats["spaces"],
    }

    for fn, obj in (("carparks.json", carparks), ("meters.json", meters), ("sensors.json", sensors)):
        p = os.path.join(DATA, fn)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        print(f"  wrote {fn}: {os.path.getsize(p):,} bytes")

    meta_path = os.path.join(DATA, "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    meta["parking"] = {
        "builtAt": built_at,
        "counts": counts,
        "osmStats": osm_stats,
        "meterStats": meter_stats,
        "sensorStats": sensor_stats,
        "gpaUnmatched": gpa_unmatched,
        "dropped": [
            {"name": "咪錶測試／即將投入服務車位", "source": "運輸署 咪錶泊車位分佈", "reason": f"PoleId > 90000 屬內部測試或未投入服務：{meter_stats['skippedTestPoles']} 支柱 / {meter_stats['skippedTestSpaces']} 個車位已剔除"},
            {"name": "OSM 無名、無資料停車場", "source": "OpenStreetMap", "reason": f"無名稱亦無車位／收費／類型等標籤，避免地圖充斥無法辨認嘅點：{osm_stats['unnamedPlain']} 個"},
            {"name": "OSM 私用／受限停車場", "source": "OpenStreetMap", "reason": f"access=private/no/delivery/permit 或 motor_vehicle=no：{osm_stats['restricted']} 個（具名住宅／商廈／月租私人場 {osm_stats['privateKept']} 個已收入並標示「私人／月租」；其餘無名或屬巴士廠／車房／卸貨區／職員專用等非泊車設施 {osm_stats['restricted'] - osm_stats['privateKept']} 個剔除）"},
            {"name": "OSM 與官方重複", "source": "OpenStreetMap", "reason": f"與官方停車場 80 米內：{osm_stats['nearOfficial']} 個；OSM 自身重複：{osm_stats['selfDup']} 個"},
        ] + ([{"name": ", ".join(gpa_unmatched), "source": "政府產業署", "reason": "找不到對應座標，未加入"}] if gpa_unmatched else []),
        "notes": [
            "官方停車場＝運輸署／東九龍一站式 API 591 個（基本資料＋即時空位）＋政府產業署 19 個（18 個配對後加泊位／收費／高度資料，1 個「新界(沙田)法醫學大樓」用 OSM 建築座標加入）。",
            "社區停車場＝OpenStreetMap amenity=parking（公眾／容許公眾／顧客）＋具名私人／月租停車場（access=private/permit/no/delivery，另標「私人／月租」，通常只限住戶、職員或月租用戶，唔一定對外開放）；剔除巴士廠／車房／卸貨區等非泊車設施、與官方 80 米內重複、無名又無任何標籤者；未必開放公眾、未必即時、容量未核實。",
            "街邊咪錶＝運輸署咪錶泊車位分佈（11,246 支柱 / 20,745 個車位）；車位類型 A＝任何車輛（中型及重型貨車、巴士、電單車、單車除外）、G＝貨車、C＝旅遊巴；LPP＝最長一次可買時段；每 15/30 分鐘 $2 或 $4。",
            "咪錶佔用狀態（V 空／O 佔）由運輸署新咪錶提供，runtime 直接讀取官方 CSV；顯示「最後狀態更新」時間，過舊會標示，唔當即時。",
            "感應車位＝運輸署非咪錶路邊感應器試驗計劃（約 250 個），來源唔支援跨網域讀取（冇 CORS），所以只用建置時快照並在 UI 明示。",
            "即時車位只限有參與嘅停車場；「即時有位」篩選只計私家車／客貨車（或該場唯一車種）有實際空位或「有位（不提供數目）」，唔計社區停車場／感應快照。",
            "開放狀態：東九龍 25 個停車場用一站式 API 嘅 OPEN／CLOSED；運輸署停車場改用運輸署 basic_info（一站式 API 會將冇狀態嘅 TD 停車場標成 CLOSED，實測利園一期等都被標 CLOSED，已校正為未知）。",
        ],
    }
    have_src = {x["id"] for x in meta.get("sources", [])}
    new_sources = [
        {"id": "dpo-carpark", "name": "數字政策辦公室 停車場資料及即時空位（一站式：運輸署＋東九龍）", "url": "https://data.gov.hk/tc-data/dataset/hk-dpo-datagovhk1-carpark-info-vacancy", "licence": "data.gov.hk 開放數據條款"},
        {"id": "td-meters", "name": "運輸署 咪錶泊車位分佈及新咪錶佔用狀態", "url": "https://data.gov.hk/tc-data/dataset/hk-td-msd_1-metered-parking-spaces-data", "licence": "data.gov.hk 開放數據條款"},
        {"id": "td-sensors", "name": "運輸署 無咪錶感應車位位置及佔用狀態", "url": "https://data.gov.hk/tc-data/dataset/hk-td-msd_2-non-metered-parking-spaces-data", "licence": "data.gov.hk 開放數據條款"},
        {"id": "gpa-carparks", "name": "政府產業署 公眾政府停車場", "url": "https://data.gov.hk/tc-data/dataset/hk-gpa-msd-gpa-psi-t-cp", "licence": "data.gov.hk 開放數據條款"},
    ]
    for s in new_sources:
        if s["id"] not in have_src:
            meta.setdefault("sources", []).append(s)
    with open(meta_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    print("   wrote meta.json parking section")
    print("counts:", counts)
    print("osmStats:", osm_stats)
    print("meterStats:", meter_stats)
    print("sensorStats:", sensor_stats, "gpaMerged:", gpa_merged, "gpaAdded:", gpa_added, "gpaUnmatched:", gpa_unmatched)


if __name__ == "__main__":
    main()
