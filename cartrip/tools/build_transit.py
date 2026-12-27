#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
車遊香港 — 公共交通資料（v0.4）
跑法：fetch_sources.py → build_data.py → build_parking.py → build_countryparks.py → build_transit.py → verify.py

輸入（tools/_raw）：
  gtfs_agency.txt / gtfs_stops.txt / gtfs_routes.txt / gtfs_trips.txt / gtfs_stop_times.txt
      運輸署「公共運輸服務班次資料」GTFS（專營巴士、專線小巴、渡輪、電車、山頂纜車；建置時快照）
  mtr_lines_and_stations.csv / light_rail_routes_and_stops.csv
      港鐵重鐵站名／線路同輕鐵站名（官方）
  overpass_mtr_stations.json
      OpenStreetMap 車站座標（station=subway/train/light_rail；© OpenStreetMap contributors）

輸出（覆寫）：
  data/spots.json         加 tr 欄位（去玩點附近公共交通）
  data/countryparks.json  加 tr 欄位（官方代表點附近公共交通；冇座標嘅特別地區唔加）
  data/trails.json        加 tr 欄位（路線起點附近公共交通）
  data/meta.json          transit 段、sources、notes

口徑：
  - 巴士／小巴／渡輪／電車／山頂纜車：每個 entity 只計 3 公里內最近 3 個站；3 公里內冇站就計最近 1 個（≤15 公里）。
  - 每站每個營運商最多列 10 條路線、最多 5 個營運商；路線號碼用 route_short_name（渡輪等冇 short name 就用 route_long_name）。
  - 鐵路：重鐵 97 個官方站（線路名照港鐵 CSV）＋ 輕鐵 68 個官方站；只列 8 公里內最近 2 個（重鐵／輕鐵一齊排）。
  - 全部係建置時快照、直線距離，唔係實時班次／ETA，亦唔係步行路線。
  - 郊野公園用官方代表點（公園範圍大，唔代表出入口）；行山路線用幾何第一點（起點附近）。
