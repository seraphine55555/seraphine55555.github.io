# 車遊香港 — 露營・燒烤・釣魚・沙灘自駕地圖 ＋ 全港泊車

用**真香港地圖＋官方開放數據**的靜態 Web App（PWA）：
一張 Leaflet 地圖顯示全港 181 個去玩地點，逐個計「最近停車場／泊完行幾遠／有冇廁所涼亭」，
睇運輸署即時車位、香港天文台即時天氣警告，去到可以 GPS 打卡、儲徽章同郊野公園印章；
**v0.2 新增「🅿️ 泊車」模式**：全港 1,386 個停車場 ＋ 11,246 支街邊咪錶（20,745 格）＋ 145 個感應車位，
有即時空位／佔用資料就顯示，冇就誠實講「冇即時資料」，唔會砌數。

線上：`https://seraphine55555.github.io/cartrip/`

![手機首頁](shots/mobile-home.png)

## 玩法／功能

### 🎒 去玩模式

- **地圖**：OSM 地圖磚 + marker clustering（低 zoom 顯示數量，撳入去散開）；手機底部 sheet、桌面右側 panel。
- **底部清單手勢**（v0.2.1）：手機可以揸住把手（或清單標題列）**向上拉**開大個清單、**向下拉**返細；拖嗰陣高度跟手，放手自動吸附去最近狀態；tap 把手／撳「展開清單」照樣一鍵開合，列表本身可獨立捲動。
- **181 個地點**（官方數據整理）：
  - ⛺ 露營 41（漁護署 郊野公園露營地點，含水／營位／開放時間）
  - 🔥 燒烤 93＝漁護署 49 個「燒烤地區」＋康文署 44 個燒烤場（漁護署按官方地區合併成一點，保留場地清單）
  - 🏖️ 沙灘 42（康文署刊憲泳灘）
  - 🎣 釣魚 5（OpenStreetMap `leisure=fishing` 標記，非官方名單）
- **篩選**：類別、地區、`🚗 泊車 ≤1 公里`；`🎲 抽一個` 優先抽未打卡而又泊車近嘅地方。
- **自駕可達性**（每個地點）：
  - 最近公眾停車場＝OSM `amenity=parking`（剔除 private/no）＋運輸署即時車位停車場，**兩點直線距離**，唔係行車／步行路線。
  - 分級：≤250 米「泊車 5 分鐘內」／≤800 米「15 分鐘內」／≤2 公里「40 分鐘內」／>2 公里「泊車 >2 公里」。
  - 步行時間＝直線 × 1.35 ÷ 75 米／分鐘嘅**估算**，UI 有明示「未計實際山路」。
- **設施**：400 米內郊野公園廁所數、300 米內涼亭數、最近遊客中心距離（漁護署數據）。
- **即時資料**（斷網時優雅降級）：
  - 運輸署「停車場空置車位」：地點詳情頁顯示最近參與停車場嘅時租車位（私家車／客貨車），其他車種有數就列出。
  - 香港天文台：溫度／濕度／生效警告一覽（撳天氣 pill）。
- **打卡遊戲**：進度存 `localStorage`（`cartrip.progress.v1`），唔上傳、無後端。
  - GPS 打卡：`getCurrentPosition`，直線距離 ≤ `min(800m, max(350m, 定位誤差))` 先算 GPS 實地驗證。
  - 太遠會被拒（顯示距離）；定位唔到／未授權可選「手動打卡」，會標明「未經 GPS 驗證」。
  - 16 個徽章（類別、累積、郊野公園、GPS 實地）＋ 22 個郊野公園印章。
  - 收集頁顯示進度條、徽章牆、印章、最近 40 次打卡、資料來源／限制／已剔除資料、清空記錄。
- **PWA／離線**：service worker 預載 app shell＋data（包括泊車三個 data 檔）；OSM 磚只快取睇過嘅（上限 450 張）；離線 reload 仍可睇地圖、開詳情、打卡、睇泊車靜態資料；地圖磚失敗時自動轉用**民政事務總署 18 區界**做底圖。

