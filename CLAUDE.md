# Star Citizen 公會工具 — Claude Code 專案指令

## 專案概覽

Star Citizen 公會工具網站：玩家頁（艦長室、資料庫、規劃工具、新聞）與管理後台。Flask API + Vue 3 SPA，含 JWT 驗證、角色權限、操作日誌、Rate Limiting、Celery 排程同步遊戲資料。

- **後端入口**：`run.py`（開發）、`gunicorn.py`（生產）
- **排程任務**：`celery_worker.py`（Celery Worker + Beat）
- **前端**：Vue 3 SPA，編譯後由 Flask 的 `/admin/` 路徑提供服務
- **資料庫**：MongoDB（全部資料）、Redis（Rate Limiting + Celery Broker）
- **部署**：Docker multi-stage build + docker-compose（nginx + api + web + worker + beat + mongo + redis；mysql 需 --profile mysql 才啟動）

## 介面文字原則（使用者要求，務必遵守）

- **不要在畫面上主動加使用說明**：提示文字、FieldHint、頁尾註解、「到某處去做某事」這類引導句、
  空狀態裡的操作指引都不要加。需要時使用者會明確要求再加。
- 只保留必要的狀態訊息（載入中、讀取失敗、查無結果、送出結果）與欄位標籤，而且要短。
- 程式碼裡的註解不受此限（那是給維護者看的，不是畫面文字）。
- **玩家頁面不要用超連結樣式，一律用按鈕**：重新整理、刪除、清除、重試、展開這類操作用
  `<button class="btn btn-sm btn-primary">`（依操作換成下面的有底色 class；不要 `btn-link`、不要虛線底線的文字連結）；
  可點的名稱（例如藍圖名稱開解鎖任務）也做成按鈕；要開新頁的外部網址、換頁用
  `<a>`／`<RouterLink>` 但加上 `btn` 樣式，看起來是按鈕。
  按鈕一律用有底色的 Bootstrap class（不要 outline），依操作種類選：重新整理／重試／換頁／
  開網址 `btn-primary`、清除類 `btn-warning`、刪除／移除 `btn-danger`、新增 `btn-success`、
  查看／編輯（配件網址、材料、可點的藍圖名稱）`btn-info`、取消 `btn-secondary`。
- **玩家頁面的底色一律搭配網站主題**，不要直接用 Bootstrap 原色（亮青、亮黃那種）：
  - 上面那幾個 `btn-*` 在 `.scifi-page` 裡已經由 `frontend/src/assets/scifi-theme.css` 改成主題色
    （primary＝主強調色實心、info＝主強調色淡底、warning＝次要強調色淡底、danger／success＝
    紅／綠淡底、secondary＝中性面板色），照常用 class 即可，不要另外寫死顏色。
  - 自訂的區塊（卡片、列表、下拉）底色／邊框／文字用 `--sf-*` 主題變數（`--sf-panel`、
    `--sf-panel-2`、`--sf-border`、`--sf-accent`、`--sf-accent-2`、`--sf-text`、`--sf-text-strong`…），
    這樣換強調色、切亮底模式都會跟著變；可重複用的樣式放在 `scifi-theme.css`（例如蜂巢式下拉
    `.sf-tree-*`）。
  - 玩家頁的字不要太小：主要內容至少 1rem，次要資訊約 .9–.95rem，避免整片 `small`。
- **玩家頁的資料列表一律同一種外觀**（比照艦隊的登記船艦資料／藍圖的登記藍圖資料）：
  `<div class="card scifi-card"><div class="card-body p-0"><div style="overflow-x: auto">`
  包 `<table class="table table-hover align-middle mb-0">`，表頭 `<thead class="table-light">`，
  第一欄 `ps-3`、最後一欄 `pe-3`；名稱欄是「中文（`fw-semibold`）＋英文（`small text-muted`）」；
  不要用 `table-sm`、儲存格不要整欄 `small`。「查詢持有資訊」的持有者結果也一樣（見下）。
- **玩家頁的搜尋／篩選區塊一律加 `.sf-search`**（卡片直接加在 card 上；只是一排欄位的加
  `.sf-search sf-search--inline`）：比一般卡片亮一階、欄位字放大，樣式在 `scifi-theme.css`，
  不要在各頁另外寫搜尋欄位的顏色／字級。
- **玩家頁「查詢持有資訊」（原「查詢」）是一個區塊、一張整合列表**：一張搜尋卡（名稱、玩家兩個共同條件＋「種類」全部／物品／藍圖／船艦
  按鈕，按鈕上有數量；選了單一種類才出現它專用的條件——物品：類型＋星系／行星／地點；藍圖：類型；船艦：類型／尺寸／廠商／角色，換種類時清掉
  其他種類的專用條件），下面一張表把物品／藍圖／船艦混在一起（外觀同「艦隊」的我的艦隊；欄位：名稱、種類、類型、尺寸、廠商、載貨、持有人數、
  數量），不屬於那一類的欄位留空（手機卡片上空的欄位整格不顯示）。最後一欄「詳細」展開持有者小表（物品：持有者×放的地點；藍圖：持有者＋
  Discord；船艦：持有者＋Discord＋艘數＋配件網址）。名稱打字就當三類共同的關鍵字；從候選選定某個東西時它那一類改用精確值。沒條件都列出全部；
  條件記在網址（`k`、`q`、`pk`／`pid`／`pn`、`p`、`i_*`／`b_*`／`f_*`），工具列有「複製連結」。
