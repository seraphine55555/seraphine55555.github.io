# 車遊香港 — 露營・燒烤・釣魚・沙灘自駕地圖

用**真香港地圖＋官方開放數據**搵周末去處的靜態 Web App（PWA）：
一張 Leaflet 地圖顯示全港 181 個地點，逐個計「最近停車場／泊完行幾遠／有冇廁所涼亭」，
睇運輸署即時車位、香港天文台即時天氣警告，去到可以 GPS 打卡、儲徽章同郊野公園印章。

線上：`https://seraphine55555.github.io/cartrip/`

![手機首頁](shots/mobile-home.png)

## 玩法／功能

- **地圖**：OSM 地圖磚 + marker clustering（低 zoom 顯示數量，撳入去散開）；手機底部 sheet、桌面右側 panel。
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
  - 運輸署「停車場空置車位」：詳情頁顯示最近參與停車場嘅時租車位（私家車／客貨車），其他車種有數就列出。
  - 香港天文台：溫度／濕度／生效警告一覽（撳天氣 pill）。
- **打卡遊戲**：進度存 `localStorage`（`cartrip.progress.v1`），唔上傳、無後端。
  - GPS 打卡：`getCurrentPosition`，直線距離 ≤ `min(800m, max(350m, 定位誤差))` 先算 GPS 實地驗證。
  - 太遠會被拒（顯示距離）；定位唔到／未授權可選「手動打卡」，會標明「未經 GPS 驗證」。
  - 16 個徽章（類別、累積、郊野公園、GPS 實地）＋ 22 個郊野公園印章。
  - 收集頁顯示進度條、徽章牆、印章、最近 40 次打卡、資料來源／限制／已剔除資料、清空記錄。
- **PWA／離線**：service worker 預載 app shell＋data；OSM 磚只快取睇過嘅（上限 450 張）；離線 reload 仍可睇地圖、開詳情、打卡；地圖磚失敗時自動轉用**民政事務總署 18 區界**做底圖。
- **無障礙／版面**：按鈕有 aria-label、modal 有 role=dialog、可鍵盤 Esc 關閉、手機 390px 無橫向 overflow、5 個類別 chip 一屏放得落。

## 資料來源（全部公開）

| 資料 | 來源 | 備註 |
|---|---|---|
| 露營地點 | 漁護署 `AFCD_Campsite.csv` | 41 個有效座標 |
| 郊野公園燒烤地點 | 漁護署 `AFCD_Barbecue_Site.csv` | 155 個場地 → 按官方「燒烤地區」合併 49 點；Easting/Northing 用 EPSG:2326 → WGS84（pyproj） |
| 康文署燒烤場 | `facility-bbqs.json` | 45 行 → 44 有效（見下） |
| 泳灘 | `facility-beaches.json` | 42 |
| 廁所／涼亭／遊客中心 | 漁護署 CSV | 168／289／8 |
| 釣點＋停車場 | OpenStreetMap Overpass | OSM 使用者資料，非官方 |
| 即時空位 | 運輸署 `vacancy_all.json` | 參與停車場 566 個（P＝私家車／客貨車、M＝電單車…；HOURLY／A 實際數／B 有位冇數／C 關閉） |
| 天氣／警告 | 香港天文台 Open Data API | `rhrread`／`warnsum`／`warningInfo` |
| 18 區界 | 民政事務總署 | 簡化（Douglas–Peucker 0.00045°）做離線底圖 35KB |

授權／條款：data.gov.hk 開放數據條款、OSM ODbL（© OpenStreetMap contributors）、HKO 開放數據條款。
免責：本 App 非官方；資料可能滯後；出發前查漁護署／康文署最新公告及現場路牌。停車場直線距離唔代表實際路線。

### 由原始資料重建

```powershell
cd hub\cartrip
# 1) 下載原始檔到 tools\_raw（可重跑；Overpass 有 rate limit）
C:\Users\Administrator\.local\bin\python3.11.exe tools\fetch_sources.py
# 2) 整理 data\*.json（要 pyproj；已裝喺 playwright-venv）
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe tools\build_data.py
# 3) 數據＋瀏覽器驗證（自起 http.server，約 1–2 分鐘）
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe tools\verify.py
```