"""
import re
import os
import sys
import json
import csv
import math
from collections import defaultdict
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw")
DATA = os.path.abspath(os.path.join(HERE, "..", "data"))
TZ = timezone(timedelta(hours=8))

AGENCY_LABEL = {
    "KMB": "九巴", "LWB": "龍運", "KMB+CTB": "九巴/城巴", "LWB+CTB": "龍運/城巴",
    "CTB": "城巴", "NLB": "新大嶼山巴士", "LRTFeeder": "港鐵巴士",
    "GMB": "專線小巴", "FERRY": "渡輪", "TRAM": "電車", "PTRAM": "山頂纜車",
    "PI": "居民巴士", "DB": "居民巴士",
}
AGENCY_ORDER = ["九巴", "九巴/城巴", "龍運", "龍運/城巴", "城巴", "新大嶼山巴士", "港鐵巴士", "專線小巴", "渡輪", "電車", "山頂纜車", "居民巴士"]
MTR_LINE_NAME = {
    "AEL": "機場快綫", "TCL": "東涌綫", "TKL": "將軍澳綫", "TML": "屯馬綫", "EAL": "東鐵綫",
    "SIL": "南港島綫", "TWL": "荃灣綫", "KTL": "觀塘綫", "ISL": "港島綫", "DRL": "迪士尼綫",
}
MTR_LINE_ORDER = ["AEL", "DRL", "EAL", "ISL", "KTL", "SIL", "TCL", "TKL", "TML", "TWL"]


def hav(lat1, lng1, lat2, lng2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def natural_key(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", str(s))]


def clean_stop_name(raw):
    """GTFS stop_name 係 '[CTB] 曉翠街, 小西灣道|[KMB] 曉翠街/<BR>...' 之類 → (站名, 道路)。"""
    for part in str(raw or "").split("|"):
        v = re.sub(r"^\[[^\]]+\]\s*", "", part).replace("<BR>", "/").strip()
        v = v.split("/")[0].strip()
        if not v:
            continue
        bits = re.split(r"[,，]\s*", v, maxsplit=1)
        name = bits[0].strip()
        road = bits[1].strip() if len(bits) > 1 else ""
        if name:
            return name, road
    return str(raw or "").strip(), ""


def norm_station_name(s):
    s = re.sub(r"\s+", "", str(s or ""))
    if s.endswith("站"):
        s = s[:-1]
    return s.replace("茘", "荔")


def read_csv_dict(fn, enc="utf-8-sig"):
    with open(os.path.join(RAW, fn), encoding=enc, newline="") as fh:
        return list(csv.DictReader(fh))


def load_gtfs():
    routes = {}
    for r in read_csv_dict("gtfs_routes.txt"):
        ag = (r.get("agency_id") or "").strip()
        if ag == "XB" or ag not in AGENCY_LABEL:
            continue  # 皇崗過境巴士唔算本地公共交通
        short = (r.get("route_short_name") or "").strip()
        if not short:
            short = (r.get("route_long_name") or "").strip()
        if not short:
            continue
        routes[r["route_id"]] = {"short": short, "agency": ag}

    trip_route = {}
    for r in read_csv_dict("gtfs_trips.txt"):
        rid = r.get("route_id")
        if rid in routes:
            trip_route[r["trip_id"]] = rid

    stop_routes = defaultdict(set)
    path = os.path.join(RAW, "gtfs_stop_times.txt")
    n_rows = 0
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rd = csv.reader(fh)
        hdr = next(rd)
        ti, si = hdr.index("trip_id"), hdr.index("stop_id")
        for row in rd:
            n_rows += 1
            rid = trip_route.get(row[ti])
            if rid:
                stop_routes[row[si]].add(rid)

    stops = []
    for r in read_csv_dict("gtfs_stops.txt"):
        try:
            lat, lon = float(r.get("stop_lat") or ""), float(r.get("stop_lon") or "")
        except ValueError:
            continue
        if not (22.10 <= lat <= 22.60 and 113.78 <= lon <= 114.50):
            continue
        sid = r.get("stop_id")
        if not stop_routes.get(sid):
            continue
        name, road = clean_stop_name(r.get("stop_name"))
        if not name:
            continue
        stops.append({"sid": sid, "lat": lat, "lon": lon, "name": name, "road": road, "lat_r": round(lat, 5), "lon_r": round(lon, 5)})
    return routes, stops, stop_routes, n_rows


def stop_route_groups(sid, routes, stop_routes):
    by_ag = {}
    for rid in stop_routes.get(sid, ()):  # rid 已濾走 XB
        r = routes.get(rid)
        if not r:
            continue
        label = AGENCY_LABEL.get(r["agency"], r["agency"])
        by_ag.setdefault(label, set()).add(r["short"])
    out = []
    for label in sorted(by_ag, key=lambda k: (AGENCY_ORDER.index(k) if k in AGENCY_ORDER else 99, k)):
        nums = sorted(by_ag[label], key=natural_key)
        if nums:
            out.append([label, nums[:10]])
        if len(out) >= 5:
            break
    return out


def load_rail():
    rows = read_csv_dict("mtr_lines_and_stations.csv")
    station_lines = {}
    for r in rows:
        nm = norm_station_name(r.get("Chinese Name"))
        code = (r.get("Line Code") or "").strip()
        if not nm or not code:
            continue
        station_lines.setdefault(nm, [])
        if code not in station_lines[nm]:
            station_lines[nm].append(code)

    lr_rows = read_csv_dict("light_rail_routes_and_stops.csv")
    lr_names = {}
    for r in lr_rows:
        nm = norm_station_name(r.get("Chinese Name"))
        if nm:
            lr_names[nm] = nm

    osm = json.load(open(os.path.join(RAW, "overpass_mtr_stations.json"), encoding="utf-8"))
    coords = {}
    for e in osm.get("elements", []):
        t = e.get("tags", {}) or {}
        kind = t.get("station")
        if kind not in ("subway", "train", "light_rail"):
            continue
        nm = norm_station_name(t.get("name:zh") or t.get("name") or "")
        if not nm:
            continue
        lat = e.get("lat")
        lon = e.get("lon")
        if lat is None and e.get("center"):
            lat, lon = e["center"].get("lat"), e["center"].get("lon")
        if lat is None or lon is None:
            continue
        prio = {"subway": 0, "train": 1, "light_rail": 2}[kind]
        cur = coords.get(nm)
        if cur is None or prio < cur[0]:
            coords[nm] = (prio, float(lat), float(lon))

    rail = []
    matched = 0
    for nm, codes in station_lines.items():
        c = coords.get(nm)
        if not c:
            continue
        matched += 1
        codes_sorted = sorted(codes, key=lambda k: MTR_LINE_ORDER.index(k) if k in MTR_LINE_ORDER else 99)
        lines = [MTR_LINE_NAME.get(k, k) for k in codes_sorted]
        if nm in lr_names:
            lines.append("輕鐵")
        rail.append({"n": nm, "line": "／".join(lines), "kind": "mtr", "lat": c[1], "lon": c[2]})
    lr_matched = 0
    lr_extra = []
    for nm in lr_names:
        if nm in station_lines:
            continue
        c = coords.get(nm)
        if not c:
            continue
        lr_matched += 1
        lr_extra.append({"n": nm, "line": "輕鐵", "kind": "lr", "lat": c[1], "lon": c[2]})
    rail.extend(lr_extra)
    return {
        "rail": rail,
        "stats": {
            "mtrOfficialStations": len(station_lines),
            "mtrWithCoords": matched,
            "mtrMissingCoords": [n for n in station_lines if not coords.get(n)],
            "lightRailOfficialStops": len(lr_names),
            "lightRailExtraWithCoords": lr_matched,
            "railEntries": len(rail),
        },
    }


def make_builder(routes, stops, stop_routes, rail):
    rails = sorted(rail, key=lambda r: r["n"])

    def nearest_rail(lat, lng, k=2, maxd=8000):
        cand = sorted(((hav(lat, lng, r["lat"], r["lon"]), r) for r in rails), key=lambda x: x[0])
        out = []
        for d, r in cand:
            if d > maxd:
                break
            out.append({"n": r["n"], "line": r["line"], "d": int(round(d))})
            if len(out) >= k:
                break
        return out

    def nearest_stops(lat, lng, k=3, maxd=3000):
        cand = []
        for s in stops:
            d = hav(lat, lng, s["lat"], s["lon"])
            if d <= maxd:
                cand.append((d, s))
        cand.sort(key=lambda x: x[0])
        picked = []
        for d, s in cand:
            dup = False
            for p, _pd in picked:
                if p["name"] == s["name"] and hav(s["lat"], s["lon"], p["lat"], p["lon"]) < 120:
                    dup = True
                    break
            if dup:
                continue
            picked.append((s, d))
            if len(picked) >= k:
                break
        if not picked:
            d, s = min(((hav(lat, lng, s["lat"], s["lon"]), s) for s in stops), key=lambda x: x[0])
            if d <= 15000:
                picked = [(s, d)]
        out = []
        for s, d in picked:
            groups = stop_route_groups(s["sid"], routes, stop_routes)
            if not groups:
                continue
            out.append({"n": s["name"], "road": s["road"], "d": int(round(d)), "routes": groups})
        return out

    def build_tr(lat, lng):
        tr = {"rail": nearest_rail(lat, lng), "stops": nearest_stops(lat, lng)}
        if not tr["rail"] and not tr["stops"]:
            return None
        return tr

    return build_tr


def main():
    built_at = datetime.now(TZ).isoformat(timespec="seconds")
    routes, stops, stop_routes, n_rows = load_gtfs()
    rail_info = load_rail()
    build_tr = make_builder(routes, stops, stop_routes, rail_info["rail"])
    print("GTFS: routes=%d stops_with_routes=%d stop_times=%d | rail entries=%d %s" % (
        len(routes), len(stops), n_rows, len(rail_info["rail"]), rail_info["stats"]))

    # --- spots ---
    sp_path = os.path.join(DATA, "spots.json")
    spots = json.load(open(sp_path, encoding="utf-8"))
    n_sp = 0
    for s in spots:
        tr = build_tr(s["lat"], s["lng"])
        if tr:
            s["tr"] = tr
            n_sp += 1
        else:
            s.pop("tr", None)
    with open(sp_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(spots, fh, ensure_ascii=False, separators=(",", ":"))
    print("updated spots.json with transit:", n_sp, "/", len(spots), "bytes", "{:,}".format(os.path.getsize(sp_path)))

    # --- country parks / special areas ---
    cp_path = os.path.join(DATA, "countryparks.json")
    cp = json.load(open(cp_path, encoding="utf-8"))
    n_cp = 0
    for it in cp["items"]:
        if it.get("la") is None or it.get("ln") is None:
            it.pop("tr", None)
            continue
        tr = build_tr(it["la"], it["ln"])
        if tr:
            it["tr"] = tr
            n_cp += 1
        else:
            it.pop("tr", None)
    with open(cp_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cp, fh, ensure_ascii=False, separators=(",", ":"))
    print("updated countryparks.json with transit:", n_cp, "/", len(cp["items"]), "bytes", "{:,}".format(os.path.getsize(cp_path)))

    # --- trails (起點) ---
    tr_path = os.path.join(DATA, "trails.json")
    trs = json.load(open(tr_path, encoding="utf-8"))
    n_tr = 0
    for t in trs["items"]:
        tr = build_tr(t["la"], t["ln"])
        if tr:
            t["tr"] = tr
            n_tr += 1
        else:
            t.pop("tr", None)
    with open(tr_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(trs, fh, ensure_ascii=False, separators=(",", ":"))
    print("updated trails.json with transit:", n_tr, "/", len(trs["items"]), "bytes", "{:,}".format(os.path.getsize(tr_path)))

    # --- meta ---
    meta_path = os.path.join(DATA, "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    meta["transit"] = {
        "builtAt": built_at,
        "gtfs": {
            "routes": len(routes), "stopsWithRoutes": len(stops), "stopTimesRows": n_rows,
            "agencies": sorted(set(r["agency"] for r in routes.values())),
            "excludedAgencies": ["XB"],
        },
        "rail": rail_info["stats"],
        "coverage": {"spots": n_sp, "countryParks": n_cp, "trails": n_tr},
        "notes": [
            "巴士／小巴／渡輪／電車／山頂纜車：運輸署「公共運輸服務班次資料」GTFS（建置時快照）；只列 entity 3 公里內最近 3 個站（如 3 公里內冇站就最近 1 個、≤15 公里）；每站每個營運商最多 10 條路線、最多 5 個營運商；唔包過境巴士（XB）、紅色小巴、的士。",
            "鐵路：重鐵 97 個官方站＋輕鐵 68 個官方站；站名／線路名用港鐵官方 mtr_lines_and_stations.csv／light_rail_routes_and_stops.csv，站座標用 OpenStreetMap（© OpenStreetMap contributors）；只列 entity 8 公里內最近 2 個站（重鐵／輕鐵一齊排）。",
            "全部距離係直線，唔係步行或行車路線；資料係建置時快照，冇實時班次／ETA；出發前請查官方 App。",
            "郊野公園用官方代表點計（公園範圍大，唔代表出入口）；去玩點用地點座標；行山路線用幾何第一點（起點附近）。",
        ],
    }
    have = {x["id"] for x in meta.get("sources", [])}
    new_sources = [
        {"id": "td-gtfs-pt", "name": "運輸署 公共運輸服務班次資料（GTFS：專營巴士、專線小巴、渡輪、電車、山頂纜車；建置時快照）", "url": "https://static.data.gov.hk/td/pt-headway-tc/agency.txt", "licence": "data.gov.hk 開放數據條款"},
        {"id": "mtr-lines-stations", "name": "港鐵 重鐵線路及車站／輕鐵路線及車站（官方）", "url": "https://opendata.mtr.com.hk/data/mtr_lines_and_stations.csv", "licence": "港鐵開放數據條款"},
        {"id": "osm-mtr-stations", "name": "OpenStreetMap 港鐵／輕鐵車站座標（© OpenStreetMap contributors）", "url": "https://www.openstreetmap.org/copyright", "licence": "ODbL"},
    ]
    for s in new_sources:
        if s["id"] not in have:
            meta.setdefault("sources", []).append(s)
    with open(meta_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(meta, fh, ensure_ascii=False, separators=(",", ":"))
    print("updated meta.json transit section")

    # --- samples ---
    for name in ("三椏涌營地", "大帽山郊野公園"):
        s = next((x for x in spots if x["n"] == name), None)
        if s:
            print("sample spot", name, json.dumps(s.get("tr"), ensure_ascii=False)[:360])
    it = next((x for x in cp["items"] if x["n"] == "大帽山郊野公園"), None)
    if it:
        print("sample park 大帽山郊野公園", json.dumps(it.get("tr"), ensure_ascii=False)[:360])
    t = next((x for x in trs["items"] if x["n"].startswith("麥理浩徑") and x.get("sec") == "1"), None)
    if t:
        print("sample trail", t["id"], t["n"], "sec", t.get("sec"), json.dumps(t.get("tr"), ensure_ascii=False)[:360])


if __name__ == "__main__":
    main()