- **玩家頁按按鈕在列表上方展開的區塊一律包 `.sf-drawer`**（標題用 `.sf-drawer__title`）：淡強調色底＋邊框，
  跟下面的主列表區分開來，樣式在 `scifi-theme.css`。
  展開的開關按鈕和「重新整理」放在分頁最上面的 `.sf-toolbar`（展開區塊之上），不要放在列表旁邊。
- **玩家頁「倉庫」「藍圖」「艦隊」每個分頁只有一張共用搜尋卡**（放在 `.sf-toolbar` 下面）：同一組條件
  同時篩主列表跟展開的區塊（倉庫：物品名稱＋物品類型＋拆解材料＋星系／行星／地點 → 物品庫存＋庫存紀錄，名稱＋類型＋拆解材料也帶給物品資料（拆解資訊在藍圖的 dismantle_returns，靠 output_item_uuid 對到物品，`/blueprint/master/dismantle-items`）；藍圖：名稱＋類型 → 我的藍圖＋
  登記藍圖資料；艦隊：名稱＋取得方式＋類型／尺寸／廠商／角色 → 我的艦隊＋登記船艦資料）。展開的區塊不要再放自己的名稱／類型篩選，
  元件改吃父層傳進來的條件（`filters`／`sharedFilters` prop），只留該區專用的選項（例如「只看預設可用」）。
  例外：倉庫的「商品購買地點」（CommodityBuyFinder）選的是 UEX 商品不是倉庫物品，勾選商品就是工具本身，保留自己的條件卡。
- **玩家頁手機／平板**（方案見專案文件「星際公民工具-玩家頁手機平板UI方案」）：判斷一律用 `composables/useBreakpoint.js`
  （寬度＋`pointer: coarse`，不看 User-Agent；手機 < 768、平板 768–1199）。列表表格加 `.sf-stack`，每個 td 帶 `data-label`，
  名稱欄 `.sf-stack__title`、按鈕欄 `.sf-stack__actions`、勾選欄 `.sf-stack__check`，列內展開的 tr 加 `.sf-stack__detail`
  （手機變底部面板，裡面放 `.sf-stack__sheet-head` 關閉列）；手機另放 `SortSelect` 排序下拉。次要欄位用
  `d-none d-md-table-cell`／`d-lg-table-cell` 在平板藏起來（手機卡片照樣顯示）。搜尋卡名稱以外的條件包 `SfFilterSheet`
  （手機收進「篩選」底部面板）。工具列按鈕文字包 `.sf-btn-text`、按鈕加 `aria-label`。批量操作列加 `.sf-sticky-bar`
  （手機上由 `scifi-theme.css` 固定在底部；元件不要再對它設 `position`／`bottom`／`z-index`）。
  自己做的底部面板（`.sf-sheet`，例如「更多」）用 `composables/useSheet.js` 的 `useSheet(openRef, sheetElRef)`
  （Esc 關閉、開啟時焦點移進面板、關閉後回到按鈕；面板加 `role="dialog" aria-modal="true" tabindex="-1"`）。
- **玩家頁超寬螢幕（21:9）**：視窗寬高比 ≥ 2.2 且寬 ≥ 1800px 時，`.sf-split` 容器（`.scifi-body` 本身，以及把搜尋卡包在裡面的
  區塊：艦隊、物品資料、查詢持有資訊）直接子層的搜尋卡（`.sf-search`，不含 `--inline`）放左欄（24rem、黏在畫面上、欄位一欄一個），
  工具列和列表在右欄（樣式在 `scifi-theme.css`）。新分頁的搜尋卡要是 `.sf-split` 的直接子層才吃得到；包在別的容器裡就給那個容器加 `.sf-split`。
- **玩家頁共用元件／class**（樣式在 `scifi-theme.css`，不要各頁另寫）：
  - 狀態：`SfState`（`loading`／`error`／`empty`／`emptyText`／`loadingText`，`@retry`）——文字一律「載入中…」「重試」。
  - 分頁：`SfPager`（`total`／`offset`／`limit`／`loading`，`@page(newOffset)`；後台頁加 `admin` 變 outline 樣式）。
  - 標籤膠囊 `.sf-chip`（`--warn` 紅、`--ok` 綠、`--todo` 虛線、`--accent` 強調色；裡面的小字 `.sf-chip__state`、
    小按鈕 `btn btn-sm btn-* sf-chip__btn`）；正負數值文字 `.sf-good`／`.sf-bad`；「標籤：值」清單 `<dl class="sf-facts">`。
  - 篩選的選項、開關、級距一律用膠囊 `.sf-pill`（不用勾選框、不用 `.form-switch`；詳見下面「搜尋欄位與列表的通用格式」）。
    只有列表每一列前面沒有文字的「加入規劃」開關（航線站點、合約）維持 `.form-switch`。
  - 資料庫列表的欄位開關：`composables/useColumns.js`（`useColumns(urlPrefix, [{ key, label, locked?, hidden? }])`，
    th／td 加 `v-if="cols.show('key')"`），工具列的「欄位」按鈕（`ColumnPicker`）自動控制目前分頁的列表；沒給網址前綴
    （例如登記視窗裡的同一個元件）就全部顯示。新的資料庫列表照這樣做。
  - 藍圖的「登記」一律用 `BlueprintRegisterButton`（已登記狀態全站共用 `utils/myBlueprints.js`，登記走
    `registerBlueprints`）：任何顯示單張藍圖的地方（視窗、任務獎勵膠囊、列表）都要能直接登記，不要另寫一套。
  - 自訂下拉／浮出面板用 `.sf-popover`（項目 `.sf-popover__item`，作用中加 `.is-active`）。會同時用在後台的共用元件
    （AutocompleteField、MultiSelectFilter）底色／邊框／文字改用 `--bs-body-bg`／`--bs-border-color`／
    `--bs-body-color`（`.scifi-page` 已對到 `--sf-*`），hover／陰影用 `var(--sf-popover-hover, …)`／`var(--sf-popover-shadow, …)`
    帶後台 fallback；不要用 `--sf-*` 直接當後台 fallback（`--sf-*` 掛在 `:root`，後台也會讀到深色值）。
