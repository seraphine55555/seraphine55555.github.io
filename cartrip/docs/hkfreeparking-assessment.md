# HK泊車優惠（hkfreeparking.com）資料評估

- 日期：2026-12-27
- 目的：評估可否參考 hkfreeparking.com 的停車場資料加入「車遊香港」資料庫
- 結論：**可以作為「索引／線索」，但唔建議直接把 318 頁資料大量抄入 app。** 建議先用官方一手資料（A）＋加外部連結（C），同時向 BSV Technology 攞書面許可（B）。
- **2026-12-27 決定（v0.4.3）**：已實施 A＋C 第一批——以該站做索引，核實並加入 11 個大型商場官方泊車頁（14 個停車場：ifc、海港城 P1／P3／P5／P6、又一城、朗豪坊、太古城中心、荃新天地、K11 MUSEA、K11 Art Mall、The ONE、太古廣場、時代廣場）；每筆加官方泊車頁連結及「HK泊車優惠（第三方）」連結，搜尋 0 結果加外部連結。**冇複製該站收費／優惠／描述／文章**。B（書面許可）未申請，訊息草稿見 [hkfreeparking-permission-request.md](hkfreeparking-permission-request.md)。

## 1. 網站提供啲乜

- 首頁自稱「全港 **332** 個停車場時租及消費免泊比較」；`sitemap.xml` 列出 **318** 個 `/parking/<slug>` 頁（2026-12-27 讀取）。兩個數字有出入，唔好單憑首頁數字。
- 每個停車場頁（抽樣 WOO 嘉湖、ifc mall、T Town South、時代廣場、海趣坊、海港城）有：
  - 中文名、英文名、地區（例如 新界·天水圍）
  - 地址、Google Maps 導航座標
  - 平日／假日時租（例如 WOO 嘉湖：平日 $19/小時、假日 $22/小時）
  - 消費免泊門檻、免泊時數、適用日（例如 平日消費滿 $200 → 1 小時、$400 → 2 小時；假日 $300 → 1 小時、$500 → 2 小時）
  - 「更新」日期（係人手最後修改日期，唔係即時查證）
  - 「🔗 查看詳情」→ 連去佢參考嘅商場／營辦商官方頁
  - 部分有 EV 充電標示
- 抽樣「查看詳情」官方來源：
  - WOO 嘉湖 → `fortunemalls.com.hk/tc/events/7/1`
  - ifc mall → `ifc.com.hk/tc/mall/parking/`
  - T Town South → `linkhk.com/tc/parking/3304`
  - 時代廣場 → `timessquare.com.hk/zh-hant/happenings/...`
  - 海趣坊 → `tuenmunmtrmalls.com/tch/promotions/tmfreepark`
  - 海港城 → `harbourcity.com.hk/tc/explore-hc/services-facilities/parking/`
- 技術上：Next.js 頁面，HTML 已包含主要內容（`modal-hourly`／`hourly-item`／`modal-offer-item`／`offer-type-weekday|holiday`），唔使登入、唔使內部 API，純 HTTP 可以抽到。但**欄位格式只係佢哋自己整理嘅版本**，唔等於官方原文；複雜條款（只限晚市、餐飲、會員、單據張數等）壓縮成「適用日／消費額／免泊時數」後，備註未必齊。
- 官方來源網域好分散；抽樣時 `linkhk.com`（領展）對本機請求回 **HTTP 403 Cloudflare**，所以「逐個官網自動抽」唔一定自動化到全部。

## 2. 授權／條款原文