### 🅿️ 泊車模式（v0.2 新增）

- **模式切換**：sheet 頂部 `🎒 去玩`／`🅿️ 泊車` 分段掣；切去泊車會自動將地圖拉近到最小 zoom 13（泊車係本地嘢），並以「你見到嘅地圖中心」排序。
- **三類泊車點，共 12,777 個 marker**（藍色 cluster 同去玩模式分開）：
  - 🏢 **停車場 1,386**＝官方 591（運輸署＋東九龍，來自數字政策辦公室一站式 API）＋政府產業署 19（18 個配對merge入官方場＋1 個新增嘅沙田法醫學大樓）＋社區 794（OpenStreetMap）。
  - ⏱️ **街邊咪錶 11,246 支／20,745 格**（運輸署「咪錶泊車位分佈」）：每支有街道、路段、車位編號、車輛類型（任何車輛／貨車／旅遊巴）、每節收費、最長泊車時間、營運時段。
  - 📡 **感應車位 145 個**（運輸署「無咪錶感應車位」試驗計劃）：**只有建置時快照**，因為資料源唔支援瀏覽器直接讀取（無 CORS）；UI 明示「建置時快照」，唔當即時。
- **篩選**：`全部／停車場／街邊咪錶／感應車位`、地區、`🟢 即時有位`（只顯示私家車／客貨車有空位，或該場只有其他車種有空位嘅官方停車場，同有空位嘅咪錶；唔包 OSM／感應車位／已關閉）。
- **排序**：預設按「地圖中心」直線距離；拖地圖會自動以你見到嘅中心重排；`📍 我附近` 用 geolocation 以你位置排（會顯示誤差）；去玩詳情頁有 `🅿️ 附近泊車` 直接以該地點為中心跳去泊車模式。列表只列最近 60 個，下面有註明同總數。
- **即時空位**（約 2 分鐘 cache，攞唔到就顯示「即時攞唔到」而唔顯示舊數）：
  - 停車場：一站式 API `data=vacancy`；私家車／客貨車優先，逐車種列「N 個空位／有位（唔提供數目）／滿咗／已關閉／未有資料」，有提供就加電動車位／殘疾人士車位空位數同更新時間（超過 24 小時會加警告）。官方停車場基本資料（地址、開放狀態、收費、高度限制、泊位總數、設施、電話、網頁）來自同一 API 嘅 `data=info`。
  - 咪錶：運輸署 `occupancystatus.csv`，逐支顯示空位／佔用／未能使用／未有資料，同最後狀態更新時間（超過 24 小時會加警告）。
  - 感應車位：建置時快照（見上）。
- **泊車詳情**：面積較大嘅即時狀態卡＋靜態資料（咪錶收費／營運時段、停車場收費／開放時間／高度限制／泊位等）＋`🧭 帶我去`（Google Maps）。社區 OSM 停車場會標明「社區資料（OSM）」，冇名會叫「未命名停車場（類型）」。
- **無障礙／版面**：按鈕有 aria-label、modal 有 role=dialog、可鍵盤 Esc 關閉、手機 390px 無橫向 overflow、去玩 5 個類別 chip 同泊車 4 個 chip 都一屏放得落、字數過長會 ellipsis 唔會撐爆版面。

## 資料來源（全部公開）