- **地點搜尋一律是「星系／行星／地點」三段**（`utils/locationArea.js`、`components/LocationAreaFilter.vue`；
  星系／行星查地點資料庫，後端 `Starmap.names_in`；UEX 終端用 `terminal.planet／place`）。
- **玩家頁「艦隊」只有一頁**：我的艦隊是表格（跟倉庫、藍圖一致，「詳細」展開船艦資訊；每艘的配件網址直接列在船名下面，好幾艘時按鈕前面標識別名稱或「第 n 艘」；
  「編輯」跳出視窗設數量、每一艘的識別名稱與配件網址），每艘可填
  識別名稱（`fleet.unit_names`，公開在「查詢持有資訊」：船艦列與詳細裡的配件網址按鈕標「玩家 · 識別名稱 · 配件碼」；後台列表不放）；配件網址也設在每一艘上（「編輯」視窗裡的「設置配件網址」，每條可關掉「公開」＝`private: true`，查詢持有資訊不列、只有本人與後台看得到；配件網址按鈕一律用 `btn-loadout`（次要強調色、比淡底鮮明），`fleet.unit_loadouts`；整筆的 `loadout_links` 是所有艘的合併，給互查／後台用，舊資料只有 loadout_links 的算第 1 艘）；登記船艦資料（瀏覽載具主檔＋每列「登記」按鈕＋勾選批量登記，原本的批量登記已併進來）、JSON 匯入都是工具列按鈕開跳出視窗（SfModal），不要再拆下層分頁。
  藍圖同理：「登記藍圖資料」＝遊戲藍圖資料庫瀏覽＋每列「登記」按鈕＋勾選批量登記（BlueprintMasterBrowser 傳 registeredUuids），不要再拆成兩個區塊。
  船艦價格分兩種，不要混在一起：官網現金價是 `vehicle_master.msrp`（美金），遊戲內購買價／租船價是 UEX（aUEC，`src/models/uex_vehicle_price.py`）。
- **玩家頁「配裝模擬」**（`components/LoadoutSimulator.vue`、`LoadoutSlotGroup.vue`）：換配件與所有數值計算都在前端
  `utils/loadoutCalc.js`（純函式，可用 node 直接跑），後端（`src/models/loadout.py`）只給資料；API 掛在 `/item/loadout/*`，
  不要另開頂層前綴（否則要同步改 `frontend/vite.api-prefixes.mjs` 與 nginx）。能不能裝看種類（`types`）、尺寸（min／max）
  和配件的 `required_tags`（船本身的 `tags`＋上層各格的 PortTags）。資料欄位要加就改 `src/scdata_loadout.py` 的 mapper
  再重跑「配裝」同步，不要在模型裡補。電源分配與訊號在 `utils/loadoutPower.js`（模型寫在檔頭）；改公式後用
  scunpacked 的 `ships.json` 驗證：全部開滿時耗電、EM、IR、冷卻產量要跟資料集的 `Power`／`Emission`／`Cooling` 一致。
- **玩家頁不登入可用**：遊戲資料與工具分頁不用登入；「我的」（倉庫、藍圖、艦隊）、查詢持有資訊、個人資料整頁要登入，
  工具箱裡的戰術小隊是下層分頁標 `member: true`。沒登入時 `member` 的主分頁與下層分頁整個不出現在分頁列；
  從網址或站內連結被導到會員分頁時不切過去，改跳登入視窗，登入後回到原本那頁（`MyPlayerView.vue` 的 `guestWanted`／`guestWantedSub`）。
  遊戲資料一律放「資料庫」（key 沿用 `items`）的下層分頁，公開分頁裡的「登記」類按鈕只在登入時顯示。
  工具類功能一律放「工具箱」（`toolbox`）的下層分頁，不要再開新的主分頁。
  艦長室的倉庫、藍圖、艦隊：狀態與操作在 `composables/useMyInventory.js`、`useMyBlueprintList.js`、`useMyFleet.js`，範本在
  `components/MyWarehousePane.vue`、`MyBlueprintsPane.vue`、`MyFleetPane.vue`（MyPlayerView `provide('myPlayerPage', …)`，子元件 inject 後原名使用；
  多根節點，不包外層 div，搜尋卡才會是 `.sf-split` 的直接子層）。後端對應 `app/player/inventory_view.py`、`blueprint_view.py`、`fleet_view.py`
  （跟 `view.py` 掛在同一個 `app_player`）。
  「我的」「資料庫」「工具箱」底下的內容在 `MyPlayerView.vue` 用 `activePane`（下層分頁 key）判斷，不要再寫 `activeTab === 'warehouse'`；
  分頁搬家時把舊 key 加進 `utils/playerTabs.js` 的 `LEGACY_TABS`（舊網址、後台存的順序、玩家隱藏的分頁都靠它轉）。
  新分頁要決定是哪一種：整頁要登入的在 `utils/playerTabs.js` 標 `member: true`，`MyPlayerView.vue` 的面板加 `!isGuest &&`；
  公開分頁用到的後端端點掛 `@public_api`（唯讀、不含個人或公會私有資料；每個 IP 預設每分鐘 600 次，會耗運算的另加
  `@limiter.limit`，上限常數在 `src/limiter.py`：搜尋 `SEARCH_LIMIT`、彙整／試算 `HEAVY_LIMIT`），
  並在 `tests/test_permissions.py` 的 `UNGUARDED_ALLOWLIST` 註明。公開分頁裡的「登記」類按鈕只在登入時顯示。
