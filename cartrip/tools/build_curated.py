# -*- coding: utf-8 -*-
"""車遊香港 — 商場官網泊車資料（curated static）build。

跑法（要在 build_parking.py 之後跑，因為會讀寫 data/carparks.json 同更新 data/meta.json）：
    C:\\Users\\Administrator\\.dsh\\tools\\playwright-venv\\Scripts\\python.exe tools\\build_curated.py

輸入：
    tools/_raw/fortune_mall_{pid}.html   Fortune Malls 官方交通頁（fortunemalls.com.hk/tc/transportation/{pid}）
    tools/curated/mall_facts.json        其他商場官方泊車頁嘅建置時事實欄位（人手核對）
輸出：
    data/carparks.json   加入 src=curated 商場停車場（另會移除同名、350 米內嘅 OSM 重複場）
    data/meta.json       counts.curatedKept / curated 段 / 來源

設計：
  - 只列商場官網公開嘅泊車收費、地址、電話，明確標示「官網資料（建置時）」、冇即時空位。
  - 官網頁面唔提供開放時間，唔會自己作。
  - Fortune Malls 11 個商場由官網頁解析；其他商場（ifc、海港城、又一城、朗豪坊、太古城中心、
    荃新天地、K11 MUSEA、K11 Art Mall、The ONE、太古廣場、時代廣場）由 mall_facts.json 人手整理，
    每筆保留官方 URL 及資料日期；HK泊車優惠只用作索引／第三方比較連結，唔複製其內容。
"""
import html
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
DISTRICT_ZH = ["中西區", "灣仔區", "東區", "南區", "油尖旺區", "深水埗區", "九龍城區", "黃大仙區", "觀塘區",
               "荃灣區", "屯門區", "元朗區", "北區", "大埔區", "沙田區", "西貢區", "離島區", "葵青區"]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# pid 對應 Fortune Malls 官方交通頁；n＝app 顯示名；mall＝商場名；alias＝舊名／別名；kw＝搜尋關鍵字
MALLS = [
    {"pid": 7, "n": "+WOO 嘉湖停車場", "mall": "+WOO 嘉湖", "d": "元朗區",
     "alias": "嘉湖銀座／置富嘉湖／+WOO嘉湖（Kingswood Ginza／Fortune Kingswood／+WOO Kingswood）",
     "kw": "嘉湖銀座 置富嘉湖 +WOO嘉湖 Kingswood Ginza Fortune Kingswood 天水圍", "match": ["+WOO", "嘉湖"]},
    {"pid": 4, "n": "置富第一城停車場", "mall": "置富第一城", "d": "沙田區",
     "alias": "置富第一城（Fortune City One）", "kw": "置富第一城 Fortune City One 沙田 第一城", "match": ["置富第一城"]},
    {"pid": 3, "n": "馬鞍山廣場停車場", "mall": "馬鞍山廣場", "d": "沙田區",
     "alias": "馬鞍山廣場（Ma On Shan Plaza）", "kw": "馬鞍山廣場 Ma On Shan Plaza 馬鞍山 沙田", "match": ["馬鞍山廣場"]},
    {"pid": 8, "n": "都會駅停車場", "mall": "都會駅", "d": "西貢區",
     "alias": "都會駅（Metro Town）", "kw": "都會駅 Metro Town 將軍澳 調景嶺", "match": ["都會駅"]},
    {"pid": 5, "n": "置富都會停車場", "mall": "置富都會", "d": "九龍城區",
     "alias": "置富都會（Fortune Metropolis）", "kw": "置富都會 Fortune Metropolis 紅磡", "match": ["置富都會"]},
    {"pid": 12, "n": "麗港城商場停車場", "mall": "麗港城商場", "d": "觀塘區",
     "alias": "麗港城商場／麗港城（Laguna City）", "kw": "麗港城商場 麗港城 Laguna City 藍田 觀塘", "match": ["麗港城"]},
    {"pid": 14, "n": "麗城薈停車場", "mall": "麗城薈", "d": "荃灣區",
     "alias": "麗城薈／麗城花園（Belvedere Square）", "kw": "麗城薈 麗城花園 Belvedere Square 荃灣", "match": ["麗城薈"]},
    {"pid": 18, "n": "華都大道停車場", "mall": "華都大道", "d": "屯門區",
     "alias": "華都大道／華都花園（Waldorf Avenue）", "kw": "華都大道 華都花園 Waldorf Avenue 屯門", "match": ["華都大道"]},
    {"pid": 19, "n": "映灣薈停車場", "mall": "映灣薈", "d": "離島區",
     "alias": "映灣薈／映灣園（Caribbean Square）", "kw": "映灣薈 映灣園 Caribbean Square 東涌 離島", "match": ["映灣薈"]},
    {"pid": 11, "n": "銀禧薈停車場", "mall": "銀禧薈", "d": "沙田區",
     "alias": "銀禧薈／銀禧花園（Jubilee Square）", "kw": "銀禧薈 銀禧花園 Jubilee Square 火炭 沙田", "match": ["銀禧薈"]},
    {"pid": 16, "n": "荃薈停車場", "mall": "荃薈", "d": "荃灣區",
     "alias": "荃薈（Tsuen Wan）", "kw": "荃薈 荃灣", "match": ["荃薈"]},
]