> `tools/build_data.py` 需要 `pyproj`（playwright-venv 已安裝；本機另一個 python3.11 冇）。
> 只改前端時唔需要重建 data；改完前端記住升 `sw.js` 嘅 `VERSION`（例如 `cartrip-v0.1.1`），否則舊用戶會繼續食 cache。

### 數據處理時剔走嘅兩筆（meta.json 有記錄）

1. 康文署燒烤場「銀鑛灣瀑布花園」：來源 DMS 座標 `113-99-128 / 22-27-32` 分秒 ≥60，無法可靠定位。
2. OSM 釣點「渔乐园超市」：座標 22.5656,114.1437 喺 18 區界外（深圳境內）。

### 已知限制

- 釣點得 5 個（OSM 標記稀疏）；未有 Fish enJoy 魚場／公眾碼頭資料（CSDI API 要 token，漁護署 Fish enJoy PDF 連結失效）。
- 「最近停車場」係直線距離，未計實際行車路線、山路、封路；OSM 停車場未必齊（尤其郊野公園小型停車場）。
- 未接入漁護署「已關閉設施」名單；露營／燒烤場可能維修或關閉。
- 未有行車時間／導航（「帶我去」開 Google Maps）。
- 進度只存一部機；清除瀏覽器資料會冇；未有備份／匯入。

## 驗證

`tools/verify.py` 最近一次：**79 PASS / 0 FAIL / 0 WARN**（包含數據對數 30 項、手機流程、打卡守衛、離線、桌面）。
會自動寫截圖到 `shots/`。網絡唔通時天氣／即時車位會降級成 WARN，唔算產品失敗。

覆蓋重點：
- 官方原始檔 ↔ `spots.json` 數目對賬；座標、行政區、id、必要欄位。
- 類別／地區／`泊車 ≤1 公里` 篩選數目（由 data 反推，唔寫死）。
- 詳情 → 運輸署即時車位 → GPS 打卡 → reload 持久化 → 收集頁徽章／印章 → 重設。
- 太遠被拒（唔記錄）；定位被拒 → 手動打卡標明未驗證。
- Service worker 控制、offline reload、天氣誠實降級、區界 fallback。
- 桌面 1280×800 右側 panel、收集頁留地圖欄、無橫向 overflow。

變異測試思維（手動試過）：拆掉 GPS 距離閘 → 遠距離打卡會成功（測試「太遠被拒」會紅）；
拆掉 loading/`查緊` 更新 → TD 段落停留「查緊」；把 SW 註冊改返 `load` listener → 測試間中永遠等唔到 SW（之前真係捉到呢個 bug）。

## 部署

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File hub\scripts\deploy-cartrip.ps1
# 等 ~60 秒後
C:\Users\Administrator\.dsh\tools\playwright-venv\Scripts\python.exe hub\cartrip\tools\verify.py --url https://seraphine55555.github.io/cartrip/index.html
```

部署腳本只 mirror `hub\cartrip`（排除 `tools\_raw`、`tools\_shots`、`_*.py`）去暫存 clone，只 stage `cartrip/`，
唔會郁門戶根目錄或其他 app。

## 檔案

```
hub/cartrip/
  index.html, style.css, app.js, sw.js, manifest.webmanifest
  vendor/            Leaflet 1.9.4（BSD-2）＋ Leaflet.markercluster 1.5.3（MIT）
  data/spots.json    181 個地點（85KB）
  data/basemap.json  18 區界（35KB，離線 fallback）
  data/meta.json     計數／來源／備註／剔除名單
  icons/             192/512/maskable/180
  shots/             verify.py 出嘅截圖
  tools/fetch_sources.py, build_data.py, make_icons.py, verify.py
  tools/_raw/        原始下載（本地 only，唔部署）
```

## 下一步（未做）

- 釣點資料升級：漁護署 Fish enJoy 名單／公眾碼頭座標。
- 出車前「封路／關閉設施」提示（漁護署 Closed country parks facilities 資料集）。
- 真步行路線（OSM footpath routing）取代直線估算。
- 分享成績卡（WhatsApp 圖）＋加去門戶 hub 首頁（`apps.json` 未加，因為門戶而家係 learning apps 系列，未定位置）。
- Android WebView APK（沿用 hub 其他 app 嘅流程）。
