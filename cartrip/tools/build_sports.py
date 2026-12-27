import json,sys,re,html,os,time,collections
from datetime import datetime
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT=os.path.abspath(r"hub\cartrip"); RAW=os.path.join(ROOT,"tools","_raw"); DATA=os.path.join(ROOT,"data")
def clean(s):
    s=html.unescape(str(s or ""))
    s=re.sub(r"<!--.*?-->","",s,flags=re.S)
    s=re.sub(r"<br\s*/?>","\n",s,flags=re.I)
    s=re.sub(r"<[^>]+>","",s)
    s=html.unescape(s)
    s=s.replace("\u00a0"," ").replace("\r","")
    return re.sub(r"[ \t]+"," ",s).strip()
def items(s):
    s=html.unescape(str(s or "")); s=re.sub(r"<!--.*?-->","",s,flags=re.S)
    out=[]
    for m in re.finditer(r"<li[^>]*>(.*?)</li>",s,flags=re.S|re.I):
        t=clean(m.group(1))
        if t: out.append(t)
    if not out:
        t=clean(s)
        if t: out=[t]
    return out
def dms(s):
    s=str(s or "").strip()
    m=re.match(r"^(-?\d+)\s*[-–]\s*(\d+)\s*[-–]\s*(\d+(?:\.\d+)?)$",s)
    if m:
        d,mi,se=map(float,m.groups()); sign=-1 if d<0 else 1
        return sign*(abs(d)+mi/60+se/3600)
    try: return float(s)
    except: return None
def dist(s):
    s=str(s or "").strip()
    if not s: return ""
    return s if s.endswith("區") else s+"區"
pools=json.load(open(os.path.join(RAW,"pools.json"),encoding="utf-8-sig"))["features"]
sports=json.load(open(os.path.join(RAW,"sports.json"),encoding="utf-8-sig"))
cyc=json.load(open(os.path.join(RAW,"cycling.json"),encoding="utf-8-sig"))
out=[]
for i,f in enumerate(pools,1):
    p=f["properties"]; la=float(p["LATITUDE"]); ln=float(p["LONGITUDE"])
    web=p.get("NSEARCH06_TC","").strip()
    if not web.startswith("http"): web="https://www.lcsd.gov.hk/clpss/tc/webApp/Swimming.do"
    out.append({"id":f"pool|{i}","kind":"pool","n":p["NAME_TC"].strip(),"ne":p.get("NAME_EN","").strip(),"d":dist(p.get("SEARCH01_TC","")),"a":clean(p.get("ADDRESS_TC","")),"la":round(la,6),"ln":round(ln,6),"ph":"","oh":"","md":"","f":[],"af":[],"rem":"","web":web,"mapUrl":"","src":"康文署 LCSD 游泳池名單"})
for i,x in enumerate(sports,1):
    la=dms(x.get("Latitude")); ln=dms(x.get("Longitude")); note=""
    if not la or not ln or not(22.1<=la<=22.6 and 113.75<=ln<=114.5):
        # LCSD source has invalid longitude 144-14-90 for 深水埗體育館; use OSM Sham Shui Po Leisure and Cultural Building
        if x.get("Name_cn")=="深水埗體育館":
            la,ln=22.3304282,114.1491380; note="LCSD 原座標經度 144-14-90 無效；用 OSM 深水埗康樂文化大樓座標修正常。"
        else:
            print("bad sports coord",x.get("Name_cn"),x.get("Latitude"),x.get("Longitude")); continue
    gi=x.get("GIHS","")
    mapUrl=f"https://www.map.gov.hk/mapviewer/map.do?gmid={gi}&lg=tc" if gi else ""
    out.append({"id":f"sport|{i}","kind":"sports","n":x["Name_cn"].strip(),"ne":x.get("Name_en","").strip(),"d":dist(x.get("District_cn","")),"a":clean(x.get("Address_cn","")),"la":round(la,6),"ln":round(ln,6),"ph":clean(x.get("Phone","")),"oh":clean(x.get("Opening_hours_cn","")),"md":clean(x.get("Maintenance_day_cn","")),"f":items(x.get("Facilities_cn","")),"af":items(x.get("Ancillary_facilities_cn","")),"rem":clean(x.get("Remarks_cn","")),"web":"https://data.gov.hk/en-data/dataset/hk-lcsd-facility-facility-sc","mapUrl":mapUrl,"src":"康文署 LCSD 體育館名單","note":note})