- `robots.txt`：`User-agent: *` → `Allow: /`，並有 `Sitemap: https://hkfreeparking.com/sitemap.xml`。**robots 允許 ≠ 授權使用內容。**
- [使用條款](https://hkfreeparking.com/terms)（最後更新 2026-12-09）第 5 節「知識產權」原文：
  > 本網站嘅文章、編排及設計屬 BSV Technology Limited 所有。歡迎連結至本網站；未經許可，請勿大量複製或自動抓取本網站內容作商業用途。
- [關於我們](https://hkfreeparking.com/about)：由 BSV Technology Limited 開發及營運；「以人手整理各商場及公眾停車場嘅收費同優惠資料」；與商場／停車場營辦商無從屬關係；「更新」日期係資料記錄日期，唔保證當日有效。
- [資料整理方法](https://hkfreeparking.com/guides/how-we-collect-and-verify-parking-data)：主要根據營辦商／商場公開資訊人手整理；每頁「查看詳情」連去來源；唔提供即時空位或充電樁狀態；唔會將未有記錄寫成「冇優惠」。
- 冇 CC 授權、冇 open data licence；內容版權屬 BSV Technology Limited。

## 3. 合規判斷

- **唔可以直接 bulk scrape／複製 318 頁入 app**：版面、文章、編排同資料整理係佢哋版權；使用條款明文話未經許可唔好大量複製或自動抓取作商業用途。香港冇「純事實唔受保護」嘅簡單一刀切，成批 318 筆＋佢哋整理嘅消費免泊欄位／備註係佢哋嘅編輯成果。
- 我哋個 app 目前係免費、冇廣告、非商業，但「非商業」係需要個案判斷嘅抗辯，唔係清晰許可；而且「大量複製」本身就同佢哋條款有張力。**唔應該當呢個站係 open dataset。**
- 因此：**先用佢做索引用途（發現場名＋官方來源 URL），收費／優惠／地址只從官方一手頁面核實；或者攞書面許可。**

## 4. 可行方案

### A. 只用索引＋官方一手資料（建議）
- 由 hkfreeparking 頁／sitemap 發現 318 個場名單同「查看詳情」官方 URL；**唔抄佢收費表、備註、FAQ、試算**。
- 逐個去商場／營辦商官網抽事實欄位（時租、消費免泊、地址、座標、電話、EV），每筆來源標「官網資料（建置時）」＋官方連結＋資料日期；複雜條款只摘錄官方原文要點，唔自行壓縮成容易誤導嘅數字。
- 先做香港人最常用、我哋仲未收錄嘅大型商場（例如 ifc、海港城、時代廣場、新城市廣場、又一城、apm、圓方、朗豪坊、領展 T Town 等）；每批 20–40 個，分批驗證。
- 限制：官網格式各異、部分有反爬（linkhk.com 403）；要逐個寫 parser／人手核對；時間較長，但來源最乾淨、可以長期維護。

### B. 向 BSV Technology 攞書面許可（可同步做）
- 明確講：非商業、免費 app、註明「資料整理：HK泊車優惠（hkfreeparking.com）」＋每筆連返佢哋個停車場頁、只取事實欄位、唔複製文章／相片／設計、每月或每季更新、可隨時下架。
- 有書面許可就可以匯入 318 場（時租／消費免泊／EV／地址／座標／更新日），app 標明三方整理＋「以商場最新公布為準」。
- 未批之前唔做。可以幫你草擬查詢訊息，由你透過佢哋聯絡表格／Threads @bsv_tech 發出。

### C. 只加外部連結（即刻可做、零複製風險）
- 泊車模式搜尋 0 結果／詳情加「去 HK泊車優惠 睇呢個場嘅收費同消費免泊」連結；app 唔儲存佢哋數據。
- 對用戶有用，但唔會令我哋資料庫增加 318 場。

## 5. 建議

**A＋C 先做，B 同步問。** 唔好因為 robots Allow 就整站抄；亦唔好未經許可下載 318 頁入資料庫。

## 6. 待你決定

1. 同意用 **A（官網一手）＋C（外部連結）**，我先揀第一批 20–40 個大型商場開始？
2. 想唔想我幫你草擬一封向 BSV Technology 申請非商業使用許可嘅訊息（你自己 send）？
3. 定係你確認 app 係非商業用途、接受條款風險，並要求我直接匯入 hkfreeparking 318 場事實資料（我會註明出處＋每頁連結＋「以官網為準」）？呢個我會先再提醒風險，但由你決定。