| 資料 | 來源 | 備註 |
|---|---|---|
| 露營地點 | 漁護署 `AFCD_Campsite.csv` | 41 個有效座標 |
| 郊野公園燒烤地點 | 漁護署 `AFCD_Barbecue_Site.csv` | 155 個場地 → 按官方「燒烤地區」合併 49 點；Easting/Northing 用 EPSG:2326 → WGS84（pyproj） |
| 康文署燒烤場 | `facility-bbqs.json` | 45 行 → 44 有效（見下） |
| 泳灘 | `facility-beaches.json` | 42 |
| 廁所／涼亭／遊客中心 | 漁護署 CSV | 168／289／8 |
| 釣點＋停車場 | OpenStreetMap Overpass | OSM 使用者資料，非官方 |
| 停車場基本資料＋即時空位 | 數字政策辦公室一站式 API（`api.data.gov.hk/v1/carpark-info-vacancy`） | 591 個官方停車場（運輸署 565＋東九龍 25＋1 個 AI 場）；基本資料用 `data=info`、即時用 `data=vacancy`，支援瀏覽器直接讀取（CORS *） |
| 政府產業署停車場 | GPA `psi-t-cp_TC.json` | 19 個：18 個按名配對 merge 入官方場（補泊位／高度／收費／開放時間／設施），1 個新增（沙田法醫學大樓，座標取自 OSM 建築） |
| 街邊咪錶分佈 | 運輸署 `psiparkingspaces/spaceinfo/parkingspaces.csv` | 11,261 支 → 剔 15 支測試樁（id >90000、30 格）→ 11,246 支／20,745 格；兩格樁取其中心點 |
| 咪錶即時佔用 | 運輸署 `psiparkingspaces/occupancystatus/occupancystatus.csv` | 瀏覽器直接讀取（CORS *）；N=正常 / NU=未能使用，V=空 / O=佔用；最後更新時間取自 `OccupancyDateChanged` |
| 感應車位 | 運輸署 `nmospiot` `parkingspace`＋`occupancystatus` CSV | 145 格；**只有建置時快照**（資料源無 CORS，瀏覽器讀唔到即時） |
| 即時空位（去玩詳情頁） | 運輸署 `vacancy_all.json` | 參與停車場 566 個（P＝私家車／客貨車、M＝電單車…；HOURLY／A 實際數／B 有位冇數／C 關閉） |
| 天氣／警告 | 香港天文台 Open Data API | `rhrread`／`warnsum`／`warningInfo` |
| 18 區界 | 民政事務總署 | 簡化（Douglas–Peucker 0.00045°）做離線底圖 35KB |

授權／條款：data.gov.hk 開放數據條款、OSM ODbL（© OpenStreetMap contributors）、HKO 開放數據條款。
免責：本 App 非官方；資料可能滯後；出發前查漁護署／康文署最新公告及現場路牌。停車場直線距離唔代表實際路線；空位數目同咪錶佔用狀態以現場為準。

### 泊車資料整理細節（meta.json `parking` 有記錄）

- **官方停車場狀態修正**：一站式 API 對部分冇提供狀態嘅運輸署停車場會回 `CLOSED`；建置時用運輸署 `basic_info_all.json` 對一次，只有真正 `open` 先標 `OPEN`，其餘留空（唔會冤枉開放中嘅場）。結果：367 個 OPEN、224 個未知；東九龍 25 個照用一站式狀態。
- **OSM 停車場**：3,483 個 `amenity=parking` 候選 → 剔除限制使用 428、官方 80 米內重複 317、同名 80 米內重複 113、無名又冇容量／收費／營運者／開放時間等資訊 1,715、18 區界外 116 → **保留 794**（有名字 322＋有資訊嘅無名 472）。OSM 無名場會叫「未命名停車場（露天／多層／地庫／路邊／…）」。
- **咪錶**：0 支樁出現同一支樁唔同車輛類型／收費；每支最多 2 格；有 18 支樁嘅路段名空白（UI 會顯示「未命名路段」）；車輛類型 A／G／C；最長泊車 30／60／120／240 分鐘；收費單位 15／30 分鐘、$2／$4。
- **剔除名單**：meta `parking.dropped` 有 4 筆（包括 15 支測試咪錶樁同 3 筆其他清洗記錄）。

## 驗證