- 畫面上的範例值用通用的假資料（例如分享代碼寫 `abcd1234`），不要用真實的代碼或帳號。

## 搜尋欄位與列表的通用格式（玩家頁與後台共用，新頁面照這裡做）

### 區塊外觀
- **搜尋卡**：玩家頁 `<div class="card scifi-card sf-search">`（只有一排欄位的加 `sf-search--inline`）；
  後台用 `AdminSearchCard`＋`AdminSearchField`（見下）。搜尋卡一個分頁只有一張，條件同時套用到下面的列表與展開區塊。
- **半透明卡片**：玩家頁的 `.scifi-card`（搜尋卡、列表卡）是半透明的，透出背景星雲（`scifi-theme.css`「搜尋卡、列表卡半透明」）。
  - 搜尋卡多疊一層強調色淡底，比列表卡亮一階。
  - 跳出視窗（`.sfm-dialog`、自己做的 `role="dialog"`）與底部面板維持不透明，不要拿掉那兩個 `:not()`。
  - 卡片不要加 `backdrop-filter`：它會變成 `position: fixed` 子元素的定位基準，手機上的底部面板會被關在卡片裡。
  - 不要在各頁另外寫卡片底色；亮底模式（`data-sf-mode='light'`）也在同一段處理。
- **列表卡**：`card scifi-card` → `card-body p-0` → `overflow-x: auto` → `table table-hover align-middle mb-0 sf-stack`，表頭 `table-light`，
  第一欄 `ps-3`、最後一欄 `pe-3`；名稱欄用 `.sf-name`（中文 `fw-semibold`＋英文 `.sf-name__en` 換到第二行），
  每個 td 帶 `data-label`（手機變卡片）；排序用 `SortTh`（手機另放 `SortSelect`）、狀態 `SfState`、分頁 `SfPager`。
- **黏在頂端的東西**（超寬螢幕左欄搜尋卡、配裝側欄、品質面板…）的 `top` 一律用 `var(--sf-sticky-top)`
  （工具列＋主分頁列＋下層分頁列，`MyPlayerView` 的 `trackStickyHeights` 量好寫進來）再加一點間距，不要寫死高度。
  比畫面高的黏頂區塊加 `max-height: calc(100dvh - var(--sf-sticky-top) - …)` 與 `overflow-y: auto`。
- **回到頂部**：長頁面放 `<SfBackToTop />`（右下角，捲超過約一個畫面高才出現，手機避開底部導覽列）。
- **跳出視窗**：一律 `SfModal`（手機全螢幕、寬度用 `width` prop）。從表格列、或可能已經在別的視窗裡的元件開視窗時，
  `<Teleport to="body">` 外面包 `<div class="scifi-page xxx-host">`（才吃得到主題）；`body > .scifi-page` 已在主題設成
  `display: contents`，不會佔版面（少了它，每一列都會在頁尾下面多出一個畫面高的空白）。

### 搜尋欄位
- 每格上方是欄位名稱（跟列表欄位名稱一致），下面是輸入元件；名稱搜尋打字停 300ms 才查。
- **選項多的多選**：`MultiSelectFilter`（`block`，選項多加 `searchable`；有分組用 `group`）。
- **選項少的多選**（≤ 4 個，沒有分組）：同一個 `MultiSelectFilter` 會自動直接列出膠囊按鈕（`inline-max` 調門檻），不用另寫。
- **選項會跟著其他條件變動的清單不要變膠囊**（例如選了星系之後的行星、地點，選了類型之後的子類型）：選項剛好變少時維持下拉，
  版面才不會跳來跳去。這種清單加 `searchable`（有 `searchable` 的 `MultiSelectFilter` 一律是下拉），或明確給 `:inline-max="0"`。
- **單選「全部／A／B」**：`SfChoice`（`:options="[{ value, label, count? }]"`），點一下選、再點一次取消＝全部（空字串）。
  選項超過 5、6 個的單選（例如商品「屬性」）維持下拉 `<select>`。
- **單一條件的開關**（「只看買得到」「只看有藍圖」「只看沒有中文」）：`SfToggle`（`v-model` 布林）。不要用勾選框。
- **數值範圍**（價格、貨物量…）：`SfRangeFilter`——雙頭拉條（預設對數刻度，`utils/rangeScale.js`）＋最低／最高雙輸入框（含單位）
  ＋預設級距膠囊；`v-model` 是 `{ min, max }`，空字串＝那一邊不限。只有下限的用 `single`。
  好幾種貨幣的價格：先用膠囊選貨幣，選了哪幾種就出現哪幾條範圍（條件之間 AND；`utils/uexCommodity.js` 的
  `PRICE_CURRENCIES`、`emptyVehicleRange`、`vehicleRangeParams`、`vehicleRangeCount`）。