SKIP_NAMES = {"微信官方帳號"}


def read_text(fn):
    b = open(os.path.join(RAW, fn), "rb").read()
    for enc in ("utf-8-sig", "utf-8", "big5hkscs", "cp950"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    raise RuntimeError("cannot decode " + fn)


def text_lines(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>", "\n", h)
    h = re.sub(r"(?i)</(p|div|li|tr|h\d)>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    lines = []
    for x in t.split("\n"):
        x = re.sub(r"[ \t\u00a0]+", " ", x).replace("\ufeff", "").strip()
        if x:
            lines.append(x)
    return lines


def parse_page(pid):
    h = read_text(f"fortune_mall_{pid}.html")
    m = re.search(r"!2d(-?\d+\.\d+)!3d(-?\d+\.\d+)", h)
    if not m:
        raise AssertionError(f"pid {pid}: 找不到 Google Maps 座標")
    lon, lat = float(m.group(1)), float(m.group(2))
    lines = text_lines(h)
    k = next((i for i, x in enumerate(lines) if "泊車資訊" in x), None)
    if k is None:
        raise AssertionError(f"pid {pid}: 找不到泊車資訊")
    seg = lines[k:k + 40]
    end = next((i for i, x in enumerate(seg) if x.startswith("微信官方帳號")), len(seg))
    seg = seg[:end]
    addr = next((re.sub(r"^地址\s*[：:]\s*", "", x) for x in seg if x.startswith("地址")), "")
    phone = next((re.sub(r"^電話\s*[：:]\s*", "", x) for x in seg if x.startswith("電話")), "")
    fees = []
    for x in seg[1:]:
        if x.startswith("地址") or x.startswith("電話"):
            continue
        if re.match(r"^[-—–]+$", x):
            continue
        if x in SKIP_NAMES:
            continue
        x = re.sub(r"\s+", " ", x).strip()
        if x:
            fees.append(x)
    if not (addr and phone and fees):
        raise AssertionError(f"pid {pid}: 泊車資料不完整 addr={addr!r} phone={phone!r} fees={fees!r}")
    return {"lat": round(lat, 6), "lon": round(lon, 6), "addr": addr, "phone": phone, "fees": fees}


def hav(a, b, c, d):
    R = 6371000.0
    r = math.pi / 180.0
    p1, p2 = a * r, c * r
    dp, dl = (c - a) * r, (d - b) * r
    x = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(x)))


def main():
    cps_path = os.path.join(DATA, "carparks.json")
    cps = json.load(open(cps_path, encoding="utf-8"))
    assert not any(c.get("src") == "curated" for c in cps), "carparks.json 已有 curated，請先重跑 build_parking.py"
    built = datetime.now(timezone(timedelta(hours=8)))
    today = built.strftime("%Y-%m-%d")
    fortune = []
    replaced = []
    for mall in MALLS:
        parsed = parse_page(mall["pid"])
        # 取代同名／同商場、350 米內嘅 OSM 重複（例如麗港城商場停車場 OSM 點）
        rem = []
        keep = []
        for c in cps:
            nm = (c.get("n") or "") + " " + (c.get("ne") or "")
            close = c.get("la") is not None and hav(parsed["lat"], parsed["lon"], float(c["la"]), float(c["ln"])) <= 350
            if c.get("src") in ("official", "osm") and close and any(tok.lower() in nm.lower() for tok in mall["match"]):
                rem.append(c.get("n"))
                replaced.append({"name": c.get("n") or "", "src": c.get("src"), "id": c.get("id")})
            else:
                keep.append(c)
        cps = keep
        if rem:
            print(f"  取代重複：{mall['n']} ← 移除 {rem}")
        obj = {
            "id": f"curated|fortune_{mall['pid']}", "src": "curated", "mc": "fortune",
            "n": mall["n"], "mall": mall["mall"], "alias": mall["alias"], "kw": mall["kw"],
            "a": parsed["addr"], "la": parsed["lat"], "ln": parsed["lon"], "d": mall["d"],
            "fees": parsed["fees"], "ph": parsed["phone"],
            "web": f"https://www.fortunemalls.com.hk/tc/transportation/{mall['pid']}",
            "checkedAt": today,
        }
        fortune.append(obj)

    # 其他商場官網資料（tools/curated/mall_facts.json）；只取代 350 米內嘅同名 OSM 重複點
    facts_path = os.path.join(HERE, "curated", "mall_facts.json")
    facts = json.load(open(facts_path, encoding="utf-8"))
    other = []
    for f in facts.get("malls", []):
        for key in ("id", "n", "mall", "alias", "kw", "d", "a", "fees", "web"):
            assert f.get(key), f"mall_facts 缺 {key}: {f.get('id')}"
        assert 22.10 <= float(f["la"]) <= 22.60 and 113.75 <= float(f["ln"]) <= 114.50, ("fact out of HK", f.get("n"))
        assert f["d"] in DISTRICT_ZH, ("fact bad district", f.get("n"), f.get("d"))
        rem = []
        keep = []
        for c in cps:
            nm = (c.get("n") or "") + " " + (c.get("ne") or "")
            close = c.get("la") is not None and hav(float(f["la"]), float(f["ln"]), float(c["la"]), float(c["ln"])) <= 350
            if c.get("src") == "osm" and close and any(tok.lower() in nm.lower() for tok in f.get("match", [])):
                rem.append(c.get("n"))
                replaced.append({"name": c.get("n") or "", "src": c.get("src"), "id": c.get("id")})
            else:
                keep.append(c)
        cps = keep
        if rem:
            print(f"  取代重複：{f['n']} ← 移除 {rem}")
        obj = {k: v for k, v in f.items() if k != "match"}
        obj["src"] = "curated"
        obj["mc"] = f.get("mc") or "official"
        obj["checkedAt"] = facts.get("checkedAt") or today
        other.append(obj)
        print(f"  加入官網場：{obj['n']} | {obj['a']} | {len(obj.get('fees') or [])} fee lines | {len(obj.get('offers') or [])} offer lines")

    curated = fortune + other
    assert len({c["id"] for c in curated}) == len(curated), "duplicate curated ids"
    cps.extend(curated)

    # 第三批：官網索引（只場名、官方頁連結、第三方比較連結；冇收費／優惠內容）
    # v0.4.5：讀 upgrade_facts.json，將部分索引場升級做完整官網資料（保留原 index id）
    index_path = os.path.join(HERE, "curated", "hkfp_index_entries.json")
    index_entries = json.load(open(index_path, encoding="utf-8"))
    for o in index_entries:
        for key in ("id", "n", "d", "web", "hkfp", "la", "ln"):
            assert o.get(key), f"hkfp_index_entries 缺 {key}: {o.get('id')}"
        assert o["id"].startswith("index|hkfp_") and o["src"] == "index", o.get("id")
        assert o["d"] in DISTRICT_ZH, ("index bad district", o.get("n"), o.get("d"))
        assert 22.10 <= float(o["la"]) <= 22.60 and 113.75 <= float(o["ln"]) <= 114.50, ("index out of HK", o.get("n"))
        assert str(o["hkfp"]).startswith("https://hkfreeparking.com/parking/"), o.get("hkfp")
        assert not o.get("fees") and not o.get("offers"), f"index entry must not carry fees/offers: {o.get('id')}"
    third_dom = ("parkhaus.hk", "parkbin.hk", "parkshopguide.weebly.com", "zh.wikipedia.org",
                 "carparkhero.com", "lhkexpress.com", "facebook.com", "instagram.com", "hkfreeparking.com", "google.com")
    for o in index_entries:
        is_third = any(dom in o["web"] for dom in third_dom)
        assert bool(o.get("third")) == is_third, ("index third flag / source mismatch", o.get("id"), o.get("web"), o.get("third"))
    # 第四批（v0.4.5）：將部分官網索引場升級做完整官網資料（時租＋泊車優惠＋地址／電話）
    # v0.4.6：再升級 33 場（cached official text pages）；官網冇列嘅欄位照實留空
    upgraded = []
    for upgrade_name in ("upgrade_facts.json", "upgrade_facts_b2.json", "upgrade_facts_b3.json", "upgrade_facts_user.json"):
        upgrade_doc = json.load(open(os.path.join(HERE, "curated", upgrade_name), encoding="utf-8"))
        for f in upgrade_doc.get("malls", []):
            for key in ("id", "n", "mall", "alias", "kw", "d", "fees", "offers", "web", "hkfp", "la", "ln"):
                assert f.get(key) is not None, f"{upgrade_name} 缺 {key}: {f.get('id')}"
            assert f["id"].startswith("index|hkfp_"), ("upgrade id must keep original index id", f.get("id"))
            assert f["d"] in DISTRICT_ZH, ("upgrade bad district", f.get("n"), f.get("d"))
            assert 22.10 <= float(f["la"]) <= 22.60 and 113.75 <= float(f["ln"]) <= 114.50, ("upgrade out of HK", f.get("n"))
            assert str(f["hkfp"]).startswith("https://hkfreeparking.com/parking/"), f.get("hkfp")
            assert isinstance(f["fees"], list) and isinstance(f["offers"], list), f.get("id")
            assert f["fees"] or f["offers"], ("upgrade needs fees or offers", f.get("id"))
            assert not any(dom in f["web"] for dom in third_dom), f.get("web")
            obj = {k: v for k, v in f.items()}
            obj["src"] = "curated"
            obj["mc"] = f.get("mc") or "official2"
            obj["checkedAt"] = f.get("checkedAt") or upgrade_doc.get("checkedAt") or today
            upgraded.append(obj)
    third_index = [o for o in index_entries if o.get("third")]
    assert len({u["id"] for u in upgraded}) == len(upgraded), "duplicate upgrade ids"
    index_ids = {o["id"] for o in index_entries}
    assert {u["id"] for u in upgraded} <= index_ids, "upgrade id not found in hkfp_index_entries"
    index_entries = [o for o in index_entries if o["id"] not in {u["id"] for u in upgraded}]
    third_index = [o for o in index_entries if o.get("third")]
    # v0.4.7：為剩餘部分官網索引加入 OpenStreetMap（ODbL）社群 tag；唔升級做官網資料
    comm_path = os.path.join(HERE, "curated", "community_facts.json")
    comm_doc = json.load(open(comm_path, encoding="utf-8"))
    comm_entries = comm_doc.get("entries", [])
    idx_by_id = {o["id"]: o for o in index_entries}
    comm_ids = set()
    for ce in comm_entries:
        cid = ce.get("id")
        assert cid in idx_by_id, ("community id not in remaining index", cid)
        assert cid not in comm_ids, ("duplicate community id", cid)
        comm_ids.add(cid)
        assert ce.get("source") == "OpenStreetMap" and ce.get("licence") == "ODbL 1.0", cid
        assert str(ce.get("osmUrl", "")).startswith("https://www.openstreetmap.org/"), cid
        assert isinstance(ce.get("tags"), dict) and ce["tags"], cid
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in ce["tags"].items()), cid
        o = idx_by_id[cid]
        o["community"] = {k: ce[k] for k in ("osm", "osmUrl", "osmName", "dist", "tags", "source", "licence", "attribution", "checkedAt") if k in ce}
    # v0.4.7：房委會開放數據（carpark_management）只補管理公司／電話，不當收費
    ha_path = os.path.join(HERE, "curated", "ha_contacts.json")
    ha_doc = json.load(open(ha_path, encoding="utf-8")) if os.path.isfile(ha_path) else {"entries": []}
    ha_entries = ha_doc.get("entries", [])
    for he in ha_entries:
        cid = he.get("id")
        assert cid in idx_by_id, ("HA contact id not in remaining index", cid)
        assert he.get("management") and he.get("phone"), cid
        o = idx_by_id[cid]
        o["ha"] = {k: he[k] for k in ("centre", "estate", "management", "phone", "source", "url", "checkedAt", "note") if k in he}
    # v0.4.9：房委會官方區域收費框架（只做參考，唔當個別屋邨實際收費）
    hf_path = os.path.join(HERE, "curated", "ha_framework.json")
    hf_doc = json.load(open(hf_path, encoding="utf-8")) if os.path.isfile(hf_path) else {"entries": []}
    hf_entries = hf_doc.get("entries", [])
    for hf in hf_entries:
        cid = hf.get("id")
        assert cid in idx_by_id, ("HA framework id not in remaining index", cid)
        fw = hf.get("framework") or {}
        assert fw.get("region") in ("A", "C"), cid
        assert fw.get("hourly") and fw.get("day") and fw.get("day24") and hf.get("url"), cid
        o = idx_by_id[cid]
        o["haFramework"] = {"n": hf.get("n", ""), "source": hf.get("source", ""), "url": hf.get("url", ""),
                            "checkedAt": hf.get("checkedAt", ""), "note": hf.get("note", ""),
                            "framework": fw}
        if hf.get("promo"):
            o["haFramework"]["promo"] = hf["promo"]
    curated = fortune + other + upgraded
    assert len({c["id"] for c in curated}) == len(curated), "duplicate curated ids after upgrades"
    print(f"  upgraded from index: {len(upgraded)} | remaining index entries: {len(index_entries)} | community-enriched index: {len(comm_entries)} | third-party-only index: {len(third_index)}")
    print(f"  upgraded: {', '.join(u['n'] for u in upgraded)}")
    cps.extend(upgraded)
    assert len({c["id"] for c in cps + index_entries}) == len(cps) + len(index_entries), "duplicate index ids"
    cps.extend(index_entries)
    skipped_path = os.path.join(HERE, "curated", "hkfp_index_skipped.json")
    index_skipped = json.load(open(skipped_path, encoding="utf-8")) if os.path.isfile(skipped_path) else []
    print(f"  index entries: {len(index_entries)} | skipped third-party/covered: {len(index_skipped)}")
    assert len({c["id"] for c in cps}) == len(cps), "duplicate carpark ids"
    for c in [x for x in cps if x.get("src") == "curated"]:
        assert 22.10 <= c["la"] <= 22.60 and 113.75 <= c["ln"] <= 114.50, ("curated out of HK", c.get("n"))
    with open(cps_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cps, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  wrote carparks.json: {os.path.getsize(cps_path):,} bytes ({len(cps)} carparks, {len(curated)} curated)")

    meta_path = os.path.join(DATA, "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    parking = meta.setdefault("parking", {})
    counts = parking.setdefault("counts", {})
    counts["curatedKept"] = len(curated)
    counts["indexKept"] = len(index_entries)
    counts["carparksTotal"] = len(cps)
    counts["osmKept"] = sum(1 for c in cps if c.get("src") == "osm")
    counts["osmPrivateKept"] = sum(1 for c in cps if c.get("src") == "osm" and c.get("priv"))
    counts["osmPublicKept"] = sum(1 for c in cps if c.get("src") == "osm" and not c.get("priv"))
    parking["curated"] = {
        "builtAt": built.isoformat(timespec="seconds"),
        "checkedAt": today,
        "count": len(curated),
        "fortuneCount": len(fortune),
        "otherCount": len(other) + len(upgraded),
        "upgradedFromIndex": len(upgraded),
        "upgradedFromIndexV045": sum(1 for u in upgraded if u.get("mc") == "official2"),
        "upgradedFromIndexV046": sum(1 for u in upgraded if u.get("mc") == "official3"),
        "upgradedFromIndexV047": sum(1 for u in upgraded if u.get("mc") == "official4"),
        "upgradedFromIndexUser": sum(1 for u in upgraded if u.get("mc") == "user"),
        "source": "Fortune Malls 官方交通頁（11 商場）＋指定商場官方泊車頁（ifc、海港城、又一城、朗豪坊、太古城中心、荃新天地、K11 MUSEA、K11 Art Mall、The ONE、太古廣場、時代廣場）＋由官網索引升級嘅 57 場（v0.4.5 10 場；v0.4.6 33 場；v0.4.7 民坊 14 場官網泊車海報）＋v0.4.8／v0.4.9 用戶人手收集 7 場（黃金海岸商場、H Zentre、iSQUARE 國際廣場、Fashion Walk、花都廣場、新都廣場（上水）、碧湖商場；標「人手收集」，用戶報稱來源官網）",
        "malls": [{"id": c["id"], "name": c["n"], "mall": c.get("mall") or "", "web": c.get("web") or "",
                   "mc": c.get("mc") or "", "hkfp": c.get("hkfp") or ""} for c in curated],
        "replaced": replaced,
        "notes": [
            "商場官網泊車資料：只係建置時靜態收費、優惠、地址、電話；冇即時空位；官網頁未提供開放時間嘅，唔會自行補上。",
            "Fortune Malls 11 個商場由官網交通頁解析（包括 +WOO 嘉湖／嘉湖銀座）；另外 11 個大型商場（14 個停車場）由 mall_facts.json 人手整理；v0.4.5 再將 10 個官網索引場（圍方、THE SOUTHSIDE、海趣坊、恒福商場、上水中心、迎海薈、We Go Mall、YOHO PLUS、西沙 GO PARK、新港城中心）升級做完整官網資料（時租＋泊車優惠＋地址／電話）；v0.4.6 再升級 33 場（見 upgrade_facts_b2.json）；v0.4.7 再升級民坊 14 場（只摘錄官網泊車海報的優惠，官網海報未列時租收費）；v0.4.8 用戶人手收集 4 場（標「人手收集」，未經我們獨立核實）；來源見每筆 web／notes。",
            "收費及優惠以商場最新公布為準；官網版權屬各商場／營辦商，呢度只摘錄事實資料。",
            "商場停車場通常只限顧客／消費優惠；私人屋苑月租場通常只限住戶，唔保證對外開放。",
            "HK泊車優惠（hkfreeparking.com）只用作發現商場／官方來源連結同第三方比較連結；冇複製佢嘅文章、描述、試算或整理表格，亦冇大量自動抓取其內容入資料庫。",
        ],
    }
    index_added_total = len(index_entries) + len(upgraded)
    covered_nearby = 318 - 172 - len(index_skipped) - index_added_total
    parking["index"] = {
        "builtAt": built.isoformat(timespec="seconds"),
        "checkedAt": "2026-12-27",
        "count": len(index_entries),
        "source": "HK泊車優惠（hkfreeparking.com）索引：只取場名、泊車資料頁連結、第三方比較連結；座標由 OSM Nominatim 地理編碼或索引座標；部分場加 OpenStreetMap（ODbL）社群 tag",
        "registry": {
            "hkfpParkingPages": 318,
            "matchedExistingByName": 172,
            "coveredNearbySameEstateOrMall": covered_nearby,
            "indexAdded": index_added_total,
            "upgradedToCurated": len(upgraded),
            "upgradedToCuratedV045": sum(1 for u in upgraded if u.get("mc") == "official2"),
            "upgradedToCuratedV046": sum(1 for u in upgraded if u.get("mc") == "official3"),
            "upgradedToCuratedV047": sum(1 for u in upgraded if u.get("mc") == "official4"),
            "upgradedToCuratedUser": sum(1 for u in upgraded if u.get("mc") == "user"),
            "remainingIndex": len(index_entries),
            "communityEnriched": len(comm_entries),
            "haContacts": len(ha_entries),
            "haFramework": len(hf_entries),
            "thirdPartyOnlyIndex": len(third_index),
            "skippedThirdPartyOrCovered": len(index_skipped),
        },
        "community": {
            "builtAt": built.isoformat(timespec="seconds"),
            "checkedAt": comm_doc.get("checkedAt") or "2026-12-27",
            "count": len(comm_entries),
            "source": "OpenStreetMap（ODbL 1.0）",
            "attribution": "© OpenStreetMap contributors",
            "snapshot": comm_doc.get("snapshot", ""),
            "entries": [ce["id"] for ce in comm_entries],
            "notes": [
                "只對 16 個官網索引場加 OSM tag（fee／charge／opening_hours／capacity／operator／parking／access／surface 等）；OSM 係社群開放資料，唔係官方。",
                "OSM 最近停車場未必逐場實地核對；UI 標「網上民間資料（OpenStreetMap）」、寫明未經官方核實／非即時，並保留 OSM 連結及 ODbL 署名。",
                "冇向 hkfreeparking／parkhaus／parkbin 等第三方複製收費／優惠；OSM 資料以 ODbL 1.0 提供。",
            ],
        },
        "ha": {
            "checkedAt": ha_doc.get("checkedAt") or "2026-12-27",
            "count": len(ha_entries),
            "source": ha_doc.get("source", "Hong Kong Housing Authority open data"),
            "url": ha_doc.get("url", "https://data.housingauthority.gov.hk/psi/rest/export/shopping-centres"),
            "entries": [he["id"] for he in ha_entries],
            "notes": ["只取房委會開放數據的 carpark_management（管理公司及查詢電話），不當作時租／泊車優惠；詳情以房委會及管理公司公布為準。"],
        },
        "haFramework": {
            "checkedAt": hf_doc.get("checkedAt") or "2026-12-27",
            "count": len(hf_entries),
            "source": hf_doc.get("source", "房屋委員會轄下停車場收費（2026 年度）"),
            "url": hf_doc.get("url", ""),
            "entries": [hf["id"] for hf in hf_entries],
            "notes": [hf_doc.get("note", "只加官方區域收費框架參考；唔係個別屋邨公布，唔會當作個別場實際收費。")],
        },
        "skipped": index_skipped,
        "notes": [
            "官網索引只包含場名、官網泊車頁連結、HK泊車優惠比較連結同地圖座標；冇收費、優惠、描述、FAQ 或文章。",
            "收費／優惠未由官網核實：好多官網頁只有海報圖、PDF、登入或反爬（例如領展 linkhk Cloudflare、民坊海報圖、房委會通用 PDF），所以 UI 明示「官網索引（收費未核實）、非即時」，唔會由第三方補數字。",
            f"318 個 HK泊車優惠索引頁：172 個以名稱／距離配對到現有資料、{covered_nearby} 個同現有場地同名或同邨近距離視為已覆蓋、{index_added_total} 個曾加入做官網索引（v0.4.5／v0.4.6／v0.4.7 共將其中 {len(upgraded)} 個升級做官網資料，{len(index_entries)} 個仍為官網索引）、{len(index_skipped)} 個第三方來源或已覆蓋（海港城已由 curated 4 場覆蓋）未加。",
            f"官網索引之中有 {len(third_index)} 個（parkhaus.hk 12、parkbin.hk 2、weebly 1、wikipedia 1）只找到第三方停車場資料頁，未找到官方頁；UI 標「第三方索引」及「第三方資料頁（非官方）」，唔會當官方資料。",
            f"另有 {len(comm_entries)} 個官網索引場加咗 OpenStreetMap（ODbL）社群 tag；UI 標「網上民間資料」，顯示 fee／opening_hours／capacity／operator／parking 等原始 tag、OSM 連結及 ODbL 署名；未經官方核實、非即時。",
            f"{len(ha_entries)} 個官網索引場加咗房委會開放數據嘅停車場管理公司／查詢電話（只作聯絡資料，唔當收費／優惠）。",
            f"{len(hf_entries)} 個房委會場加咗官方 2026 收費框架區域參考（A 區 $21／C 區 $17；只作框架參考，唔係個別屋邨公布；B／D 區及第三方線索未硬套）。",
            "搜尋 0 結果提供 HK泊車優惠外部連結；每筆官網索引詳情提供泊車資料頁同 HK泊車優惠比較連結（third=true 者標明第三方）。",
        ],
    }
    notes = parking.setdefault("notes", [])
    index_note = f"官網索引（v0.4.4／v0.4.5／v0.4.6／v0.4.7／v0.4.8／v0.4.9）：HK泊車優惠 318 個索引頁之中，{index_added_total} 個曾加入做「官網索引」；v0.4.5（10 個）、v0.4.6（33 個）、v0.4.7（民坊 14 個）、v0.4.8／v0.4.9（用戶人手收集 7 個）共將 {len(upgraded)} 個升級做資料，其餘 {len(index_entries)} 個仍只係場名、泊車資料頁連結、HK泊車優惠比較連結同座標，收費／優惠未經官網核實（其中 {len(third_index)} 個只有第三方資料頁連結，已標 third；{len(comm_entries)} 個加咗 OpenStreetMap 社群 tag；{len(ha_entries)} 個有房委會聯絡；{len(hf_entries)} 個有房委會官方收費框架參考）。172 個已在現有資料、{covered_nearby} 個同名／同邨近距離視為已覆蓋、{len(index_skipped)} 個第三方來源或已覆蓋未加。"
    if index_note not in notes:
        notes.append(index_note)
    upgrade_note = "官網資料升級（v0.4.5／v0.4.6／v0.4.7／v0.4.8）：v0.4.5 升級 10 場（圍方、THE SOUTHSIDE、海趣坊、恒福商場、上水中心、迎海薈、We Go Mall、YOHO PLUS、西沙 GO PARK、新港城中心）；v0.4.6 再升級 33 場（MegaBox、太古坊、黃埔天地、皇室堡、新港中心、奧海城 1 期／2 期 3 期、澳南海岸 3 場、the pulse、WTC、新太陽廣場、西九龍中心、8 咪半、南豐紗廠、駿景廣場、粉嶺中心、逸峯廣場、大埔超級城 A-D 區、卓爾廣場、淘大商場、雅蘭中心、家樂坊、荷李活商業中心、The Henderson、將軍澳廣場、瓊林街 83 號、九龍城廣場、西九文化區、三布目、海悅豪園、南豐廣場）；v0.4.7 再升級民坊 14 場（愛定 H.A.N.D.S、山景、利安、李鄭屋、石籬、大窩口、長亨、青衣、雍盛、利東、現崇山、啟業、李鄭屋 1 號、麗閣），只摘錄官網泊車海報的優惠，官網未列時租收費；v0.4.8／v0.4.9 用戶人手收集 7 場（黃金海岸商場、H Zentre、iSQUARE、Fashion Walk、花都廣場、新都廣場（上水）、碧湖商場），標「人手收集」、未經我們獨立核實。全部標明建置時、非即時；部分官網只列時租或只列泊車優惠，缺欄位照實留空；仍然冇抄 HK泊車優惠內容。"
    if upgrade_note not in notes:
        notes.append(upgrade_note)
    community_note = f"網上民間資料（v0.4.7）：{len(comm_entries)} 個官網索引場加入 OpenStreetMap（ODbL 1.0）社群 tag（fee／charge／opening_hours／capacity／operator／parking／access／surface 等）；UI 標「網上民間資料」、顯示原始 tag 及 OSM 連結／ODbL 署名；未經官方核實、非即時；OSM 為開放社群資料，非 hkfreeparking／parkhaus／parkbin 等第三方商業資料。"
    if community_note not in notes:
        notes.append(community_note)
    user_note = "人手收集（v0.4.8／v0.4.9）：7 個原本索引場（黃金海岸商場、H Zentre、iSQUARE 國際廣場、Fashion Walk、花都廣場、新都廣場（上水）、碧湖商場）由用戶提供時租／泊車優惠／地址／開放時間等；用戶報稱來源為官網、可公開；獨立分類 mc=user，UI 標「人手收集（用戶提供）」、詳情列來源／收集日期／非即時；未經我們獨立核實，唔當官網資料。第三方（inpark／hkfreeparking 等）線索未寫入官方欄位。"
    if user_note not in notes:
        notes.append(user_note)
    hafw_note = "房委會收費框架（v0.4.9）：7 個房委會索引場加官方 2026 區域收費框架參考（A 區：時租 $21／23:00–07:00 $17／日泊 $110（08:00–20:00）／24 小時泊 $155；C 區：時租 $17／夜間 $14／日泊 $95／24 小時泊 $130）；只係區域框架，唔係個別屋邨公布，區域經理可 ±50%；B／D 區及第三方 $17 等線索未硬套。祥龍圍邨另標房委會「泊泊消費賞+」每車每日每次最多 3 小時官方條款。"
    if hafw_note not in notes:
        notes.append(hafw_note)
    ha_note = "房委會開放數據（v0.4.7）：6 個房委會商場索引場（裕雅苑、油麗邨、青富苑、菁田邨、和田邨、皇后山邨）加入停車場管理公司及查詢電話；只作聯絡資料，唔當時租／泊車優惠（房委會冇逐邨時租喺開放數據入面）。"
    if ha_note not in notes:
        notes.append(ha_note)
    third_note = "第三方索引（v0.4.6）：官網索引中 16 個（parkhaus.hk 12、parkbin.hk 2、parkshopguide.weebly.com 1、zh.wikipedia.org 1）只有第三方停車場資料頁，未找到官方頁；UI 標「第三方索引」／「第三方資料頁（非官方）」，冇用佢哋嘅收費／優惠做官網資料。"
    if third_note not in notes:
        notes.append(third_note)
    curated_note = "商場官網泊車資料＝Fortune Malls 官方交通頁 11 個商場（包括 +WOO 嘉湖／嘉湖銀座、置富第一城、馬鞍山廣場、都會駅、置富都會、麗港城商場、麗城薈、華都大道、映灣薈、銀禧薈、荃薈）；只係建置時靜態收費、地址、電話，冇即時空位；收費以商場最新公布為準。"
    if curated_note not in notes:
        notes.append(curated_note)
    curated_note2 = "商場官網泊車資料（第二批）：ifc、海港城（P1／P3／P5／P6）、又一城、朗豪坊、太古城中心、荃新天地、K11 MUSEA、K11 Art Mall、The ONE、太古廣場、時代廣場；來自各商場官方泊車頁（建置時）；只摘錄時租、泊車優惠、地址、電話等事實欄位，冇即時空位；收費以官網為準。HK泊車優惠（hkfreeparking.com）只用作索引／第三方比較連結，冇複製其內容。"
    if curated_note2 not in notes:
        notes.append(curated_note2)
    have_src = {x["id"] for x in meta.get("sources", [])}
    new_srcs = [
        {"id": "fortune-malls-parking", "name": "Fortune Malls 官方交通頁（商場泊車收費／地址／電話）",
         "url": "https://www.fortunemalls.com.hk/tc/transportation", "licence": "商場官網公開資料（建置時摘錄事實；版權屬置富產業信託）"},
        {"id": "official-mall-parking", "name": "各大商場官方泊車頁（ifc、海港城、又一城、朗豪坊、太古城中心、荃新天地、K11 MUSEA、K11 Art Mall、The ONE、太古廣場、時代廣場）",
         "url": "", "licence": "各商場官網公開資料（建置時摘錄事實；版權屬各商場／營辦商）"},
        {"id": "hkfp-index", "name": "HK泊車優惠（hkfreeparking.com）— 只作商場索引及第三方比較連結",
         "url": "https://hkfreeparking.com/", "licence": "只連結／索引用途；網站內容版權屬 BSV Technology Limited；未複製其收費表、描述或文章，亦未大量自動抓取"},
    ]
    for src in new_srcs:
        if src["id"] not in have_src:
            meta.setdefault("sources", []).append(src)
    with open(meta_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  wrote meta.json: curated={len(curated)} carparksTotal={len(cps)}")
    for c in curated:
        print(f"  - {c['n']} | {c['a']} | {c['ph']} | {len(c['fees'])} fee lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())