`tools/verify.py` 最近一次：**150 PASS / 0 FAIL / 0 WARN**（本機 2026-12-27；包含泊車數據對數 37 項、手機去玩流程、底部清單拖拉手勢、打卡守衛、泊車模式、離線、桌面）。
會自動寫截圖到 `shots/`。網絡唔通時天氣／即時車位會降級成 WARN，唔算產品失敗。

覆蓋重點：
- 官方原始檔 ↔ `spots.json` 數目對賬；座標、行政區、id、必要欄位。
- 泊車數據對數：1,386 停車場（591＋1＋794）、OSM 7 個統計分類加返 = 3,483、591 個 DPO `park_Id` 全對、11,246 支咪錶／20,745 格（抽 200 支同原始 CSV 對街道／路段／車位／車種／收費／座標）、145 個感應車位同原始佔用 CSV 對 V/O/NU、GPA 19 個、九龍公園座標、北角政府合署 GPA 欄位、法醫學大樓新增點。
- 類別／地區／`泊車 ≤1 公里` 篩選數目（由 data 反推，唔寫死）；泊車四類 filter 數目（12777／1386／11246／145）。
- 底部清單：展開／收起高度、**拖把手上拉展開、下拉收細、tap 把手只 toggle 一次**（唔會拖完再 toggle）。
- 詳情 → 運輸署即時車位 → GPS 打卡 → reload 持久化 → 收集頁徽章／印章 → 重設。
- 太遠被拒（唔記錄）；定位被拒 → 手動打卡標明未驗證。
- **泊車模式**：模式切換、列表 60 上限＋footer、咪錶即時佔用、官方停車場即時空位（同時同 DPO API 預期數對 ±15，今次 UI 472 ＝ API 472）、`即時有位` 全綠、即時 filter 後係合理子集（3,000–6,000，今次 4,330）、感應車位建置時快照標示、`📍 我附近` 以 geolocation 排到 300 米內、地點詳情 `🅿️ 附近泊車` 跳轉並以該地點命名。
- Service worker 控制、core cache 有 3 個新 data 檔、offline reload、天氣＋車位即時資料誠實降級、離線泊車靜態資料照睇＋`即時有位` 0 結果＋「即時資料暫時攞唔到」、區界 fallback。
- 桌面 1280×800 右側 panel、收集頁留地圖欄、泊車模式 panel／詳情位置、無橫向 overflow。

變異測試思維（手動試過）：拆掉 GPS 距離閘 → 遠距離打卡會成功（測試「太遠被拒」會紅）；
拆掉 loading/`查緊` 更新 → TD 段落停留「查緊」；把 SW 註冊改返 `load` listener → 測試間中永遠等唔到 SW（之前真係捉到呢個 bug）；
泊車 filter 曾漏套 `type` 條件 → 切換 chip 後數目唔變，靠實測捉返。