for i,x in enumerate(cyc,1):
    la=dms(x.get("Latitude")); ln=dms(x.get("Longitude"))
    if not la or not ln or not(22.1<=la<=22.6 and 113.75<=ln<=114.5):
        print("bad cycling coord",x.get("Name_cn")); continue
    gi=x.get("GIHS","")
    mapUrl=f"https://www.map.gov.hk/mapviewer/map.do?gmid={gi}&lg=tc" if gi else ""
    out.append({"id":f"cycle|{i}","kind":"cycling","n":x["Name_cn"].strip(),"ne":x.get("Name_en","").strip(),"d":dist(x.get("District_cn","")),"a":clean(x.get("Address_cn","")),"la":round(la,6),"ln":round(ln,6),"ph":clean(x.get("Phone","")),"oh":clean(x.get("Opening_hours_cn","")),"md":"","f":items(x.get("Facilities_cn","")),"af":items(x.get("Ancillary_facilities_cn","")),"rem":clean(x.get("Remarks_cn","")),"web":"https://data.gov.hk/en-data/dataset/hk-lcsd-facility-facility-ctg","mapUrl":mapUrl,"src":"康文署 LCSD 單車徑／場名單"})
# LCSD 游泳池開放數據最後更新為 2022-08-31（45 個），未收錄 2024-08-28 啟用的天秀路游泳池；
# 以 tools/curated/sports_supplement.json 補入，資料來源為康文署官方泳池頁及新聞公報（見該檔 note）。
sup_path=os.path.join(ROOT,"tools","curated","sports_supplement.json")
if os.path.exists(sup_path):
    out.extend(json.load(open(sup_path,encoding="utf-8")))
cnt=collections.Counter(x["kind"] for x in out)
assert cnt=={"pool":46,"sports":116,"cycling":24},cnt
built=datetime.now().astimezone().isoformat(timespec="seconds")
doc={"builtAt":built,"source":"康樂及文化事務署（LCSD）開放數據：游泳池、體育館、單車徑／場；另按康文署官方頁補入天秀路游泳池","counts":dict(cnt,all=len(out)),"items":out,"notes":[
 "游泳池 46＝LCSD 開放數據 45（最後更新 2022-08-31）＋按康文署官方泳池頁／2024-08-27 新聞公報補入的 2024 年啟用天秀路游泳池；體育館 116、單車徑／場 24。",
 "LCSD 泳池名單本身冇開放時間／電話；44 個泳池有官方頁連結，東昌街用康文署泳池搜尋頁；天秀路用官方頁（swpId=261）同電話 2381 1433。",
 "體育館／單車徑設施及開放時間由 LCSD Facilities_cn／Opening_hours_cn 清理 HTML；保養日只供參考。",
 "深水埗體育館 LCSD 原經度 144-14-90 無效，用 OSM 深水埗康樂文化大樓座標 22.3304282,114.1491380 修正常。",
 "天秀路游泳池座標用 OSM（22.4671564, 114.0024763）；康文署官方頁位置連結用 GIHS 7fO5SqIdWP。",
 "非即時；開放時間、維修保養日、收費／預約以康文署最新公布為準。"]}
json.dump(doc,open(os.path.join(DATA,"sports.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=1)
print("wrote",len(out),cnt,"bytes",os.path.getsize(os.path.join(DATA,"sports.json")))
# meta
mp=os.path.join(DATA,"meta.json"); meta=json.load(open(mp,encoding="utf-8"))
meta["sports"]={"builtAt":built,"source":"康樂及文化事務署（LCSD）開放數據＋康文署官方泳池頁補入天秀路游泳池","counts":dict(cnt,all=len(out)),"notes":doc["notes"],"poolDatasetLastUpdate":"2022-08-31","supplement":{"天秀路游泳池":{"reason":"LCSD 游泳池開放數據（45 個，最後更新 2022-08-31）未收錄 2024-08-28 啟用場地","sourcePage":"https://www.lcsd.gov.hk/clpss/tc/webApp/Swimming.do?swpId=261","pressRelease":"https://www.info.gov.hk/gia/general/202408/27/P2024082700438.htm","coords":"OSM 天秀路游泳池 22.4671564,114.0024763"}},"coordinateFix":"深水埗體育館（LCSD 原經度 144-14-90 無效；用 OSM 深水埗康樂文化大樓座標）"}
srcs=meta.setdefault("sources",[])
for sid,name,url in [
 ("lcsd-swimming-pools","康文署—游泳池","https://www.lcsd.gov.hk/datagovhk/facility/facility-swimming-pools.json"),
 ("lcsd-sports-centres","康文署—體育館","https://www.lcsd.gov.hk/datagovhk/facility/facility-sc.json"),
 ("lcsd-cycling-tracks","康文署—單車徑／場","https://www.lcsd.gov.hk/datagovhk/facility/facility-ctg.json"),
 ("lcsd-swimming-pool-261","康文署—天秀路游泳池（2024-08-28 啟用）","https://www.lcsd.gov.hk/clpss/tc/webApp/Swimming.do?swpId=261"),
 ("lcsd-tin-sau-press-20240827","政府新聞公報—天秀路游泳池及天秀路遊樂場明日啓用","https://www.info.gov.hk/gia/general/202408/27/P2024082700438.htm"),
]:
    if not any(s.get("id")==sid for s in srcs):
        srcs.append({"id":sid,"name":name,"url":url,"licence":"data.gov.hk 開放數據條款"})
json.dump(meta,open(mp,"w",encoding="utf-8"),ensure_ascii=False,indent=1)
print("meta sports updated")