- **膠囊樣式 `.sf-pill`／`.sf-pills`** 在 `scifi-theme.css`，只有一套 class、兩種外觀：
  - 後台：淺色底、選中是 Bootstrap 主色實心。
  - 玩家頁（`.scifi-page`）：主題強調色，選中加外框光暈。
  - 選項、開關、級距都是這一個 class，不要各頁另寫按鈕樣式。
  - 數量用 `<span class="sf-pill__count">`。
  - 一排膠囊當成一個欄位時加 `.sf-pills--field`，高度跟旁邊的輸入框對齊。
- **手機**：名稱以外的條件包 `SfFilterSheet`（手機收進「篩選」底部面板，按鈕上有已套用數）；觸控時膠囊、拉條圓點自動放大到 44px。
- **超寬螢幕**：搜尋卡要是 `.sf-split` 的直接子層，才會放到左欄並黏在畫面上（見上面「玩家頁超寬螢幕」）。
- **後台搜尋卡**：
  - 容器用 `AdminSearchCard`（`:active` 控制「清除篩選」，`@clear`）。
  - 欄位用 `AdminSearchField`（`label`／`for-id`，名稱搜尋加 `wide`）。
  - 欄位自動換行、寬度一致、標籤對齊在同一條線上；裡面是膠囊的欄位照內容寬。
  - 不對應列表欄位的開關（例如「只看沒有中文」）放 `#options` slot（下面一排），筆數放 `#summary`。
  - 範圍拉條等玩家頁元件可以直接用，搜尋卡已把 `--sf-accent`／`--sf-border` 換成後台色。
  - 玩家頁有的篩選功能，後台對應的列表也要有（例如艦船的價格／貨艙範圍）。

## UI 規則（可用性與無障礙，配色維持現有主題）

- **操作結果用 toast**：`import { toast } from '@/utils/toast'`，`toast('已儲存')`、`toast(msg, 'warning'|'danger'|'info')`
  （也接受 `'alert-success'` 這種舊寫法）。畫面在 `components/SfToaster.vue`（掛在 `App.vue`，玩家頁用科幻配色、後台用後台主題）。
  不要再在元件裡放 `<div v-if="message" class="alert">`＋自己的計時器。
  **例外**：表單欄位填錯、要使用者修正的錯誤，留在表單裡、欄位旁邊（`alert-danger` 或 `invalid-feedback`），不要只跳 toast；
  設定卡片的寫法是錯誤留在卡片、成功轉成 toast（見 `PlayerTabOrderCard.vue` 的 watch）。
- **字級**：玩家頁用 `scifi-theme.css` 的 6 級變數 `--sf-fs-xs|sm|base|md|lg|xl`（.8／.9／1／1.1／1.35／1.6rem），
  內文行高 `--sf-lh-body`（1.5）。新樣式不要再寫 `.95rem`、`1.08rem` 這種零碎值（圖示大小、`em` 相對值不在此限）。
- **強調色的用法**：主強調色（`--sf-accent`）只給主要動作與目前位置（作用中的分頁、主按鈕、focus）；
  次要強調色（`--sf-accent-2`）固定表示編號、未儲存、需要注意。一個區塊只放一個實心主按鈕，其他用外框或文字按鈕。
  狀態不能只靠顏色：成功／警告／錯誤要同時有圖示或文字（例如「重複」「超過」「未註冊」）。
- **鍵盤 focus**：全站有統一的 `:focus-visible` 外框（主強調色 2px，在 `scifi-theme.css` 最後一段），
  元件不要寫 `outline: none` 蓋掉；自訂的可點元素用 `<button>` 或加 `tabindex="0"`＋`role`。
- **Bootstrap 只編譯用到的元件**（`frontend/src/assets/bootstrap-subset.scss`）：dropdown、accordion、pagination、
  toasts、tooltip、popover、carousel、offcanvas 等沒有編譯進來；真的要用就在那個檔案加回對應的 `@import`。
- **觸控 44px**：`pointer: coarse` 時按鈕、分頁、輸入框、工具列按鈕最小 44×44px（`scifi-theme.css` 最後一段）。
  新的可點元件如果不是 `.btn`／`.form-control`，自己在 coarse 斷點補 `min-height／min-width: 44px`。
- **減少動態效果**：CSS 動畫與轉場在 `prefers-reduced-motion: reduce` 時統一關掉；
  JS 捲動用 `utils/motion.js` 的 `scrollBehavior()`，不要寫死 `behavior: 'smooth'`。

## 中文化（翻譯）原則（使用者要求，務必遵守）

- 全站中文化**只有一個來源**：資料庫 `sc_translations`（見 `src/models/translation.py`）。
  英文（主語言）來自 scunpacked-data 的 `labels.json`，繁中來自社群翻譯包
  cosmo-chang-1701/sc-translation-pack，跟著資料同步排程更新；結構以英文為主、
  每個語言一個欄位（`text.en`、`text.zh-TW`…），之後可以加其他語言。
