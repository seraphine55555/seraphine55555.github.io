# -*- coding: utf-8 -*-
"""下載「車遊香港」所有原始資料到 tools/_raw/（可重跑，覆寫）。

用法：python tools/fetch_sources.py
需要的話先經本機政策代理；所有來源都係公開開放數據／OSM。
"""
import json
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw")
os.makedirs(RAW, exist_ok=True)

FILES = {
    "AFCD_Campsite.csv": "https://www.afcd.gov.hk/data/AFCD_Campsite.csv",
    "AFCD_Barbecue_Site.csv": "https://www.afcd.gov.hk/data/AFCD_Barbecue_Site.csv",
    "AFCD_Toilet.csv": "https://www.afcd.gov.hk/data/AFCD_Toilet.csv",
    "cp_shelter_tc.csv": "https://www.afcd.gov.hk/data/cp_shelter_tc.csv",
    "AFCD_Visitor_Centre_tc.csv": "https://www.afcd.gov.hk/data/AFCD_Visitor_Centre_tc.csv",
    "lcsd_bbqs.json": "https://www.lcsd.gov.hk/datagovhk/facility/facility-bbqs.json",
    "lcsd_beaches.json": "https://www.lcsd.gov.hk/datagovhk/facility/facility-beaches.json",
    "td_carpark_basic.json": "https://resource.data.one.gov.hk/td/carpark/basic_info_all.json",
    "hksar_18_district_boundary.json": "https://www.had.gov.hk/psi/hong-kong-administrative-boundaries/hksar_18_district_boundary.json",
    # 泊車資料（tools/build_parking.py 用）
    "dpo_info_zh.json": "https://api.data.gov.hk/v1/carpark-info-vacancy?data=info&lang=zh_TW",
    "gpa_carparks_tc.json": "https://www.gpa.gov.hk/doc/psi/ds/psi-t-cp_TC.json",
# Fortune Malls 官方交通頁（商場官網泊車資料；build_curated.py 用）
**{f"fortune_mall_{pid}.html": f"https://www.fortunemalls.com.hk/tc/transportation/{pid}" for pid in (3, 4, 5, 7, 8, 11, 12, 14, 16, 18, 19)},
    "td_parkingspaces.csv": "https://resource.data.one.gov.hk/td/psiparkingspaces/spaceinfo/parkingspaces.csv",
    "td_nm_parkingspace.csv": "https://data.nmospiot.gov.hk/api/pvds/Download/parkingspace",
    "td_nm_occupancystatus.csv": "https://data.nmospiot.gov.hk/api/pvds/Download/occupancystatus",
    # 郊野公園資料（tools/build_countryparks.py 用）
    "afcd_the_facts_tc.html": "https://www.afcd.gov.hk/tc_chi/country/cou_lea/the_facts.html",
    "afcd_the_facts_en.html": "https://www.afcd.gov.hk/english/country/cou_lea/the_facts.html",
    "afcd_country_parks_points.geojson": "https://portal.csdi.gov.hk/csdi-webpage/file-api?dataset_id=afcd_rcd_1635129924112_81508&format=geojson&layer_name=CTRY_PARK",
    "afcd_attractions.geojson": "https://portal.csdi.gov.hk/csdi-webpage/file-api?dataset_id=afcd_rcd_1728896853370_57183&format=geojson&layer_name=Attractions_in_Country_Parks",
    "afcd_hiking_trails.geojson": "https://portal.csdi.gov.hk/csdi-webpage/file-api?dataset_id=afcd_rcd_1665568199103_4360&format=geojson&layer_name=HikingTrails_HikingTrails_Ext_GDB",
    "afcd_closed_trails.geojson": "https://portal.csdi.gov.hk/csdi-webpage/file-api?dataset_id=afcd_rcd_1742550096880_1424&format=geojson&layer_name=CPISDBOCLOSED_TRAIL_IN_CP_GDB",
    "afcd_closed_facilities.geojson": "https://portal.csdi.gov.hk/csdi-webpage/file-api?dataset_id=afcd_rcd_1728897009646_22480&format=geojson&layer_name=CPISDBOCLOSED_FACILITY_IN_CP_GDB",
    "afcd_viewing_points_tc.csv": "https://www.afcd.gov.hk/data/Viewing_Point_TC.csv",
    "afcd_refreshment_kiosk_tc.csv": "https://www.afcd.gov.hk/data/Refreshment_Kiosk_TC.csv",
    "afcd_morning_walker_garden.csv": "https://www.afcd.gov.hk/data/AFCD_Morning_Walker_Garden.csv",
    "afcd_water_dispenser_tc.csv": "https://www.afcd.gov.hk/data/cp_water_dispenser_tc.csv",
    "afcd_tree_walks_tc.csv": "https://www.afcd.gov.hk/data/tree_walks_tc.csv",
    "afcd_mountain_bike_trail_tc.csv": "https://www.afcd.gov.hk/data/Mountain_Bike_Trail_TC.csv",
    "AFCD_Distance_Post.csv": "https://www.afcd.gov.hk/data/AFCD_Distance_Post.csv",
    # 公共交通資料（tools/build_transit.py 用）
    "gtfs_agency.txt": "https://static.data.gov.hk/td/pt-headway-tc/agency.txt",
    "gtfs_stops.txt": "https://static.data.gov.hk/td/pt-headway-tc/stops.txt",
    "gtfs_routes.txt": "https://static.data.gov.hk/td/pt-headway-tc/routes.txt",
    "gtfs_trips.txt": "https://static.data.gov.hk/td/pt-headway-tc/trips.txt",
    "gtfs_stop_times.txt": "https://static.data.gov.hk/td/pt-headway-tc/stop_times.txt",
    "mtr_lines_and_stations.csv": "https://opendata.mtr.com.hk/data/mtr_lines_and_stations.csv",
    "light_rail_routes_and_stops.csv": "https://opendata.mtr.com.hk/data/light_rail_routes_and_stops.csv",
    # 運輸署單車資訊—全港單車徑主線（build_cycletracks.py 用）
    "CYCTRACK.kmz": "https://www.td.gov.hk/datagovhk_tis/cycling-information/CYCTRACK.kmz",
}

