"""運輸署「單車資訊 — Cycle Tracks」KMZ → data/cycletracks.json。

來源：https://www.td.gov.hk/datagovhk_tis/cycling-information/CYCTRACK.kmz
（data.gov.hk hk-td-tis_20-cycling-information；官方資料、非即時）。
只處理主線 Cycle Tracks 圖層；單車橋／隧道／斜路（CYCRAMP）同單車泊位（CYCPARKSPACE）係另外圖層。
"""
import collections
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.abspath(r"hub\cartrip")
RAW = os.path.join(ROOT, "tools", "_raw")
DATA = os.path.join(ROOT, "data")
KML_NS = {"k": "http://www.opengis.net/kml/2.2"}


def load_kml():
    kmz = os.path.join(RAW, "CYCTRACK.kmz")
    kml_path = os.path.join(RAW, "CYCTRACK.kml")
    if os.path.exists(kmz):
        with zipfile.ZipFile(kmz) as z:
            for n in z.namelist():
                if n.lower().endswith(".kml"):
                    kml = z.read(n).decode("utf-8", errors="replace")
                    break
            else:
                raise SystemExit("CYCTRACK.kmz 內冇 KML")
    elif os.path.exists(kml_path):
        kml = open(kml_path, encoding="utf-8", errors="replace").read()
    else:
        raise SystemExit("缺少 tools/_raw/CYCTRACK.kmz；先跑 fetch_sources.py")
    return ET.fromstring(kml)


def pip(x, y, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def load_districts():
    bm = json.load(open(os.path.join(DATA, "basemap.json"), encoding="utf-8"))
    polys = []
    for f in bm["features"]:
        ring = f["geometry"]["coordinates"][0]
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        polys.append((f["properties"]["zh"], ring, (sum(xs) / len(xs), sum(ys) / len(ys))))
    return polys


def district_for(lat, lng, polys):
    for name, ring, _ in polys:
        if pip(lng, lat, ring):
            return name
    # 少數海岸／界線外點：用最近區中心，唔好靜靜留空。
    return min(polys, key=lambda q: (q[2][0] - lng) ** 2 + (q[2][1] - lat) ** 2)[0]


def main():
    root = load_kml()
    polys = load_districts()
    items = []
    total_len = 0.0
    total_points = 0
    for pm in root.findall(".//k:Placemark", KML_NS):
        sd = {x.attrib.get("name"): x.text for x in pm.findall(".//k:SimpleData", KML_NS)}
        coords = pm.findtext(".//k:LineString/k:coordinates", default="", namespaces=KML_NS).split()
        pts = []
        for c in coords:
            parts = c.split(",")
            try:
                lng, lat = float(parts[0]), float(parts[1])
            except (ValueError, IndexError):
                continue
            if 22.1 <= lat <= 22.6 and 113.75 <= lng <= 114.5:
                pts.append([round(lat, 6), round(lng, 6)])
        if len(pts) < 2:
            continue
        try:
            oid = int(sd.get("OBJECTID") or 0)
        except ValueError:
            oid = 0
        seg_len = float(sd.get("SHAPE_Length") or 0)
        mid = pts[len(pts) // 2]
        d = district_for(mid[0], mid[1], polys)
        items.append({
            "id": f"ct|{oid}",
            "o": oid,
            "d": d,
            "len": round(seg_len, 1),
            "l": pts,
        })
        total_len += seg_len
        total_points += len(pts)
    items.sort(key=lambda x: x["o"])
    assert len(items) == 1607, len(items)
    dstat = collections.defaultdict(lambda: {"n": 0, "km": 0.0})
    for it in items:
        dstat[it["d"]]["n"] += 1
        dstat[it["d"]]["km"] += it["len"] / 1000.0
    district_stats = [
        {"d": d, "n": v["n"], "km": round(v["km"], 2)}
        for d, v in sorted(dstat.items(), key=lambda kv: (-kv[1]["km"], kv[0]))
    ]
    built = datetime.now().astimezone().isoformat(timespec="seconds")
    source_meta = {}
    mpath = os.path.join(RAW, "CYCTRACK.meta.json")
    if os.path.exists(mpath):
        source_meta = json.load(open(mpath, encoding="utf-8"))
    doc = {
        "builtAt": built,
        "source": "運輸署「單車資訊」— Cycle Tracks（全港單車徑主線）",
        "sourceUrl": "https://www.td.gov.hk/datagovhk_tis/cycling-information/CYCTRACK.kmz",
        "datasetPage": "https://data.gov.hk/tc-data/dataset/hk-td-tis_20-cycling-information",
        "license": "data.gov.hk 開放數據條款",
        "sourceLastModified": source_meta.get("lastModified", ""),
        "sourceFetchedAt": source_meta.get("fetchedAt", ""),
        "counts": {"segments": len(items), "points": total_points, "totalLengthM": round(total_len, 1), "districts": len(district_stats)},
        "districtStats": district_stats,
        "notes": [
            "1,607 段單車徑主線，幾何取自運輸署 CYCTRACK.kmz（WGS84）；總長度按官方 SHAPE_Length 加總，約 210.9 公里。",
            "官方圖層冇路線名，只有 OBJECTID／OWNER／SHAPE_Length；App 以「單車徑段 #OBJECTID」顯示，地區按線段中點同 18 區界判定（約數）。",
            "只包括 Cycle Tracks 主線；單車橋／隧道／斜路（CYCRAMP）同公眾單車泊位（CYCPARKSPACE）係其他圖層，未包含。",
            "建置時快照，非即時；實際路面、封閉或維修以運輸署／現場為準。",
        ],
        "items": items,
    }
    out = os.path.join(DATA, "cycletracks.json")
    json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("wrote", len(items), "segments", total_points, "points", round(total_len), "m", "bytes", os.path.getsize(out), "districts", len(district_stats))
    # meta
    mp = os.path.join(DATA, "meta.json")
    meta = json.load(open(mp, encoding="utf-8"))
    meta["cycleTracks"] = {
        "builtAt": built,
        "source": "運輸署「單車資訊」— Cycle Tracks",
        "sourceUrl": doc["sourceUrl"],
        "datasetPage": doc["datasetPage"],
        "sourceLastModified": doc["sourceLastModified"],
        "sourceFetchedAt": doc["sourceFetchedAt"],
        "counts": doc["counts"],
        "districtStats": district_stats,
        "notes": doc["notes"],
    }
    srcs = meta.setdefault("sources", [])
    if not any(s.get("id") == "td-cycling-information" for s in srcs):
        srcs.append({
            "id": "td-cycling-information",
            "name": "運輸署—單車資訊（單車徑／單車泊位／單車橋隧道斜路）",
            "url": doc["datasetPage"],
            "licence": "data.gov.hk 開放數據條款",
        })
    json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("meta cycleTracks updated")


if __name__ == "__main__":
    main()