- 需要中文化的地方一律先從本地資料庫查：後端用 `src/sc_zh.py` 的查詢函式（沒有合適的就在
  那裡新增一個），前端用 `frontend/src/utils/translations.js`。**不要再另外做 JSON 對照表**。
- 翻譯包沒有、必須人工補的條目放 `src/data/sc_translation_manual.json`（同步時寫進同一張表，
  source=manual，不會被翻譯包覆蓋）；翻譯包有的一律以翻譯包為準。
- **有對應中文就優先顯示中文**（全站一致）：名稱、類型、標題這類顯示文字，翻譯資料庫查得到中文就顯示中文
  （英文放第二行 `.sf-name__en` 或括號），查不到才顯示英文；不要因為主檔的 `name_zh` 是空的就直接顯示英文。
  - 主檔（`item_master` 等）的 `*_zh` 是同步當下的快照，可能比翻譯資料舊或沒對到：讀取時 `*_zh` 是空的，
    再用英文名稱查一次（後端 `sc_zh.item_name_zh`、`vehicle_name_zh`…；`translation.by_english_name` 涵蓋
    `item_Name*` 以外各種「…_Name」名稱 key，例如維克洛的人情 `TheCollector_Coin_Name`、商品 `items_commodities_*`）。
  - 跨資料表顯示同一個東西時（例如維克洛交易的標題＝任務），用翻譯同步後會重新比對的那一份（任務主檔的 `title_zh`），
    不要用自己存的舊快照。
  - 新功能上線前檢查畫面上還有沒有「翻譯包明明有中文卻顯示英文」的地方，有就補查詢，不要留到使用者回報。
- 例外：玩家頁「中文轉碼」的字典（社群 chsc-tw 的 textinput.txt，聊天輸入用的「中文字 ↔ @代碼」）是
  **字元編碼表、不是翻譯**，不放 `sc_translations`，另外快取在 `chat_code_dictionary`（見 `src/models/chat_code.py`）。

## 目錄結構速查

```
Template-PythonFlaskAPI/
├── run.py              ← 開發入口（自動初始化 SECRET_KEY、admin 帳號）
├── gunicorn.py         ← 生產 WSGI 設定
├── celery_worker.py    ← Celery Worker / Beat 入口
├── requirements.txt    ← Python 依賴
├── conf/               ← 設定（config.ini、config.py、nginx/）
├── app/                ← Flask Blueprint 路由
│   ├── auth/           ← /auth/login, /auth/refresh, /auth/me
│   ├── user/           ← /user/ CRUD + /user/templates/ CRUD
│   ├── log/            ← /log/ 操作日誌
│   ├── admin/          ← /admin/ 靜態 SPA
│   └── docs/           ← /docs/ 說明文件
├── src/                ← 核心模組
│   ├── __init__.py     ← config.ini 讀取，匯出所有設定值
│   ├── mongo.py        ← MongoDB 連線 + ensure_indexes()
│   ├── redis_client.py ← Redis 連線
│   ├── limiter.py      ← Flask-Limiter（Redis 後端）
│   ├── celery_app.py   ← Celery 實例（Redis DB 1 作為 Broker）
│   ├── permissions.py  ← @require_role 裝飾器
│   └── models/         ← 資料模型（user, user_template, log）
├── tasks/              ← Celery 任務
│   ├── __init__.py     ← 匯入所有任務（讓 autodiscover 生效）
│   ├── celeryconfig.py ← Beat 排程設定（timezone、beat_schedule）
│   └── scheduled.py    ← 範例排程任務（日誌清理、健康檢查）
├── frontend/           ← Vue 3 前端原始碼
│   └── src/
│       ├── api/        ← API 呼叫工具（apiFetch + userApi + logApi）
│       ├── stores/     ← Pinia 狀態（auth, theme）
│       ├── views/      ← 頁面（Login, Users, Logs, Settings）
│       └── components/ ← 共用元件（UserModal, TemplateModal, ConfirmModal）
└── docker/             ← Dockerfile + 資料庫持久化目錄
```

---

## 架構擴充評估

| 擴充方向 | 難度 | 原因 |
|----------|------|------|
| 新增 API 模組 | **容易** | Blueprint pattern 清晰，照既有 6 個模組範例即可 |
| 新增 MongoDB 模型 | **容易** | `src/models/` 結構固定，照 user.py / log.py 複製 |
| 新增前端頁面 | **容易** | Vue Router + Pinia 已到位，照 views/ 範例複製 |
| 新增排程任務 | **容易** | 在 `tasks/` 加任務檔，在 `celeryconfig.py` 加一行排程即可 |
| 新增角色（RBAC）| **中等** | 需改 `src/models/user.py` 的 ROLES + permissions.py |
| API 版本控制 | **中等** | 需建 `app/api/v1/` 結構並統一 Blueprint 前綴 |
| 新增背景任務 | **中等** | 需引入 Celery，Redis 已在位可直接作為 Broker |
| WebSocket | **較難** | 需換 Gunicorn worker class（gevent）並新增 SocketIO |

---

## 新增 API 模組

### 1. 建立 Blueprint 目錄

```
app/<feature>/
├── __init__.py   ← 空檔（讓 Python 識別為 package）
└── view.py       ← 路由定義
```

### 2. `app/<feature>/view.py` 範本

