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
    "td_parkingspaces.csv": "https://resource.data.one.gov.hk/td/psiparkingspaces/spaceinfo/parkingspaces.csv",
    "td_nm_parkingspace.csv": "https://data.nmospiot.gov.hk/api/pvds/Download/parkingspace",
    "td_nm_occupancystatus.csv": "https://data.nmospiot.gov.hk/api/pvds/Download/occupancystatus",
}

OVERPASS = "https://overpass-api.de/api/interpreter"
OVERPASS_QUERY = """[out:json][timeout:90];
(
  nwr["leisure"="fishing"](22.10,113.78,22.60,114.50);
  nwr["amenity"="parking"](22.10,113.78,22.60,114.50);
);
out center tags;"""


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


if __name__ == "__main__":
    main()