## 部署

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File hub\scripts\deploy-cartrip.ps1 -Message "車遊香港 v0.2.0：全港泊車"
# 等 ~60 秒後
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe hub\cartrip\tools\verify.py --url https://seraphine55555.github.io/cartrip/index.html
```

部署腳本只 mirror `hub\cartrip`（排除 `tools\_raw`、`tools\_shots`、`_*.py`、`__pycache__`）去暫存 clone，只 stage `cartrip/`，
唔會郁門戶根目錄或其他 app。

### 由原始資料重建

```powershell
cd hub\cartrip
# 1) 下載原始檔到 tools\_raw（可重跑；Overpass 有 rate limit）
C:\Users\Administrator\.local\bin\python3.11.exe tools\fetch_sources.py
# 2) 整理去玩 data\*.json（要 pyproj；已裝喺 playwright-venv）
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe tools\build_data.py
# 3) 整理泊車 data\*.json（要 build_data.py 出咗 basemap；GPS CSV 已經喺 _raw）
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe tools\build_parking.py
# 4) 數據＋瀏覽器驗證（自起 http.server，約 2–4 分鐘）
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe tools\verify.py
```

> `tools/build_data.py`／`build_parking.py` 需要 `pyproj`（playwright-venv 已安裝；本機另一個 python3.11 冇）。
> 只改前端時唔需要重建 data；改完前端記住升 `sw.js` 嘅 `VERSION`（例如 `cartrip-v0.2.2`），否則舊用戶會繼續食 cache。

### 已知限制（誠實講）

- **即時空位只限有參與嘅停車場**：591 個官方停車場入面，實測得 472 個有私家車／客貨車即時空位（或「有位冇數」）；其餘係營運者未提供，UI 顯示「冇即時資料」。社區 OSM 停車場完全冇即時數據。
- **感應車位唔係即時**：建置時快照（145 格，V41／O25／NU79）；資料源無 CORS，瀏覽器讀唔到即時，所以 UI 明示「建置時快照」，唔會混入 `即時有位`。
- **咪錶佔用率有滯後**：`OccupancyDateChanged` 可以係幾個鐘甚至幾日前；超過 24 小時會加 ⚠️ 警告，出發前仍要睇現場。
- **未命名 OSM 停車場**：1,715 個無名又無資訊嘅已剔走，但保留咗 472 個有容量／收費等資訊嘅無名場，名稱係由類型砌出嚟（例如「未命名停車場（多層）」），未必係真實招牌名。
- **距離係直線**：排序同「附近」都係 straight-line，唔係行車路線；列表只列 60 個，收窄地區／類別會更準。
- **「即時有位」定義**：停車場以私家車／客貨車（冇呢個車種就第一個有資料車種）有空位或「有位唔提供數目」為準；咪錶以至少一格 V 為準；唔包已關閉、未能使用、未有資料。
- 咪錶靜態資料係每支樁一個車輛類型／收費；如果現實中有混合（實測 0 支），建置時會記入 meta。
- 釣點得 5 個（OSM 標記稀疏）；未有 Fish enJoy 魚場／公眾碼頭資料（CSDI API 要 token，漁護署 Fish enJoy PDF 連結失效）。
- 未接入漁護署「已關閉設施」名單；露營／燒烤場可能維修或關閉。
- 未有行車時間／導航（「帶我去」開 Google Maps）。
- 進度只存一部機；清除瀏覽器資料會冇；未有備份／匯入。

## 檔案

```
hub/cartrip/
  index.html, style.css, app.js, sw.js, manifest.webmanifest
  vendor/            Leaflet 1.9.4（BSD-2）＋ Leaflet.markercluster 1.5.3（MIT）
  data/spots.json    181 個去玩地點（85KB）
  data/carparks.json 1,386 個停車場（約 328KB）
  data/meters.json   11,246 支咪錶／20,745 格（約 893KB）
  data/sensors.json  145 個感應車位建置時快照（約 26KB）
  data/basemap.json  18 區界（35KB，離線 fallback）
  data/meta.json     計數／來源／備註／剔除名單（含 parking 段）
  icons/             192/512/maskable/180
  shots/             verify.py 出嘅截圖（去玩＋泊車，手機＋桌面）
  tools/fetch_sources.py, build_data.py, build_parking.py, make_icons.py, verify.py
  tools/_raw/        原始下載（本地 only，唔部署）
```

## 下一步（未做）

- 泊車：加入「沿途／目的地周邊」真行車路線距離（OSM routing／Google Directions）；電動車充電位即時狀態（部分營運商 API 要 key）。
- 感應車位若要即時：需要自建小後端或排程寫入快照（現時純靜態，唔可以喺瀏覽器讀）。
- 釣點資料升級：漁護署 Fish enJoy 名單／公眾碼頭座標。
- 出車前「封路／關閉設施」提示（漁護署 Closed country parks facilities 資料集）。
- 真步行路線（OSM footpath routing）取代直線估算。
- 分享成績卡（WhatsApp 圖）＋加去門戶 hub 首頁（`apps.json` 未加，因為門戶而家係 learning apps 系列，未定位置）。
- Android WebView APK（沿用 hub 其他 app 嘅流程）。