OVERPASS = "https://overpass-api.de/api/interpreter"
OVERPASS_QUERY = """[out:json][timeout:90];
(
  nwr["leisure"="fishing"](22.10,113.78,22.60,114.50);
  nwr["amenity"="parking"](22.10,113.78,22.60,114.50);
);
out center tags;"""

# 郊野公園界線：25 個郊野公園 + 10 個有 OSM 界線嘅特別地區（其餘 12 個特別地區 OSM 冇界線）
# 注意 Overpass 多個 id 要寫 rel(id:...)，唔可以 rel(id1,id2,...)（會被當 bbox 參數）
CP_OVERPASS_QUERY = """[out:json][timeout:240];
area["ISO3166-1"="HK"]->.hk;
(
  rel["boundary"="national_park"]["operator"~"漁農自然護理署|Agriculture, Fisheries"](area.hk);
  rel(id:7935215,7927937,7927983,7932816,7935169,7935170,8365243,8379875,9162426,9645284,2672497);
);
out geom;"""


def get(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "cartrip-hk/0.1 (personal project; data build)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def main():
    for fn, url in FILES.items():
        try:
            b = get(url)
            open(os.path.join(RAW, fn), "wb").write(b)
            print(f"OK {fn} {len(b):,} bytes")
        except Exception as e:
            print(f"FAIL {fn}: {e}")
    try:
        body = urllib.parse.urlencode({"data": OVERPASS_QUERY}).encode()
        req = urllib.request.Request(OVERPASS, data=body, headers={
            "User-Agent": "cartrip-hk/0.1 (personal project; data build)",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        with urllib.request.urlopen(req, timeout=180) as r:
            b = r.read()
        j = json.loads(b)
        open(os.path.join(RAW, "overpass_fishing_parking.json"), "wb").write(b)
        print(f"OK overpass {len(b):,} bytes, {len(j.get('elements', []))} elements")
    except Exception as e:
        print(f"FAIL overpass: {e}")
    try:
        body = urllib.parse.urlencode({"data": CP_OVERPASS_QUERY}).encode()
        req = urllib.request.Request(OVERPASS, data=body, headers={
            "User-Agent": "cartrip-hk/0.1 (personal project; data build)",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        with urllib.request.urlopen(req, timeout=300) as r:
            b = r.read()
        j = json.loads(b)
        open(os.path.join(RAW, "overpass_countryparks_geom.json"), "wb").write(b)
        print(f"OK overpass country parks {len(b):,} bytes, {len(j.get('elements', []))} relations")
    except Exception as e:
        print(f"FAIL overpass country parks: {e}")
    try:
        # 港鐵／輕鐵站座標（subway + train + light_rail；重鐵站座標用 OSM，路線名照港鐵官方 CSV）
        q = ('[out:json][timeout:120];area["ISO3166-1"="HK"]->.hk;'
             'nwr["station"~"subway|train|light_rail"](area.hk);out center tags;')
        body = urllib.parse.urlencode({"data": q}).encode()
        req = urllib.request.Request(OVERPASS, data=body, headers={
            "User-Agent": "cartrip-hk/0.1 (personal project; data build)",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        with urllib.request.urlopen(req, timeout=240) as r:
            b = r.read()
        j = json.loads(b)
        open(os.path.join(RAW, "overpass_mtr_stations.json"), "wb").write(b)
        print(f"OK overpass rail stations {len(b):,} bytes, {len(j.get('elements', []))} elements")
    except Exception as e:
        print(f"FAIL overpass rail stations: {e}")


if __name__ == "__main__":
    main()