```python
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity
from src.permissions import require_role
from src.limiter import limiter
from src.models.log import Log

app_feature = Blueprint('app_feature', __name__)


@app_feature.route('/', methods=['GET'])
@jwt_required()
def list_feature():
    return jsonify({'success': True, 'data': []})


@app_feature.route('/', methods=['POST'])
@jwt_required()
@require_role('admin')
@limiter.limit('20 per minute')
def create_feature():
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': '缺少請求參數'}), 400

    username = get_jwt_identity()
    Log.create(username, 'create_feature', detail=str(data))
    return jsonify({'success': True}), 201
```

### 3. 在 `app/__init__.py` 註冊

```python
from app.feature.view import app_feature
# 在 create_app() 內加入：
app.register_blueprint(blueprint=app_feature, url_prefix='/feature')
```

### 4. 若有前端需求，在 `frontend/vite.config.js` 的 dev proxy 加入

```js
server: {
  proxy: {
    '/feature': 'http://localhost:5000',
    // ... 其他既有路徑
  }
}
```

---

## 新增 MongoDB 模型

```python
# src/models/feature.py
from datetime import datetime
from src.mongo import get_db


class Feature:
    COLLECTION = 'features'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def create(cls, name: str, **kwargs) -> str:
        result = cls._col().insert_one({
            'name': name,
            'created_at': datetime.utcnow(),
            **kwargs,
        })
        return str(result.inserted_id)

    @classmethod
    def find_all(cls) -> list:
        return list(cls._col().find({}, {'_id': 0}).sort('created_at', -1))
```

若需要索引，在 `src/mongo.py` 的 `ensure_indexes()` 加入：

```python
db['features'].create_index('name', unique=True)
db['features'].create_index([('created_at', DESCENDING)])
```

---

## 新增前端頁面

### 1. 建立 View 元件

```
frontend/src/views/FeatureView.vue
```

```vue
<template>
  <div>
    <h4>功能標題</h4>
    <!-- 頁面內容 -->
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'

const items = ref([])

onMounted(async () => {
  const res = await fetch('/feature/')
  if (res?.ok) items.value = (await res.json()).data
})
</script>
```

### 2. 在 `frontend/src/router/index.js` 加入路由

```js
{
  path: '/feature',
  name: 'Feature',
  component: () => import('@/views/FeatureView.vue'),
  meta: { requiresAuth: true }
}
```

### 3. 在 `DashboardLayout.vue` 側邊欄加入連結

```html
<li class="nav-item">
  <RouterLink to="/feature" class="nav-link">
    <i class="bi bi-star me-2"></i>功能名稱
  </RouterLink>
</li>
```

### 4. 若需要呼叫 API，在 `frontend/src/api/index.js` 加入

```js
export const featureApi = {
  list:   ()       => apiFetch('/feature/'),
  create: (data)   => apiFetch('/feature/', { method: 'POST', body: JSON.stringify(data) }),
  remove: (id)     => apiFetch(`/feature/${id}`, { method: 'DELETE' }),
}
```

---

## 新增排程任務（Celery）

### 1. 建立任務函式

```python
# tasks/my_tasks.py
import logging
from src.celery_app import celery_app
from src.mongo import get_db

logger = logging.getLogger(__name__)


@celery_app.task(name='tasks.my_tasks.do_something', bind=True, max_retries=3)
def do_something(self, param: str):
    """任務說明（一行）。"""
    try:
        # 實作邏輯
        logger.info('do_something: param=%s', param)
        return {'status': 'ok'}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)
```

### 2. 在 `tasks/__init__.py` 匯入

```python
from tasks.my_tasks import do_something  # noqa: F401
```

### 3. 在 `tasks/celeryconfig.py` 加入排程（若需定期執行）

```python
from celery.schedules import crontab

beat_schedule['my-task-name'] = {
    'task': 'tasks.my_tasks.do_something',
    'schedule': crontab(hour=4, minute=30),   # 每天 04:30
    'kwargs': {'param': 'value'},
}
```

**常用 schedule 格式：**

| 格式 | 意義 |
|------|------|
| `60.0` | 每 60 秒 |
| `crontab(minute=0, hour='*/2')` | 每 2 小時整點 |
| `crontab(hour=3, minute=0)` | 每天 03:00 |
| `crontab(day_of_week=1, hour=9)` | 每週一 09:00 |

### 4. 手動觸發任務（從 API 呼叫）

```python
from tasks.my_tasks import do_something

# 非同步執行（不等結果）
do_something.delay(param='value')

# 非同步執行 + 等待結果（最多 30 秒）
result = do_something.apply_async(kwargs={'param': 'value'})
output = result.get(timeout=30)
```

### 5. 開發啟動

```bash
# Worker（執行任務）
celery -A celery_worker worker --loglevel=info

# Beat（定時觸發任務，另開終端）
celery -A celery_worker beat --loglevel=info
```

---

## 常用 Pattern

### 角色保護

```python
@require_role('admin')          # 只允許 admin
@require_role('admin', 'operator')   # 允許 admin 或 operator
```

角色層級：`admin (3)` > `operator (2)` > `viewer (1)`，定義在 `src/permissions.py`。

### Rate Limiting

```python
@limiter.limit('10 per minute')   # IP 限速
@limiter.limit('100 per hour')
```

限速使用 Redis 作為後端，跨 Gunicorn worker 共用計數，定義在 `src/limiter.py`。

### 操作日誌

```python
from src.models.log import Log
Log.create(username, 'action_name', detail='...', success=True)
```

前端可透過 `GET /log/?username=xxx&offset=0&limit=50` 查詢，支援分頁與使用者篩選。

### JWT Identity

```python
from flask_jwt_extended import jwt_required, get_jwt_identity

@jwt_required()
def my_endpoint():
    username = get_jwt_identity()   # 取得當前登入使用者名稱
```

---

## 開發環境

```bash
# 複製設定
cp conf/config.ini.default conf/config.ini
cp .env.default .env

# 啟動依賴服務
docker compose up -d mongo mysql redis

# 安裝 Python 依賴
pip install -r requirements.txt

# 啟動後端（port 5000，auto-reload）
FLASK_DEBUG=true python run.py

# 啟動 Celery Worker（另開終端）
celery -A celery_worker worker --loglevel=info

# 啟動 Celery Beat 排程器（另開終端）
celery -A celery_worker beat --loglevel=info

# 啟動前端開發伺服器（port 5173，含 proxy）
cd frontend && npm install && npm run dev
```

## 重要環境變數

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `FLASK_PORT` | `5000` | Flask 監聽 port |
| `FLASK_DEBUG` | `false` | `true` 啟用 debug mode（開發用） |
| `ADMIN_PASSWORD` | `admin` | 初始化 admin 帳號密碼 |
| `MYSQL_ROOT_PASSWORD` | — | MySQL root 密碼 |
| `MYSQL_USER` / `MYSQL_PASSWORD` | — | MySQL 應用帳號 |
| `REDIS_PASSWORD` | — | Redis 密碼（Rate Limiting 必要） |
| `JWT_ACCESS_TOKEN_EXPIRES_HOURS` | `8` | JWT 存取 token 有效時間 |

詳見 `.env.default`。

---

## iOS / Android 行動端擴充

### 現有支援

| 功能 | 狀態 | 位置 |
|------|------|------|
| JWT 驗證（access + refresh token） | ✅ 已完成 | `app/auth/view.py` |
| CORS（Vite dev + 自訂域名，透過 CORS_ORIGIN 環境變數） | ✅ 已完成 | `app/__init__.py` |
| 裝置 token 登記 / 移除 | ✅ 已完成 | `app/device/view.py` |
| 推播通知介面（stub） | ✅ 架構完成，需實作 | `src/push_notification.py` |
| 裝置 token 180 天 TTL | ✅ 已完成 | `src/mongo.py` |

### 實作推播通知

**方式 A — FCM（Android + iOS）**

```bash
pip install firebase-admin
# 在 conf/ 放入 Firebase Service Account JSON
```

```python
# src/push_notification.py — 替換 send_push():
from firebase_admin import messaging, credentials, initialize_app

initialize_app(credentials.Certificate('conf/firebase-key.json'))

def send_push(tokens, title, body, data=None):
    messages = [
        messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            data=data or {},
            token=token,
        )
        for token in tokens
    ]
    response = messaging.send_each(messages)
    return {'success': response.success_count, 'failure': response.failure_count}
```

**方式 B — Expo Push（React Native 通用）**

```python
import httpx   # 專案已不裝 requests，HTTP 一律用 httpx

def send_push(tokens, title, body, data=None):
    messages = [{'to': t, 'title': title, 'body': body, 'data': data or {}} for t in tokens]
    r = httpx.post('https://exp.host/--/api/v2/push/send', json=messages, timeout=10)
    return r.json()
```

### 從任務或 API 發送推播

```python
from src.push_notification import send_push_to_user

# 對單一使用者推播
send_push_to_user('alice', title='訂單已出貨', body='您的訂單 #1234 已出貨')

# 對指定 token 清單推播
from src.push_notification import send_push
from src.models.device_token import DeviceToken

tokens = [t['token'] for t in DeviceToken.find_by_platform('alice', 'ios')]
send_push(tokens, title='通知', body='內容')
```

### API 版本化（手機 App 必要）

手機 App 無法強迫使用者即時更新，舊版 App 可能繼續使用舊 API。
建議在需要 breaking change 時建立版本化路由：

```
app/
├── api/
│   ├── v1/
│   │   ├── __init__.py
│   │   └── user/view.py   ← 舊版邏輯維持不變
│   └── v2/
│       ├── __init__.py
│       └── user/view.py   ← 新版邏輯
```

```python
# app/__init__.py — create_app() 內加入
from app.api.v1.user.view import bp as user_v1
from app.api.v2.user.view import bp as user_v2
app.register_blueprint(user_v1, url_prefix='/api/v1/user')
app.register_blueprint(user_v2, url_prefix='/api/v2/user')
```

### 行動端登入 / 登出流程

```
App 啟動
  → POST /auth/login  → 取得 access_token + refresh_token
  → POST /device/register  → 送出 FCM/APNs token

Token 過期
  → POST /auth/refresh  → 取得新 access_token（refresh_token 30 天有效）

App 登出
  → POST /device/unregister  → 移除推播 token
  → 清除本機 token
```

---

## 已知技術債

| 項目 | 位置 | 建議 |
|------|------|------|
| `run.py` 使用 TestingConfig | `run.py` L34 | 新增 `FLASK_ENV` 判斷，自動切換 ProductionConfig |
| 日誌無 IP / User-Agent | `src/models/log.py` | 可在 `Log.create()` 加入 `request` context 擷取 |
| 無 CSP header | `app/__init__.py` | 加入後需測試 Swagger / Vue SPA 相容性再上線 |
