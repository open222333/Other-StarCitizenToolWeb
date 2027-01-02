# StarCitizenToolWeb

星際公民（Star Citizen）倉庫管理系統。Flask API + Vue 3 後台 + Discord bot，
遊戲資料從社群 API 同步到本地 MongoDB 當作 Item Master。

```
Star Citizen Wiki API ─┐
                       ├─→ Celery beat (每日) ─→ MongoDB ─┬─→ Flask API + Vue 後台
UEX Corp API 2.0      ─┘                                  └─→ Discord bot（斜線指令）
```

基礎功能（承襲 Flask API 範本）：Swagger UI、JWT 認證 + 角色權限（admin / operator / viewer）、
Vue 3 後台、MongoDB / MySQL / Redis、Celery worker + beat、Rate Limiting、Security Headers。

測試環境：Python 3.13 / Node 22

> **非官方專案。** CIG 沒有提供官方 API，所有遊戲資料來自社群眾包／解包的第三方來源。
> 詳見文末的[免責聲明](#免責聲明)。

---

## 部署步驟（正式站，先看這裡）

正式站在 `/opt/sctw`，用 `docker compose`（根目錄的 `docker-compose.yml` 以
`include:` 併入 db / api / worker / bot / web / nginx 六個檔案）。
第一次部署請直接看 [Docker 部署](#docker-部署)；下面是**日常更新**的流程。

### 1. 判斷這次要做到哪一步

改了什麼決定要不要 build。判斷錯的後果是「明明改了卻沒生效」：

| 這次改了什麼 | 要執行 | 為什麼 |
|---|---|---|
| 只有後端（`app/` `src/` `tasks/` `run.py` `conf/`） | `docker compose restart api worker` | 這些目錄是 bind mount，容器裡的檔案已經是新的；但 gunicorn 有 `preload_app`，不重啟不會重新 import |
| 前端（`frontend/`） | `docker compose build web api && docker compose up -d web api` | 前端編譯結果**不是** bind mount（刻意的，否則會蓋掉 image 內建置好的檔案），一定要重 build |
| `.env` | `docker compose up -d`（不是 `restart`） | 環境變數只在建立容器時注入，`restart` 不會重讀 |
| `docker-compose*.yml` | `docker compose up -d` | 同上，需要重建容器 |
| 只有 `README.md` / 文件 | 不用做任何事 | |

### 2. 標準更新流程

```bash
cd /opt/sctw

# ① 先確認工作區乾淨，再拉取
git status --short          # 有本機修改先處理，pull 撞衝突會停在半路
git pull

# ② 依上表選一種（前端有改就用這行，它涵蓋後端）
docker compose build web api && docker compose up -d

# ③ 確認容器狀態：api / mongo / redis / nginx / web 應為 Up (healthy)
docker compose ps

# ④ 驗證（任一步失敗就看下面「出問題時」）
curl -sf http://127.0.0.1:8080/ && echo ' ← Flask 健康檢查 OK'
curl -sf http://127.0.0.1:8090/nginx-health && echo ' ← 玩家站 nginx OK'
docker compose logs --tail=50 api | grep -i "error\|拒絕啟動" || echo '啟動日誌沒有錯誤'
```

完整的部署後驗證清單（含登入取得 token、後台 UI、bot、同步狀態）在
[Docker 部署 → 驗證清單](#4-驗證清單部署後立即執行全過才算完成)，
回滾步驟在[同一節的「回滾」](#5-回滾)。

### 3. ⚠️ 這一版（2026-09）第一次部署前必做

`.env` 的機密值現在是 **fail-closed**：偵測到範本值或未設定就**拒絕啟動**
（`src/secret_guard.py`，api 與 worker 都會檢查）。所以要先改 `.env` 再部署，
否則 api 起不來：

```bash
# ① 產生一組強密碼
python3 -c "import secrets,string;a=string.ascii_letters+string.digits;print(''.join(secrets.choice(a) for _ in range(24)))"

# ② 編輯 .env
#    REDIS_PASSWORD=<貼上剛才產生的>     ← 必填，範本值 redis_password 會被拒絕
#    MYSQL_ROOT_PASSWORD=                ← 留空即可（見下）
#    MYSQL_PASSWORD=                     ← 留空即可
vim .env

# ③ .env 有改 → 用 up -d 重建容器（restart 不會重讀環境變數）
docker compose up -d
```

- **Redis 密碼一定要改**：Rate Limiting 與 Celery broker 都在這台 Redis 上，
  而範本值是公開在版控裡的。
- **MySQL 留空就好**：全專案沒有任何程式用到 MySQL，`mysql` 服務已改成
  `profiles: ["mysql"]`（預設不啟動）。真的要用再填密碼並
  `docker compose --profile mysql up -d mysql`。
- 機密值一律以 `.env` 為準，**不要寫回 `conf/config.ini`** —— 程式已改成
  環境變數優先，config.ini 裡的密碼欄位保持註解狀態即可。
- 玩家名冊的索引遷移（`star_citizen_id` 改為 partial 唯一索引）會在 api
  啟動時自動完成，不需要手動下指令。

### 4. 出問題時

```bash
# api 起不來 → 先看是不是被機密值檢查擋住（訊息會直接指出哪個變數）
docker compose logs --tail=80 api

# 前端改了卻沒生效 → 幾乎都是漏了 build，或瀏覽器拿到舊的 index.html
docker compose build web api && docker compose up -d web api
# index.html 已設 no-store，仍看到舊畫面請用無痕視窗確認一次

# 想確認容器裡跑的是不是最新程式
docker compose exec api git log --oneline -1 2>/dev/null || docker compose exec api ls -l app/
```

---

## 本地服務入口

本專案有**兩個前端**，分別在不同的埠號上，別搞混：

| 前端 | 埠號 | 服務者 | 建置方式 |
|---|---|---|---|
| **管理後台** `/admin/` | 8080 | Flask（經主 nginx） | `docker compose build api` |
| **玩家站** `/` | 8090 | 獨立 nginx 容器 | `docker compose build web` |

兩者共用同一份 `frontend/src/`，差別只在 Vite 的 base path 與輸出目錄
（`vite.config.js` vs `vite.config.web.js`），詳見「專案結構」一節。

### 網站頁面

| 頁面 | URL | 說明 |
|------|-----|------|
| **管理後台** | http://localhost:8080/admin/ | 使用者／玩家／藍圖／庫存管理、操作紀錄、資料同步排程、系統設定。需後台帳號登入 |
| 玩家頁分頁順序與開放 | http://localhost:8080/admin/settings?tab=player | 後台「系統設定」（分成玩家頁、物品分組、AI 問答、備份、外觀五個分頁，記在 `?tab=`；全站設定與只存在瀏覽器的「外觀」分開標示，各卡用共用的儲存列 `components/SettingsSaveBar.vue`：有未儲存的變更時分頁標籤有圓點、離開頁面前會問，「恢復預設」要再按一次「確定恢復」）：拖拉排玩家頁分頁順序，每個分頁選「開放／預設不顯示／不開放」。有子功能的分頁（艦長室、資料庫、航線、工具箱）可以展開，子功能（下層分頁）一樣能排順序、設成開放或不開放，存成「主分頁.下層分頁」（例如 `items.missions`、`toolbox.loadout`）跟主分頁放在同一份 `player_tab_order`／`player_tab_access`；子功能全部不開放時整個分頁不顯示；舊的工具分頁設成不開放的，會換成工具箱裡對應的子功能不開放。預設不顯示＝玩家要在「個人資料 › 顯示的分頁」自己打開；不開放＝玩家看不到也打不開；「個人資料」一定開放。存在 `app_settings` 的 `player_tab_order`、`player_tab_access`（只記不是開放的分頁），玩家自己的勾選存在 `players.hidden_tabs`（勾掉的）／`shown_tabs`（自己打開的預設不顯示分頁）。API：`GET／PUT /player/settings/tab-order`（`tab_order`、`tab_access`）、`PUT /player/me/tabs` |
| 物品類型分組 | http://localhost:8080/admin/settings?tab=items | 後台「系統設定」：物品類型多選篩選（倉庫、新增／異動、物品頁）的分段，每組有名稱、類型（一個類型只能在一組）、代碼前綴（例如 `Char_Armor_`）；沒對到的歸「其他」，群組標題可整組勾選。存在 `app_settings` 的 `item_type_groups`，沒存＝程式預設（`DEFAULT_ITEM_TYPE_GROUPS`）。API：`GET /item/type-groups`（公開）、`PUT /item/type-groups` |
| 資料備份 | http://localhost:8080/admin/settings?tab=backup | 後台「系統設定」（只有 admin）：匯出／匯入還原不是同步排程抓來的資料——後台帳號、會員、會員的倉庫／藍圖／艦隊、系統設定、工具網站，可選操作日誌與庫存異動紀錄（`src/backup.py`、`/data/backup/*`）。檔案是 gzip 壓縮的 JSON，含密碼雜湊、UEX token、AI 與 Discord 金鑰，要自己保管（雲端備份的 Google 密鑰／授權與加密密碼不匯出，還原時沿用主機上目前的；換新主機要重新填）；還原＝勾選的資料表整個換成檔案內容（先寫暫存表再一次換掉，之後重建索引），還原後台帳號時檔案裡必須有目前登入的帳號 |
| 雲端備份（Google 雲端硬碟） | http://localhost:8080/admin/settings?tab=backup（下方「雲端備份」） | 會員資料（「會員」＋「會員資料」兩組，跟上面「資料備份」同一種檔案，可以直接還原）定期上傳到 Google 雲端硬碟（`src/cloud_backup.py`、`/data/cloud-backup*`）。授權用 OAuth（一般 Gmail 也能用；服務帳戶沒有自己的雲端硬碟空間，只能寫 Workspace 共用雲端硬碟，所以不用），權限只有 `drive.file`：第一次備份時自己建資料夾「星際公民工具備份」，只看得到、只能動這個工具建的檔案。排程是「資料同步排程」的「雲端備份」（預設每天 03:07，沒連結就略過），也可以按「立即備份」；雲端只留最近 N 份（預設 14，更舊的丟垃圾桶），最近 20 次結果顯示在卡片上。用戶端密鑰與 refresh token 存在 `app_settings` 的 `cloud_backup`，只回末 4 碼、不寫進操作紀錄。設定步驟見[雲端備份（Google 雲端硬碟）](#雲端備份google-雲端硬碟) |
| AI 問答 | http://localhost:8080/admin/settings | 後台「系統設定 › AI 問答」（只有 admin）：Discord `/ask` 像一般 AI 聊天，需要的資料用工具從資料庫查（`src/ai/tools.py`：公會持有的物品／藍圖／船、玩家摘要、物品或商品哪裡買、船艦價格 `ship_price`（遊戲內 aUEC 購買／租船與官網美金價分開）與規格、物品規格、藍圖配方、任務、礦物在哪挖、地點、維克洛交易）；一般問題用 AI 自己的知識回答並標「一般知識，可能已過時」。不開討論串，記「這個人在這個頻道」的對話：同一個人在同一個頻道再 `/ask` 就接上自己的上一題（`src/ai/conversation.py` 的 `ai_conversations`，_id＝`頻道:使用者`：最近 6 題，閒置超過後台「對話記憶」的時間（30 分鐘～7 天，預設 1 小時）重新開始，`/ask` 選「重新開始」清掉前文，文件閒置 8 天後刪；後台「系統設定 › Discord」打開「直接打字追問」並在 Developer Portal 開 Message Content Intent 後，回覆機器人的回答或 @機器人 也算追問）。設定 Gemini、Groq、OpenAI（ChatGPT）、Cerebras、OpenRouter、NVIDIA NIM、Mistral、Cloudflare Workers AI（另填帳號 ID）、Cohere 的 API key 與模型（模型從排程更新的模型清單 `ai_models` 下拉選，清單可看新增／停用／最後編輯日期、可立即更新；`/data/ai/models`、`/data/ai/models/sync`）。每家可以綁好幾把 key（例如朋友各自提供的免費 key）：每把記提供者、可設每日上限、可停用或刪除（key 只接受英文、數字與符號；之前存成中文說明文字之類的會當作停用，後台標「格式不對，已停用，請重新貼上」，換一把正確的就自動啟用），後台看每把的冷卻、今天／近 7 天次數與最後錯誤；同一家照順序用，某把被限流或到上限就換同家下一把，都不能用才換下一家，問答紀錄會記用了哪一把；每把也顯示剩餘額度（最後一次回應帶的 `x-ratelimit-*` 標頭：剩幾次請求／token、多久後重置，Groq、OpenAI 有，Gemini 不提供；只從平常的回應順便讀，不會為了查額度另外發請求）、輪換順序（額度用完或出錯自動換下一家並冷卻）、每人限流，可直接測試、看最近紀錄（`src/ai/`、`/data/ai/*`、`bot/cogs/ask.py`；設計見 `docs/AI免費額度輪換設計.md`）。免費方案的服務商可能拿問答內容改進產品 |
| 後台登入 | http://localhost:8080/admin/login | 預設帳號 `admin`，密碼見 `.env` 的 `ADMIN_PASSWORD`（**必須改掉，否則 api 會拒絕啟動**） |
| 玩家自助註冊 | 玩家頁右上角「註冊」（跳出視窗） | 公開，不需登入；舊網址 `/player/register` 導到 `/player/me?register=1` 打開視窗（`components/PlayerAuthModal.vue`） |
| **玩家登入** | 玩家頁右上角「登入」（跳出視窗） | 跟後台是分開的身分體系（players 集合＋遊戲ID，不是後台 users）。沒有獨立登入頁：`/player/login` 導到 `/player/me?login=1` 打開視窗，`?redirect=` 照帶（登入後回去）；登入成功整頁重新載入 |
| **玩家個人頁** | http://localhost:8090/player/me | 不登入也能進：遊戲資料與工具分頁公開，後端是 `@public_api`（`src/permissions.py`）；「艦長室」、查詢持有資訊、個人資料、工具箱 › 戰術小隊（`utils/playerTabs.js` 標 `member`，下層分頁也可以標）加鎖頭，點進去是登入／註冊提示，登入後回到原頁。分頁：艦長室（倉庫、藍圖、艦隊、願望清單）、資料庫（物品、藍圖、艦船、船價、飛船組件、任務、勢力、維克洛、礦物、商品購買地點）、航線（航線規劃、合約分配）、工具箱（礦物回波、配裝模擬、戰術小隊、貨艙網格、貨櫃試算、酬勞分配、LOG 解析、中文轉碼、聲望追蹤器）、查詢持有資訊、工具網站（定義在 `frontend/src/utils/playerTabs.js`，順序與開放狀態由後台設定；舊網址 `?tab=warehouse|blueprints|fleet` 轉到「艦長室」、`?tab=missions` 轉到「資料庫」、`?tab=mining|loadout|cargo|payout|gamelog|chatcode` 轉到「工具箱」，後台存的舊分頁順序、玩家勾掉的舊分頁也會自動換成新分頁，見 `LEGACY_TABS`；舊工具分頁的「不開放」設定不帶到工具箱）。分頁列放不下時折行，手機改成底部導覽列＋「更多」。Ctrl+K／⌘K（或工具列的 ⌘ 按鈕）打開指令面板，打字找分頁直接切過去（`components/SfCommandPalette.vue`）。「個人資料」不是分頁：點最上方的名字（右邊有齒輪）跳出視窗，裡面有暱稱／Discord／備註、顯示的分頁、更改密碼、Discord 綁定碼（舊網址 `?tab=profile` 會打開它）。名字右邊的「定居點」按鈕跳出視窗：設定／清除定居點、全部物品轉移到定居點 |
| 玩家使用說明 | http://localhost:8090/player/help | 公開，不需登入；玩家頁右上角「說明」（問號）按鈕。每個分頁的圖文說明（`frontend/src/views/PlayerHelpView.vue`），截圖在 `frontend/public/help/`（webp，示範資料拍的）；功能改版時文字、截圖跟著改 |
| 倉庫 › 新增／異動 | http://localhost:8090/player/me?tab=my&sub=warehouse（「新增／異動」按鈕） | 跳出視窗三步驟（`components/StockWizard.vue`）：① 地點（預設上次送出的地點，沒有就用定居點）② 物品：搜尋卡跟倉庫同一個元件，物品類型預設只開量子引擎、護盾、雷達、艦炮、冷卻器、發電機六種飛船組件，其他類型玩家自己加勾（記在瀏覽器）；清單勾選數量不限、換頁保留；「最近登記」一鍵勾選；「貼上清單」每行「名稱 數量」，後端一次比對（`POST /item/match`，可帶 `types`）③ 數量：逐項 ＋增加／－減少、數量、備註，「全部送出」逐項打 `/player/inventory/add`／`remove`，失敗的留著顯示原因。庫存列表每列的「異動」直接帶好地點與物品停在第 ③ 步。舊網址 `?tab=warehouse&sub=add` 會直接打開 |
| 物品資料 | http://localhost:8090/player/me?tab=items&sub=data | 玩家頁「資料庫 › 物品」：物品主檔（唯讀），名稱、類型、只看買得到、只看可拆解、拆解材料篩選；點整列看詳細數值與購買地點。只列「玩家頁面顯示」的物品（見[玩家頁面顯示](#玩家頁面顯示自動隱藏)）。舊網址 `?tab=warehouse&sub=items`、`?tab=itemdata` 會導過來 |
| 航線規劃 | http://localhost:8090/player/me?tab=route | 量子航行路線（`src/models/nav.py`、`components/RoutePlanner.vue`）：選船（篩選條件跟資料庫 › 艦船一樣，貨物量預設 1 SCU 以上；`ShipSearchFilter.vue`、`utils/shipSearch.js`，類型／尺寸／廠商／角色／價格對 `GET /item/vehicles/brief`）與量子引擎、起始油量（百分比或油量）；起點、途經站點、終點列在同一個站點清單（選好地點收成一行，`PlaceSlot.vue`），每列可先填要裝／卸的貨物（規劃後帶進航段表的貨物規劃）；可「依星系填入」站點（太空站／主城／地面站，地面站要先選行星），每個站點有開關決定是否加入規劃（最多 40 個，11 個以內精確排序，更多用近似排序），並顯示起點到該站的直線距離；可設「定期回指定站」（每 N 站回指定站一次，排序時一併考慮）。結果有最快／最省油／最順路三種方案，可切航段表、總覽（`RouteFlowView.vue`：整條航線排成格子一頁看完，滑鼠移上去看細節）或 3D 星圖；航段表列出經過的 OM 點、跳躍點、距離、時間、油量、補燃料提示、站點特性（特大機庫、外部貨運、對接口）；可切 3D 星圖。飛行中可標記已去過、調整順序、中途插入站點（按鈕跳出視窗，可一次加多個）重新規劃；可選開「貨物規劃」：每站（含起點）「貨物」按鈕跳出視窗設定裝／卸貨、貨物、SCU、最大貨櫃，自動拆成貨櫃並顯示每站離開時的貨艙用量／容量（超載標紅；`StopCargoEditor.vue`、`utils/stopCargo.js`，純前端）；結果預設用跳出視窗顯示（可切回接在表單下面）；跑完在結果底部的「完成」列選「結束」或「終點設為起點」（終點變下一趟起點、終點重設）。API：`/starmap/nav/places`、`/ships`、`/route`、`/sequence`、`/replan`。尼克斯人民服務站來源資料缺補給設施，暫時以名稱特例當成可補給（`nav.SERVICE_NAME_PREFIXES`）；超寬螢幕表單分左右兩欄 |
| 合約分配 | http://localhost:8090/player/me?tab=route&sub=contracts | 多份運輸合約（最多 10 份）× 多個小隊（最多 10 隊）自動分配（`src/models/haul.py`、`components/ContractPlanner.vue`）。分「小隊」「合約」「航線規劃」三個分頁：小隊與合約是卡片，新增／編輯在跳出視窗、按「確定」才存（沒填完的在視窗裡列出）；取貨都填 SCU、送貨沒填時「確定」會把取貨合計平均帶到各送貨點；全部合約都沒填 SCU 時只出「站點平均」，站點平均分給各隊（`no_scu`）。每份合約多項貨物、每項可多個取貨點／送貨點（各最多 30 個，可依星系填入站點；可設共同送貨點讓全部貨物共用，各項只填各點 SCU；取貨 SCU 可留空：不猜數量，由同一隊一趟去完這些取貨點再送）；四種方案：最快完成／總時間最少／總油量最少，以及「站點平均」（每個站點只給一隊、有貨物相連的站點綁一組，各隊航程距離盡量平均；站點太集中分不開時依序放寬成取貨站共用 → 送貨站共用 → 每趟各自分）。同名貨物分屬不同合約會提醒分開繳交，外掛貨櫃船只派到有外部貨運的站。API：`POST /starmap/nav/contracts`、`/starmap/nav/commodities`；每項貨物可設最大貨櫃，結果可開「貨物規劃」：取貨／送貨自動帶成裝／卸並拆貨櫃、顯示每站貨艙用量（`RouteLegsTable` 的 `seedFromActions`） |
| 航線規劃紀錄／儲存／分享 | http://localhost:8090/player/me?tab=route | 結果上方「規劃紀錄」：這趟每次規劃、中途重新規劃、調整順序各一筆（最多 10 筆），可切回（連同已去過、貨物規劃），存在這台瀏覽器，按「結束」或「終點設為起點」才清空（`composables/useRouteTrip.js`）。表單下面「儲存路線」「我的路線」存在這台瀏覽器（`utils/savedRoutes.js`）；「JSON 設定」跳出視窗匯出／匯入表單的 JSON、複製範例（`components/PlanJsonIO.vue`、`utils/planFile.js`：`{format: 'sc-tool-plan', kind: 'route'|'contracts', version, data}`，合約分配同一套按鈕在分頁列右邊，kind 不同會擋；地點 `{text}`、船 `shipText` 可以只寫名稱，匯入時 `resolveNames` 補 id，「複製範例」就是這種寫法）；「分享」產生短網址 `?tab=route&sub=plan&r=<代碼>`，不用登入、打開就填入表單並自動規劃（`POST/GET /starmap/nav/share`，`src/models/route_share.py`：只存白名單欄位、代碼＝內容雜湊、一年沒人開自動刪） |
| 願望清單 | http://localhost:8090/player/me?tab=my&sub=wishlist | 會員功能：資料庫的物品、艦船、船價、飛船組件、礦物、商品購買地點按「願望清單」加入（`components/WishlistButton.vue`、`utils/myWishlist.js`）；清單記數量與備註，帶遊戲內最低買價（UEX）與艦船官網美金價，底下加總（`/player/wishlist`，`src/models/wishlist.py`，最多 300 筆）。每列「已購買」：填買到的數量，艦船登記進我的艦隊（每艘加標籤、備註，已有這款就加艘數，`Fleet.add_units_for_player`），物品登記進我的倉庫（地點預設上次用的或定居點、容器、備註），商品與只在解包資料的飛船組件只扣清單；可以關掉登記，買完就移出，否則清單數量扣掉（`POST /player/wishlist/<id>/purchase`） |
| 關注 | http://localhost:8090/player/me?tab=my&sub=follows | 會員功能：任務、藍圖、勢力、維克洛、礦物、商品按「關注」加入（`components/FollowButton.vue`、`utils/myFollows.js`），集中列在這裡，可用種類、類型篩選（每種怎麼顯示在 `utils/followKinds.js`；`/player/follows`，`src/models/follow.py`，最多 300 筆）；跟願望清單共用 `src/models/saved_list.py`、`utils/savedList.js`、`components/SavedListButton.vue`，各列表的「只看願望清單」「只看關注」用 `components/SavedOnlyToggle.vue`、`composables/useSavedOnly.js`（後端分頁的列表帶 `wishlisted=1`／`followed=1`，`app/_holders.py` 的 `saved_only`） |
| 聲望追蹤器 | http://localhost:8090/player/me?tab=toolbox&sub=reputation | 不用登入：選勢力、聲望種類、目前階級，上傳或貼上聲望畫面截圖、拖曳框住進度條自動讀出 %（`utils/reputationBar.js`，只在瀏覽器裡算），換算目前聲望、距下一階、整體進度與「再做幾個任務升階」（`components/ReputationTracker.vue`，資料 `/mission/factions/<id>/reputation`） |
| 軟體下載 | http://localhost:8090/player/me?tab=tools（上方）／後台 http://localhost:8080/admin/tool-links（下方「軟體下載」） | 後台上傳工具軟體，各平台（Windows／Android／iOS）各自的版本：上傳檔案（單檔上限＝環境變數 `SOFTWARE_MAX_MB`，預設 100 MB——走 Cloudflare 時免費／Pro 方案單次上傳最多 100 MB；沒走 Cloudflare 可以調到 500。`data/software`，檔名用隨機 id）或外部網址（App Store 等）擇一（`src/models/software.py`、`/links/software*`）。玩家頁不用登入，`/player/software` 清單、`/player/software/download/<版本 id>` 下載（記下載次數）。下載大檔：玩家站 nginx（`conf/nginx-web/default.conf`）帶 `X-Software-Accel`，api 回 `X-Accel-Redirect`，檔案由 nginx 直接從唯讀掛載的 `/srv/software` 送（不佔 gunicorn worker）；只有上傳端點 `POST /links/software/<id>/releases` 在各 nginx 設定放寬到 520m（regex location，不能寫成 `/links/software/` 前綴，否則清單會被 301 轉址）。後台新增／編輯軟體、新增／編輯版本都是跳出視窗（編輯版本只改平台、版本、更新說明）。部署：`docker-compose.api.yml`、`docker-compose.web.yml` 都要掛 `./data/software`（web 唯讀），主機 nginx 設定也要換新版（`conf/nginx/host/*.conf`）。刪除是軟刪除，檔案留著；備份只含清單，檔案要另外備份 |
| 工具網站標籤管理 | http://localhost:8080/admin/tool-links（右上「標籤管理」） | 跳出視窗調整標籤順序（玩家頁依標籤分組的順序）與「玩家頁顯示」；不顯示的標籤不出現在玩家頁的標籤按鈕與分組、網址上也拿掉，標籤全部都不顯示的網址不列（沒有標籤的照常列），後台照常看得到全部（`tool_link_tags.hidden`，`GET/PUT /links/tags`，`components/ToolLinkTagsModal.vue`） |
| 查詢持有資訊 | http://localhost:8090/player/me?tab=search | 查公會裡誰有哪個物品／藍圖／船艦（`/inventory/search`、`/blueprint/holders`、`/player/fleet/holders`）。一張搜尋卡（名稱、玩家＋種類；選單一種類才出現它的專用條件）＋一張整合列表（三類混在一起，不屬於那一類的欄位留空，「詳細」看持有者）。名稱打字就篩（中英文），選定候選則該類用精確值；沒條件都列出全部；條件記在網址（`k`、`q`、`pk`／`pid`／`pn`、`p`、`i_*`／`b_*`／`f_*`），可「複製連結」分享 |
| 配裝模擬 | http://localhost:8090/player/me?tab=toolbox&sub=loadout | 選船（篩選條件跟資料庫 › 艦船一樣，不預設貨物量）後依掛點分區（駕駛武器、有人／遙控砲塔、點防禦、飛彈、護盾、電源、冷卻、量子、雷達、反制）列出每一格，同款的合成「N×」一起換；「更換」只列種類、尺寸、專屬標籤都對得上的配件，換砲塔／雲台／飛彈架會一併換上它預設的子配件。左邊即時算單發／持續／爆發 DPS（駕駛可連動的遙控砲塔另算合計）、飛彈總傷害、護盾（超過同時運作上限的算備用）、量子航程，並列船體、裝甲減傷、偏轉門檻、穿透倍率；武器列出基礎穿透距離。「電源與訊號」卡：每個耗電者一欄電格（pips），戰鬥／量子兩種模式各自分配，「自動分配」依發電量分、「全部開滿」看上限；分到的格數影響護盾回充、冷卻產量與 EM／IR 訊號，另列截面（模型見 `utils/loadoutPower.js` 檔頭：全部開滿時跟資料集的耗電、EM、IR、冷卻產量一致；換發電機時發電格數依發電量比例估算）。換過的格子記在網址 `&ship=&lo=`（舊網址 `?tab=loadout&ship=…` 也讀得到）與這台瀏覽器，可複製連結分享（`components/LoadoutSimulator.vue`、`LoadoutSlotGroup.vue`、`LoadoutPowerCard.vue`、`utils/loadoutCalc.js`）。資料是「配裝」同步項目（scunpacked-data `ship-items.json`、`ships.json`）的 `ship_item_master`、`ship_loadout_master`，API `GET /item/loadout/ships`、`/item/loadout/ships/<id>`、`/item/loadout/items?types=&ids=`（`src/scdata_loadout.py`、`src/models/loadout.py`） |
| 戰術小隊 | http://localhost:8090/player/me?tab=toolbox&sub=squads | 戰術小隊分配表（會員功能；計劃見 `docs/戰術小隊分配表實作計劃.md`）：小隊 → 艦船 → 人員，登入玩家都能建立、看全部的表，只有建立者能編輯／刪除，別人的表唯讀、可「複製成我的」。人員打字選玩家就綁定（`/player/search`），選「加為未註冊人員」只記名字；職位可下拉或自填，「移到」換船／換小隊，同一人出現兩次標「重複」，船顯示「人數 / 建議乘員（`crew_max`）」。按「儲存」整張寫入（`rev` 不同回 409）；開著的表記在網址 `&board=<id>`。「分享連結」開了之後 `/player/squad/<分享碼>` 不用登入就能看（`views/SquadSharedView.vue`，noindex，只回暱稱、職位等白名單欄位）。前端 `components/SquadBoards.vue`、`SquadBoardView.vue`、`utils/squadBoard.js`；後端 `src/models/squad.py`、`app/player/squad_view.py`，API `GET/POST /player/squads`、`GET/PUT/DELETE /player/squads/<id>`、`POST /player/squads/<id>/share`、`GET /player/squads/shared/<碼>`（公開，每分鐘 60 次）。每艘船下面列出有這款船（艦隊登記，`/player/fleet/holders`）但還沒排進這張表的玩家，點一下加到那艘船；加入人員的候選裡有這艘船的排前面、標「有這艘船」。後台「戰術小隊」（`views/SquadAdminView.vue`）看全部的表、唯讀查看內容、關閉分享、刪除，API `GET /player/squads/admin`、`GET/DELETE /player/squads/admin/<id>`、`DELETE /player/squads/admin/<id>/share`（`admin_api`） |
| 貨艙網格 | http://localhost:8090/player/me?tab=toolbox&sub=cargo | 選船（篩選條件跟資料庫 › 艦船一樣，貨物量預設 1 SCU 以上）、填 1／2／4／8／16／32 SCU 各種貨櫃數量（24 SCU 先不列），擺進船的貨物網格並用 3D 檢視（`components/CargoLoader.vue`、`CargoView3D.vue`、`utils/cargoPack.js`）；「自動裝滿」算出最多裝幾個。航線選船也會顯示 8／16／32 SCU 貨櫃最多幾個，並有「網格」按鈕跳出 3D 貨艙（`CargoGridButton.vue`）；航線規劃結果另有「網格」與「貨櫃試算」（`CrateCalcButton.vue`）按鈕。資料是「貨物網格」同步項目（sc-cargo.space）的 `cargo_grid_master`，API `GET /starmap/nav/cargo-grids` |
| 貨櫃試算 | http://localhost:8090/player/me?tab=toolbox&sub=crates | 輸入總量（SCU）、勾可用的貨櫃尺寸（1／2／4／8／16／24／32），列出最少貨櫃數的拆法與多 1～2 個的其他拆法；湊不剛好時列出最接近的少一點／多一點兩種（`components/CrateCalculator.vue`、`utils/crateCombos.js`，純前端；`npm run test:crates`） |
| 新聞 | http://localhost:8090/player/me?tab=news | 公會公告與遊戲新聞，不用登入也能看（`components/NewsBoard.vue`）：置頂在前、依發布時間新到舊，搜尋與標籤篩選，點開看全文（Markdown，`utils/markdown.js` 先跳脫 HTML、連結只接受 http/https；`npm run test:markdown`）；`?news=<id>` 直接打開某一則。登入後「艦長室」上方有置頂公告（`NewsBanner.vue`）。後台「新聞」頁（`views/NewsListView.vue`）新增／編輯／刪除（軟刪除），發布時間可設未來（排程）。資料表 `news`，`src/models/news.py` |
| 藍圖材料試算 | http://localhost:8090/player/me?tab=my&sub=blueprints（我的藍圖 › 每張的「材料」展開） | 輸入要做幾個，列出每種材料總共需要多少；藍圖與礦物材料附 sc-datahub.com 對應頁面的按鈕（後台沒有這個功能） |
| 我的艦隊 | http://localhost:8090/player/me?tab=my&sub=fleet | 登記的船／載具列表；每一艘的配件網址直接列在船名下面（`btn-loadout` 次要強調色按鈕）。「編輯」跳出視窗設定數量、每艘的識別名稱與配件網址，配件網址每條可關掉「公開」（`private`，只有本人與後台看得到）；識別名稱與公開的配件網址會出現在「查詢持有資訊」（`玩家 · 識別名稱 · 配件碼`）。每艘也可以設標籤（內建「遊戲幣」「現金」，也能自訂，每個最多 20 字、每艘最多 8 個；`fleet.unit_tags`，只有本人看得到，不出現在查詢持有資訊與後台），列上顯示「遊戲幣 ×2」，登記船艦時可以一起加標籤（列表上方「登記時加上標籤」，`/player/fleet/bulk` 的 `tags`，每一艘都加）；搜尋卡多「標籤」篩選（任一艘有就列），搜尋卡下方另外列出用到的標籤當快速篩選（彩色開關＋艘數）；標籤顏色固定（內建遊戲幣金、現金綠，自訂的依名稱算色相，`utils/tagColor.js`、主題的 `.sf-tag`）。工具列「勾選設定標籤」：列表出現勾選框，勾幾款後一次加上／移除同一個標籤到每一艘（`POST /player/fleet/tags`，`Fleet.batch_tag_for_player`，其他標籤不動、標籤滿 8 個的那艘跳過；`components/FleetTagBatchBar.vue`） |
| 艦隊 JSON 匯入 | http://localhost:8090/player/me?tab=my&sub=fleet（「JSON 匯入」按鈕，跳出視窗） | 匯入 [HangarXPLOR](https://chromewebstore.google.com/detail/star-citizen-hangar-xplor/bhkgemjdepodofcnmekdobmmbifemhkc)（RSI 機庫頁的 Chrome 擴充功能，匯入區有「安裝 HangarXPLOR」按鈕）匯出的 `shiplist.json`：先預覽再確認；數量取現有與船單較大值（重複匯入不會變多），船的自訂名稱填進每艘的區別名稱。規則見 `src/models/fleet_import.py` |
| LOG 解析 | http://localhost:8090/player/me?tab=toolbox&sub=gamelog | 選擇自己的 `Game.log`（或「貼上文字」直接貼一段 log），整理成中文事件時間軸與本次遊玩回顧；**只在瀏覽器裡解析、不上傳**。死亡紀錄（`<Actor Death>`）會講出原因（damage type 對照成中文）、可能是被誰殺的（NPC 會標 NPC）、武器與地點，回顧列出「可能是被誰殺的」「死亡原因」；判斷「你」用 log 裡的登入紀錄 `Handle[...]`，沒有的話用玩家頁登入的遊戲ID。每個事件下面列出明確數據（死者／兇手與 ID、武器、死亡原因、地點、攻擊方向、Shard、交易金額…，整理過的值旁邊附 log 原文），「原始紀錄」按鈕可看整行原文。Chrome／Edge 可「持續監看」（遊戲進行中即時更新）。規則在 `frontend/src/utils/gameLogRules.json` |
| 中文轉碼 | http://localhost:8090/player/me?tab=toolbox&sub=chatcode | 上半部：遊戲聊天用的 中文 ↔ `@代碼` 互轉（自動判斷或手動指定方向），字典由伺服器從社群 chsc-tw 下載並快取 24 小時；下半部：遊戲文字代碼（localization key，例如 `vehicle_NameAEGS_Avenger_Stalker`）⇄ 中文／英文查詢，資料是翻譯資料庫 `sc_translations` |
| 藍圖品質試算 | http://localhost:8090/player/me?tab=my&sub=blueprints（我的藍圖 › 每張的「品質試算」） | 每個部位（Frame／Barrel…）拖拉材料品質 0–1000，看各屬性倍率與綜合加成；資料來自 scunpacked-data `blueprints.json`（`blueprint_quality_master`），跟著「藍圖」同步項目更新 |
| 登記藍圖資料 | http://localhost:8090/player/me?tab=my&sub=blueprints&open=data | 「藍圖」分頁的綠色按鈕跳出視窗（`components/SfModal.vue`，藍圖分頁的共用搜尋卡用 Teleport 移進視窗）。遊戲藍圖資料庫（點一列看配方與解鎖任務）＋登記：每列「登記」按鈕登記一張，或勾選多張一次登記（已登記的會標示並禁止重複勾）；原本的「藍圖資料」「批量登記」合併在這裡（舊網址 `sub=bulk` 也會打開） |
| 地點資料庫 | http://localhost:8080/admin/locations | 唯讀，星圖地點（星系、行星、衛星、太空站、前哨站…約 2,000 筆），來源 scunpacked-data `starmap.json`，由「地點」同步項目更新；名稱、說明、設施、管轄由翻譯資料庫比對中文 |
| 資料庫檢視 | http://localhost:8080/admin/data | 唯讀，沒有專屬後台頁面的資料表（Wiki 商品、藍圖品質、UEX 物品／載具／原礦價格、UEX 精煉四張表、翻譯、同步紀錄…）依類別列出筆數，點一個看文件：可選欄位＋關鍵字搜尋、點欄位名稱排序，點一列看完整內容（含 raw）。開放的資料表在 `src/models/data_browser.py` 的 CATALOG，帳號、玩家、token 一律不列；API 在 `/data/collections`。礦物資料庫的「精煉站」分頁用同一套列出 UEX 精煉資料 |
| 商品資料庫 | http://localhost:8080/admin/commodities | 唯讀，由「UEX 價格」同步項目更新（需 UEX token）。三個分頁直接列資料庫內容方便檢查：「商品」UEX 商品（縮寫代碼如 AGRI、QUAN、類別、參考買賣價、屬性，每筆列出關聯的礦物）；「商品價格」`uex_commodities_prices`（商品 × 交易終端的買價／庫存／賣價／更新時間，後端分頁）；「交易終端」`uex_terminals`（地點、類型、屬性、可買／可賣商品數） |
| 登記船艦資料／船艦價格 | http://localhost:8090/player/me?tab=my&sub=fleet&open=data | 玩家頁「艦隊 › 登記船艦資料」（綠色按鈕跳出視窗，艦隊分頁的共用搜尋卡移進視窗）：用共用搜尋卡篩選載具主檔（「取得方式」：遊戲幣可買／可租（UEX）、維克洛可換、官網商店販售中，`acquire=buy|rent|wikelo|store`；「其他資料」：有借用船／有貨物網格／有配裝資料，`feature=loaner|cargo_grid|loadout`；同一欄多選取聯集、欄位之間取交集，見 `src/models/vehicle_features.py`。資料庫 › 艦船與登記船艦資料視窗另有「持有」：已擁有／未擁有（要登入，`owned=1|0`，跟自己的艦隊比對；兩邊各記各的，預設「未擁有」，已登記的不列，清除篩選才看全部，網址 `dv_own=all|1`）；我的艦隊用同樣的條件在前端篩，`/player/fleet` 每筆的 `vehicle.features`），列表直接顯示類型、尺寸、廠商、角色；每列有「登記」按鈕（登記 1 艘到我的艦隊），也能勾選多款一次登記（原本的「批量登記」併進來，已登記的標示並禁止重複）。點開看載員、貨艙、質量與價格：官網現金價（`msrp`，美金）、遊戲內最低購買價與租船價（UEX，aUEC）以及每個購買／租船地點。我的艦隊每艘船也顯示這三個價格。後台「艦船」列表多「遊戲內購買」「租船」兩欄（點開看地點），另有「購買價格」「租船價格」分頁列 UEX 價格表原始內容（含對不到載具主檔的） |
| 船價 | http://localhost:8090/player/me?tab=items&sub=vehicles（每艘船的「船價」按鈕，跳出視窗） | `components/ShipPriceButton.vue`，不用登入：RSI 商店的美金價（不是遊戲內 aUEC）。`/item/ship-prices` 每艘一列的摘要整站共用一份（`utils/shipPrices.js`，用載具 uuid 對），有資料的船才出現按鈕；按了用 `/item/ship-prices/detail?key=` 抓每段上架期間，視窗裡是摘要（販售狀態、標準價、現價、上次 Warbond、出現頻率）、時間軸（單買／Warbond／其他各一條）和明細表。資料是 `rsi_ships`＋`ccu_offers`（官方確認）與 `ship_sale_history`（Open Hangar，歷史紀錄）合併，同種類的期間重疊時只留 RSI 的（`src/models/ccu.py` 的 `ship_price_list`／`ship_price_detail`）；視窗底下標註 Open Hangar 來源（CC BY 4.0） |
| 勢力資料 | http://localhost:8090/player/me?tab=items&sub=factions | 玩家頁「資料庫 › 勢力」（`components/FactionDatabase.vue`，不用登入）：`/mission/factions` 全部勢力一張表（合法性、聲望種類 `scopes`、任務類型 `mission_types`、任務數、有藍圖的任務數），可依名稱、聲望種類、任務類型、有沒有任務篩選（預設只列有任務的）。按「聲望」展開 `FactionReputation`（傳 `factionId`）：一個勢力有好幾種聲望（例如紅風物流的立場、貨運）時一種一個按鈕，各自一條階級表。聲望種類＝勢力 `reputation_ladder` 裡的種類（`src/models/mission.py` 的 `ladder_scopes`，認得一條表、`[{scope, ranks}]`、`{種類: [...]}` 幾種結構）＋任務 `reputation_gained` 給這個勢力的 `scope`；任務的 `min_standing_name` 在好幾種聲望都對得到時，放到任務給的那種聲望 |
| 礦物資料 | http://localhost:8090/player/me?tab=items&sub=minerals | 玩家頁「資料庫 › 礦物與精煉」（`components/MineralHub.vue`，不用登入），上方切換礦物／精煉站／精煉方式。精煉站（`RefineryDatabase.vue`、`GET /mining/refineries`）列每站的產量加成、估算容量、設施，由「UEX 精煉」同步。礦物（`components/MineralDatabase.vue`）：用 `/mining/deposits`＋`/mining/locations` 算出每種礦物在哪些地點、用哪種方式（船載、地面載具、手持、採集）挖得到，列地點數、最高含量、最高出現率（礦床在當地群組的佔比 × 含有這種礦物的機率）與主要地點，可依名稱、星系、地點、採集方式篩選，展開看每個地點的類型、礦床、含量範圍。地點類型 `location_type` 由地點同步寫入（舊資料從 raw 補） |
| 商品購買地點 | http://localhost:8090/player/me?tab=items&sub=commodities | 玩家頁「資料庫 › 商品購買地點」：篩選並勾選多種商品（最多 20 種），列出**全部都買得到**的交易終端（蜂巢式下拉：終端 → 每種商品的買價、庫存、UEX 回報時間），可限定星系；沒有結果時列出每種商品各自買得到的地點數。資料是 `uex_commodities_prices`（`src/models/uex_commodity_price.py`） |
| 星圖 | http://localhost:8090/player/me?tab=items&sub=starmap | 玩家頁「資料庫 › 星圖」（`components/StarMapDatabase.vue`，不用登入）：3D 星圖標出地點（名稱、類型、設施篩選）或礦物產地。通用的星圖元件是 `components/StarMap3D.vue`（底圖 `GET /starmap/nav/map`、標記與航線由呼叫端給），航線結果（`RouteMap3D.vue`）、礦物的產地視窗（`MineralStarMap.vue`）共用；採礦地點的座標由 `src/models/mining_places.py` 對應 |
| 任務／勢力資料庫 | http://localhost:8080/admin/missions ／ `/admin/factions` | 唯讀，資料由同步排程從 Star Citizen Wiki API 抓（任務帶獎勵藍圖池），中文由翻譯資料庫比對。玩家頁藍圖名稱可點開看解鎖任務；玩家頁「資料庫 › 任務」（`/player/me?tab=items&sub=missions`）用共用搜尋卡篩名稱／類型／星系／勢力／合法性／只看有藍圖，藍圖欄顯示任務會給的藍圖自己已登記幾張（預設可用的視同已登記），點一列看說明（含聲望門檻：勢力＋階級＋門檻分數、接取星系）與各獎勵池藍圖的已登記／未登記；工具列「勢力聲望」（綠色按鈕跳出視窗）選勢力看聲望階級，每一階列出要到這個階級才能接的任務（`/mission/factions/<id>/reputation`、`/mission/factions/ladders`） |
| 玩家站根路徑 | http://localhost:8090/ | 導到 `/player/me`；未登入者直接進玩家頁（只看得到不用登入的分頁，會員分頁藏起來，右上角登入）。給玩家發網址直接用根路徑就好。玩家頁面一律在 `/player/` 底下、後台頁面一律在 `/admin/` 底下；舊網址（`/me`、`/login`、`/register`、玩家站上的 `/mining` 這類後台頁）會自動導到新位置。頁面網址跟 API 前綴同名（例如 `/player/me`）時，nginx 用 `Sec-Fetch-Mode: navigate` 判斷整頁導覽回 SPA、fetch 才轉給 api |
| 玩家站上的後台 | http://localhost:8090/admin/login | 同一份 SPA 也含後台頁面，網址在 `/admin/` 底下（例如 `/admin/mining`）。管理員平常請走 8080 |

> **兩個登入頁是不同的身分體系，用錯頁面會一直顯示帳號或密碼錯誤**：
> 玩家用 `/player/login`（查 `players` 集合），後台管理員用 `/admin/login`（查 `users` 集合）。
> 兩頁互相有導引連結，路徑定義在 `frontend/src/router/index.js` 的
> `PLAYER_LOGIN_PATH` / `ADMIN_LOGIN_PATH`（會依 build 自動切換：
> 管理後台那個 build 的 base 本來就是 `/admin/`，所以它的後台登入頁
> 就是 `:8080/admin/login`，玩家登入頁則是 `:8080/admin/player/login`）。
>
> 玩家站的頁面在 8080 也連得到（同一份 SPA），但 base path 是 `/admin/`，
> 所以路徑會變成 `http://localhost:8080/admin/player/me`。正式使用請走 8090。

### API 與文件

| 端點 | URL | 說明 |
|------|-----|------|
| API 文件 | 後台「系統 › API 文件」（`/admin/api-docs`） | 只給管理員（`views/ApiDocsView.vue`，後端 `GET /data/api-spec`）：依分類列出端點，可搜尋、篩選方法，點開看參數／請求內容／回應，可下載 JSON。Swagger UI `/apidocs` 與 `/apispec_1.json` 也只接受 admin token（瀏覽器直接開會 401）。端點文件寫在各 view 的 docstring（`---` 以下是 YAML），寫壞會讓整份文件 500，`tests/test_api_docs.py` 會抓 |
| 新聞寫入 API | `POST /news/ingest`（標頭 `X-API-Key: sct_…`） | 外部程式寫入新聞：後台「新聞」頁最下面（只有 admin）建立 API 金鑰，金鑰只顯示一次、資料庫只存雜湊（`src/models/api_key.py`，資料表 `api_keys`），停用立刻失效。內容是一則或多則（最多 50），欄位 title（必填）、body（Markdown）、cover_url、source_url、tags、pinned、published_at（ISO 8601）；同一個 source_url 再送一次是更新；一則不合法整批不寫。每分鐘最多 60 次。範例見後台「新聞 › API 金鑰 › 呼叫範例」，測試 `tests/test_news.py` |
| API 說明頁 | http://localhost:8080/docs/ | `app/docs/` 提供的靜態說明 |
| Nginx 健康檢查 | http://localhost:8080/nginx-health | 回傳 `ok` |
| Flask 健康檢查 | http://localhost:8080/ | 回傳 `ok`（api 容器的 healthcheck 打這支） |
| Nginx（HTTPS） | https://localhost:8443 | 啟用 SSL 模式時；埠號可用 `.env` 的 `HTTPS_PORT` 覆寫 |

埠號都可以在 `.env` 覆寫：`HTTP_PORT`（8080）、`HTTPS_PORT`（8443）、`WEB_PORT`（8090）。
8080 而不是 80 是因為原本跟另一個本機專案衝突。

### 資料庫

⚠️ 三個資料庫的埠號**只綁在 127.0.0.1**（見 `docker-compose.db.yml`）。
Docker 的 port 發佈會直接寫 iptables、繞過 ufw，綁 0.0.0.0 等於對整個網路開放 ——
而 MongoDB 目前沒有開 `--auth`。要從別台機器連請用 SSH tunnel，
不要改成 0.0.0.0；真的需要時用 `.env` 的 `DB_BIND_HOST` 覆寫。

| 服務 | 位址 | 說明 |
|------|-----|------|
| MySQL | `127.0.0.1:3306` | **預設不啟動**（`profiles: ["mysql"]`）—— 專案沒有任何程式用到它。要用：填好 `.env` 的 `MYSQL_ROOT_PASSWORD` / `MYSQL_PASSWORD` 後 `docker compose --profile mysql up -d mysql` |
| MongoDB | `127.0.0.1:27017` | **無 auth**。DB 名稱見 `conf/config.ini` 的 `[MONGO] MONGO_DB`（預設 `flask_app`，**不是** `.env` 的 `MYSQL_DATABASE`）；埠號可用 `MONGO_PORT` 覆寫 |
| Redis | `127.0.0.1:6379` | 密碼見 `.env` 的 `REDIS_PASSWORD`；埠號可用 `REDIS_PORT` 覆寫。DB 0 給 rate limit，DB 1 給 Celery broker |

---

## 目錄

- [部署步驟（正式站，先看這裡）](#部署步驟正式站先看這裡)
- [本地服務入口](#本地服務入口)
- [專案結構](#專案結構)
- [環境事實](#環境事實)
- [快速開始（本機）](#快速開始本機)
- [Docker 部署](#docker-部署)
- [域名部署（HTTPS）](#域名部署https)
- [主機 nginx 部署](#主機-nginx-部署)
- [登記藍圖資料（批量登記）](#登記藍圖資料批量登記)
- [藍圖材料試算](#藍圖材料試算)
- [遊戲資料同步](#遊戲資料同步)
- [Discord bot](#discord-bot)
- [API 說明](#api-說明)
- [備份與還原](#備份與還原)
- [危險操作清單](#危險操作清單)
- [設定檔說明](#設定檔說明)
- [擴充模組教學](#擴充模組教學)
- [注意事項](#注意事項)
- [AI 協作制度](#ai-協作制度)

---

## 專案結構

```
StarCitizenToolWeb/
├── run.py                              # 啟動入口（自動產生 SECRET_KEY、建立預設 admin）
├── celery_worker.py                    # Celery worker / beat 入口
├── gunicorn.py                         # Gunicorn 設定
│
├── docker-compose.yml.default          # 入口主檔（include 以下五個服務檔）
├── docker-compose.db.yml               # MongoDB + MySQL + Redis
├── docker-compose.api.yml              # Flask API
├── docker-compose.worker.yml           # Celery worker + beat
├── docker-compose.bot.yml              # Discord bot          ← 星際公民功能
├── docker-compose.web.yml              # 玩家/藍圖/戰利品前端（nginx + frontend/dist-web 靜態檔）
├── docker-compose.nginx.yml            # nginx（api 反向代理）
│
├── frontend/                           # Vue 3 後台管理 UI
│
├── app/                                # Flask 藍圖
│   ├── auth/ user/ admin/ log/ device/ docs/ sample/
│   ├── item/view.py                    # /item/       遊戲主檔查詢（唯讀）
│   └── inventory/view.py               # /inventory/  庫存查詢與異動
│
├── bot/                                # Discord bot（斜線指令）
│   ├── main.py                         # 進入點：python -m bot.main
│   ├── db.py                           # 把 src/models 的同步呼叫包成 async
│   ├── ui.py                           # embed 樣式、分頁按鈕、權限判斷
│   ├── completers.py                   # autocomplete（value 一律是遊戲 uuid）
│   └── cogs/                           # binding / inventory / stock / prices
│
├── src/
│   ├── __init__.py                     # 讀取全部設定參數
│   ├── mongo.py                        # MongoDB singleton + ensure_indexes()
│   ├── scdata.py                        # 社群 API 抓取與欄位映射
│   ├── permissions.py                  # @require_role 裝飾器
│   └── models/
│       ├── user.py log.py device_token.py user_template.py
│       ├── item.py                     # 主檔唯讀模型（Item / Vehicle / Commodity）
│       └── inventory.py                # 庫存邏輯（Web 與 bot 共用的單一事實來源）
│
├── tasks/
│   ├── celeryconfig.py                 # Beat 排程
│   ├── scheduled.py                    # 清日誌、健康檢查
│   └── scdata_sync.py                  # 遊戲主檔同步
│
├── conf/                               # config.ini、nginx 設定
└── tests/                              # pytest（mongomock，不需外部服務）
```

### 資料流與所有權

```
tasks/scdata_sync.py ──寫入──→ item_master / vehicle_master / commodity_master
                                        ↑ 唯讀
                     src/models/item.py ┘

src/models/inventory.py ──讀寫──→ inventory / inventory_log / discord_bindings
        ↑                    ↑
app/inventory/view.py     bot/cogs/
```

**單向所有權**：`scdata_sync` 是三個 `*_master` 的唯一寫入者，應用層只讀；
反過來同步任務完全不碰 `inventory`。要加主檔欄位就改 `src/scdata.py` 的 mapper
再重跑一次同步，不要在應用層補資料。

**庫存邏輯只有一份**：`src/models/inventory.py`。Web API 直接呼叫，Discord bot
透過 `bot/db.py` 用 `asyncio.to_thread` 呼叫同一份程式碼。不要各自實作。

---

## 環境事實

> 這一節是**當下為真的環境現狀**。環境有變動（換版本、開 port、加金鑰）時要當場更新。
> 依規定不記錄任何密碼、token、私鑰內容。

### 主機規格（sctw｜星際公民工具網站）

| 項目 | 最低限度 | 建議舒適 |
|---|---|---|
| vCPU | 1 | 2 |
| RAM | 1 GB | 2 GB |
| Disk | 15 GB | 25 GB |
| Swap | 1 GB | 2 GB |

一整套會跑起 **8 個容器**（nginx、web、api、worker、beat、bot、mongo、redis；
mysql 預設不啟動），所以「最低限度」那一欄的 swap **不是選配**，是必要的 ——
mongo 加上兩個 Python 容器就會把 1 GB 記憶體用得很緊。
（若額外啟用 mysql profile，MySQL 8 光預設 buffer pool 就會再吃掉好幾百 MB。）

在 1～2 vCPU 的機器上，記得壓 Gunicorn 的 worker 數。`gunicorn.py` 的預設是
`(vCPU × 2) + 1`，2 vCPU 就會開 5 個 worker，每個都是完整的 Python 行程
（Flask + pymongo 各載一份），光 api 就可能吃掉 400–600 MB：

```bash
# .env
WORKERS=2      # 小機器建議 2，不要用預設值
```

Disk 的大宗是 Docker image（多階段建置後 api image 約數百 MB）與 MongoDB 的
遊戲主檔 —— `item_master` 一萬多筆、`blueprint_master` 一千多筆，且同步策略是
**只標記 `is_current=False` 不刪除**，所以會隨遊戲改版單調成長，長期要留餘裕。

### 服務版本

| 服務 | 版本 | 來源 | 關鍵設定事實 |
|---|---|---|---|
| Flask API | python:3.13-slim | 本地建置 | Gunicorn，非 root（uid 1001）執行 |
| Celery worker / beat | 同 api image | — | worker `--concurrency=2`；beat schedule 存 `/tmp/celerybeat-schedule` |
| Discord bot | 同 api image | — | 斜線指令；不需 Message Content Intent |
| nginx | nginx:1.26-alpine | Docker Hub | 對外唯一入口；模式由 `NGINX_MODE` 決定 |
| MongoDB | mongo:7 | Docker Hub | **獨立節點，非 replica set → 不支援多文件交易** |
| MySQL | mysql:8.0 | Docker Hub | `caching_sha2_password` |
| Redis | redis:7-alpine | Docker Hub | `requirepass`；DB 0 = Rate Limit，DB 1 = Celery broker |

MongoDB 是獨立節點這件事會直接影響移庫的一致性保證，見[併發與一致性](#併發與一致性)。

### Port 對照表

| Port | 服務 | 開放範圍 |
|---|---|---|
| 80 / 443 | nginx | **對外** |
| 5000 | api | 僅 compose 內網（`expose`，未映射到主機）。主機 nginx 模式下綁 `127.0.0.1:5000` |
| 27017 | mongo | 僅 compose 內網，**不映射到主機** |
| 3306 | mysql | 僅 compose 內網，**不映射到主機** |
| 6379 | redis | 僅 compose 內網，**不映射到主機** |

三個資料庫都沒有對主機映射 port。要連進去一律走 `docker compose exec`。

### `.env` 欄位清單

只列欄位名與用途，值請見 `.env.default`。標 🔑 的是機密，正式環境必須改掉範本預設值。

| 欄位 | 用途 |
|---|---|
| `FLASK_PORT` | Flask 內部埠號 |
| `JWT_ACCESS_TOKEN_EXPIRES_HOURS` | Access token 有效時數 |
| `CORS_ORIGIN` | 額外允許的來源（逗號分隔）；`localhost:5173` 已內建 |
| 🔑 `ADMIN_PASSWORD` | 首次啟動建立 admin 帳號的密碼 |
| 🔑 `MYSQL_ROOT_PASSWORD` / `MYSQL_PASSWORD` | MySQL root / 應用程式帳號密碼 |
| `MYSQL_DATABASE` / `MYSQL_USER` | MySQL 資料庫與帳號名稱 |
| 🔑 `REDIS_PASSWORD` | Redis 密碼 |
| `NGINX_MODE` | `http` / `cloudflare` / `https-letsencrypt` |
| `DOMAIN` | 對外域名（http 模式填 `_`） |
| `CF_CERT_DIR` | Cloudflare Origin CA 憑證目錄 |
| 🔑 `UEX_API_TOKEN` | UEX Corp API token；也可以直接在後台「資料同步排程」的 UEX 那一列設定（後台設定優先）。兩邊都沒設則跳過 UEX 同步。取得方式見下方[金鑰與憑證盤點](#金鑰與憑證盤點) |
| `WMS_SCOPE_ID` | 庫存範圍。**Web 與 bot 必須相同才會看到同一份庫存** |
| `WMS_OPERATOR_ROLE` | 動公會共享庫需要的 Discord 角色；留空 = 退回要求 Manage Server 權限 |
| 🔑 `DISCORD_TOKEN` | Discord bot token；也可以在後台「系統設定 › Discord」填（後台優先）。都沒有時 bot 容器不結束，每 30 秒再讀一次設定 |
| `DISCORD_GUILD_ID` | Discord 伺服器 ID；也可以在後台填（後台優先）；都留空則註冊全域指令 |

`conf/config.ini` 的欄位見[設定檔說明](#設定檔說明)。

### 金鑰與憑證盤點

| 項目 | 用途 | 所在位置 | 備註 |
|---|---|---|---|
| `SECRET_KEY` | Flask session + JWT 簽章 | `conf/flask.json` | 首次啟動自動產生；已 gitignore。**換掉會使所有既有 token 失效** |
| Cloudflare Origin CA | nginx TLS | `CF_CERT_DIR` 指向的目錄 | RSA，有效期 15 年 |
| Let's Encrypt 憑證 | nginx TLS | `/etc/letsencrypt/live/<domain>/` | 90 天，certbot 自動續約 |
| UEX API token | 遊戲價格資料 | `.env` | 免費，可在 UEX 後台重新產生 |
| Discord bot token | Discord 登入 | `.env` | 洩漏時到 Developer Portal 按 Reset Token |

**取得 UEX API Token**（免費）：

1. 到 [uexcorp.space](https://uexcorp.space) 註冊／登入帳號（可用 Discord 帳號登入）
2. 前往 [My Apps](https://uexcorp.space/api/apps) 頁面
3. 建立一個新的 App（名稱隨意，例如 `sc-tool-web`）
4. 建立後產生的 access token 就是 `UEX_API_TOKEN`：在後台「資料同步排程」UEX 那一列按「設定 token」貼上即可（只有 admin，不用重啟）；
   或照舊填進 `.env` 後 `docker-compose restart api worker`

用量限制：每天 172,800 次請求（約每分鐘 120 次），超過會收到 `requests_limit_reached`。

### 外部服務依賴

| 服務 | 用途 | 風險 | 備註 |
|---|---|---|---|
| [Star Citizen Wiki API](https://api.star-citizen.wiki) | 物品 / 載具 / 商品 / 藍圖 / 勢力 / 任務 | 社群自費維運，無 SLA、無公開配額 | 見[排程打的上游 API](#排程打的上游-api) |
| [UEX Corp API 2.0](https://uexcorp.space/api/documentation) | 價格、終端位置 | 眾包資料可能與伺服器有落差 | 配額 120 req/min |
| GitHub raw（[scunpacked-data](https://github.com/StarCitizenWiki/scunpacked-data)、[繁中翻譯包](https://github.com/cosmo-chang-1701/sc-translation-pack)） | 翻譯、礦物、地點、藍圖品質、配裝、任務（合約） | 沒公開配額，流量大會回 429 | 全部項目共 10 個檔案（合約檔官方沒有，用有放的鏡像）；JSON 檔沒變動時上游回 304，不重新下載（見 `scdata_json_files`） |
| [RSI 官方商店](https://robertsspaceindustries.com/pledge/ship-upgrades)（升級工具背後的非公開端點） | CCU | 沒有公開配額 | 每輪 4 次請求（匿名 token、context、兩次 GraphQL），排程每 6 小時；不是文件化的 API，欄位可能隨官網改版變動 |
| [Open Hangar](https://openhangar.space)（`/api/store/catalog`，資料 CC BY 4.0） | Open Hangar 歷史 | 沒有公開配額 | 每輪 1 次請求，排程每天一次；第三方整理的歷史，畫面上用到要標註來源 |
| [SC CargoDeck](https://sccargodeck.com/mcp)（官方公開 MCP Server，`get_cargodeck_status`） | 遊戲版本 | 沒有公開配額 | 每輪 1 次請求，排程每小時一次；只取 LIVE／PTU 版本號（`src/game_version.py`），玩家頁頂端顯示 |
| GitHub（[sc-cargo.space](https://github.com/sccargospace/sc-cargo.space)，MIT） | 飛船貨物網格 | 檔案清單走 GitHub API（未登入 60 次/小時），檔案走 raw | 清單 1 次＋每艘船 1 個檔案（約 100 個） |
| [Google Drive API](https://developers.google.com/workspace/drive/api/guides/about-sdk) | 雲端備份 | OAuth 同意畫面停在「測試」狀態時，授權 7 天就過期 | 每輪約 4～5 次（換權杖、上傳、列出、清舊檔），排程每天一次 |
| Discord API | bot 指令 | 全域指令傳播最久約 1 小時 | — |

**解包資料來源（遊戲改版後 Wiki 還沒跟上時）**：scunpacked-data 可以換成同格式的社群鏡像（預設多一個 [Azharran/sc-unpacked-data](https://github.com/Azharran/sc-unpacked-data)，
設定檔 `[SCDATA] SCUNPACKED_MIRRORS = 名稱=網址,…` 可再加）。後台「資料同步排程 › 解包資料來源」選「自動」（預設）時，同步前讀各鏡像根目錄的
`_version.json`，挑遊戲 patch 最新的（官方沒有版本檔，當成跟 Wiki 主檔一樣；一樣新時用官方）；「解包比 Wiki 新時優先用解包」（預設關）開著時，
多來源合併（來源優先順序）會把 scunpacked 排到 Wiki 前面。換來源後，下一次同步礦物、地點、配裝、藍圖、翻譯才會用新的檔案
（`src/scunpacked_source.py`，API `GET/PUT /item/scunpacked-source`、`POST /item/scunpacked-source/check`）。
鏡像是社群自行解包、非官方，沒有授權說明，資料正確性以遊戲為準。
排程頁「上游 API」表多一欄「資料版本」：SC CargoDeck 的遊戲 LIVE／PTU（基準）、Wiki 主檔、目前用的解包鏡像版本，比 LIVE 舊的標「落後」；
「解包資料來源」卡就放在這張表正下方，方便對照（`app/item/view.py` 的 `_provider_versions`）。

**資料衝突時以 Wiki 為主、其他來源看得到**：多來源合併照來源優先順序（預設 Wiki 優先）取值，各來源的原始值都留在 `_merge.values`；
玩家頁資料庫 › 物品、艦船的「更多 › 其他來源資料」（列表 `has_alt` 才有按鈕）列出各來源的值（標出不同、採用哪個），
物品另外列出同名、被藏起來的補充物品（`GET /item/sources/<item|vehicle>/<id>`，`src/source_merge.py` 的 `sources_of`）。
補充物品（scunpacked／uex 補進物品主檔的）跟玩家看得到的 Wiki 物品同名（去頭尾空白、不分大小寫）時自動不顯示，原因「與 Wiki 同名（class_name）」；
Wiki 那筆被隱藏或下架、或只有補充這筆有 UEX 售價時照常顯示（`src/models/visibility.py`；UEX 價格同步後也會重算）。

**Wiki 還沒收錄的新船先用解包資料補上**：合併艦船時（「載具」「配裝」「CCU」「Open Hangar」「UEX 價格」同步後），解包的船
（`ship_loadout_master`）uuid 與 class_name 都不在 Wiki 艦船裡的補進 `vehicle_master`（`_source: 'scunpacked'`、`game_version` 留空）：
同名只留一筆、排除 NPC／任務／登船版，名稱去掉開頭廠商（`Anvil HM6 Auxilia` → `HM6 Auxilia`，原名放 `game_name`），與 Wiki 艦船同名的不補；
數值由欄位合併從解包帶入。Wiki 同步只管自己的船（`WIKI_SCOPES['vehicles']`），不會把補充船下架；Wiki 用同一個 uuid 收錄時整筆變成 Wiki 的，
用不同 uuid（class_name 相同）收錄時補充船下架，玩家的艦隊登記與願望清單轉到 Wiki 那筆（該玩家已經有 Wiki 那筆的不動）。
（`src/source_merge.py` 的 `_supplement_vehicles`、`_move_vehicle_refs`）

**Wiki 還沒收錄的物品、藍圖也用解包資料補上**：「物品」同步順便抓 scunpacked `fps-items.json`（個人裝備，只存基本資料到 `fps_item_master`），
跟艦船配件（`ship-items.json`）一起當物品的解包來源：Wiki 沒有的 uuid 補進 `item_master`（`_source: 'scunpacked'`，同名 Wiki 物品時自動隱藏），
有的只當欄位來源。「藍圖」同步後，`blueprint_quality_master`（scunpacked `blueprints.json`，多存產出物品 uuid／class／類型／等級、預設可用）
裡 Wiki 沒有的藍圖補進 `blueprint_master`（`_source: 'scunpacked'`：產出物品、各部位材料與數量（`ingredients[].slot`）、製作時間）；
解鎖任務數、拆解回收這些 Wiki 才有的留空。Wiki 同步只管自己的（`WIKI_SCOPES['blueprints']`），收錄同一個 uuid 後整筆換成 Wiki 的；
解包裡不見了的補充藍圖下架（`src/source_merge.py` 的 `supplement_blueprints`）。

**Wiki 還沒收錄的任務用合約解包資料補上**：「任務」同步跑完 Wiki 任務後，順便抓遊戲的合約定義（社群鏡像的
`contracts.jsonl.xz`，官方 scunpacked-data 沒有就試其他鏡像，都沒有就跳過；自己解包的是解包助手串好的 `contracts.jsonl`），
一行一行解壓、只留用得到的欄位（`src/scdata_contracts.py`，標題／說明先把代入文字換好）存進資料庫快取，對應成 `contract_master`。
多來源合併（`supplement_missions`）把合約照「標題＋勢力（沒有就用發布者）」併成一筆任務（同一個任務在不同地點／難度的變體，
藍圖池、星系、地點取聯集，報酬取範圍），跟 Wiki 任務 uuid、debug 名稱或標題相同的整組不補，其他補進 `mission_master`
（`_source: 'scunpacked'`，`WIKI_SCOPES['missions']` 排除）。報酬是遊戲依情況計算的沒有金額，畫面顯示「依情況計算」
（`reward_calculated`）；前置任務明細、敵人數量這些 Wiki 才有的留空。藍圖池裡直接有藍圖 uuid，任務列表的藍圖欄、
藍圖的任務數與「解鎖任務」視窗照常連動；補充藍圖的「解鎖任務數」（Wiki 才有的欄位）用任務資料庫自己算
（`supplement_blueprint_mission_counts`，任務、藍圖同步後各算一次）。

**自己解包（不用等社群鏡像）**：在裝了遊戲的 Windows 桌機跑「解包助手」（`sc-dump.ps1`），把遊戲資料解包後上傳回網站，
當成解包資料來源「自己解包（後台上傳）」（鏡像 key `self`；自動模式下跟其他鏡像一樣新時優先用自己的）。

- 準備（一次）：
  1. 安裝 [Docker Desktop](https://www.docker.com/products/docker-desktop/)（建議也裝 Git）。
  2. 下載 [unp4k v5.0.5](https://github.com/dolkensp/unp4k/releases/tag/v5.0.5) 的 `unp4k-suite-win-x64` 解壓縮。
  3. 後台「API 金鑰」建一把權限 `scdump:write` 的金鑰。
  4. 後台「資料同步排程 › 解包資料來源 › 下載解包助手」（網站網址與要打包的檔案清單已填好）。
  5. 檔案按右鍵「內容 › 解除封鎖」。
- 每次改版：
  1. 遊戲更新完、關掉遊戲。
  2. 在 PowerShell 執行 `powershell -ExecutionPolicy Bypass -File .\sc-dump.ps1`。第一次會問遊戲資料夾、unp4k 資料夾、工作資料夾與金鑰，金鑰用 Windows 帳號加密存在 `sc-dump.config.json`。
  3. 腳本會：
     1. 讀 `LIVE\build_manifest.id` 的版本。
     2. 下載或更新 [ScDataDumper](https://github.com/octfx/ScDataDumper)。
     3. 用 unp4k 解出 `*.xml`、`*.ini`、`*.socpak`，再用 unforge 轉換。
     4. 用 `docker compose exec scdatadumper php cli.php load:data import export` 輸出 JSON。
     5. 合約的 `contracts/*.json` 串成一行一筆的 `contracts.jsonl`，再只挑同步會用到的 10 個檔案加上 `_version.json` 壓成 zip。
     6. 用 `curl.exe` 上傳到 `POST /item/scdump/upload`（`X-API-Key`）。
  4. 網站收下後馬上派送「翻譯、物品、藍圖、任務、礦物、地點、配裝」同步。
  5. 大約需要 20～60 分鐘、30 GB 左右的空間，解包的原始檔跑完會刪掉（`-KeepFiles` 保留）。
  6. 其他參數：`-Version`、`-SkipExtract`、`-SkipDump`、`-NoUpload`、`-NoSync`、`-Reset`。
- 伺服器端：
  - zip 只收需要的檔案（防路徑穿越、壓縮炸彈：上傳上限 500 MB、解開上限 4 GB），解到暫存資料夾全部成功才換掉上一份，只留一份。
  - 存在 `SCDUMP_DIR`（預設 `data/scdump/current/`，compose 掛 `./data/scdump`，api 可寫、worker 唯讀）。
  - 同步時直接讀檔，用 SHA-256 當 ETag 存進資料庫快取。這份沒有的檔案改抓官方。
  - nginx 對 `/item/scdump/upload` 放寬 body 上限（跟軟體下載上傳同一個 location）。
  - 程式在 `src/scdump.py`、`src/scdump_helper.ps1`，API 在 `GET/DELETE /item/scdump`、`GET /item/scdump/helper`。
- 解包內容屬於遊戲公司，只拿來顯示資料，不要公開散佈原始檔。

---

## 快速開始（本機）

### 1. 複製設定檔

```bash
cp conf/config.ini.default conf/config.ini
cp .env.default .env
```

> `conf/flask.json` 由 `run.py` 首次啟動自動建立並寫入 `SECRET_KEY`，無需手動複製。

### 2. 設定資料庫連線

編輯 `conf/config.ini`（不需要的資料庫保持預設值即可）：

```ini
[MONGO]
MONGO_URI=mongodb://localhost:27017
MONGO_DB=flask_app

[REDIS]
REDIS_HOST=localhost
```

### 3. 安裝套件並啟動

```bash
pip install -r requirements.txt
python run.py
```

首次啟動會自動建立預設帳號 `admin / admin`，**請立即登入後台修改密碼**。

| 服務 | 網址 |
|---|---|
| 後台管理 | http://127.0.0.1:5000/admin/ |
| Swagger UI | http://127.0.0.1:5000/apidocs |

### 4. 灌入遊戲資料

主檔是空的，前端與 bot 的搜尋都會沒有結果。先跑一次同步（約 5～10 分鐘）：

```bash
python -c "from tasks.scdata_sync import sync_scdata; print(sync_scdata(with_uex=False))"
```

### 5. 前端開發（Vue）

```bash
cd frontend
npm install
npm run dev     # http://localhost:5173/admin/
```

> Flask（port 5000）必須同時執行，Vite 才能正確代理 API 請求。

```bash
npm run build   # 輸出至 ../app/static/admin/
```

> Docker 部署時 build 由 Dockerfile multi-stage 自動處理，**不需手動執行**。

### 6. 執行測試

```bash
pip install -r requirements-test.txt
pytest -n auto                      # 全套（約 1170 個，mongomock、不需外部服務）；-n auto＝依 CPU 核心數平行跑（pytest-xdist）
pytest                              # 不平行（除錯、看完整輸出時用）
pytest tests/test_inventory.py -v   # 只跑庫存邏輯
pytest -k capacity                  # 只跑容量計算相關

cd frontend
npm run lint                        # ESLint（只開抓錯誤的規則：eslint:recommended＋vue essential）
npm test                            # 前端純函式測試（src/utils/*.test.mjs）
```

---

## Docker 部署

架構：`nginx（對外）→ api（Flask）→ MongoDB / MySQL / Redis`

```
使用者 → nginx:80 → api:5000 → MongoDB / MySQL / Redis
                 ↘ worker / beat（背景任務 + 遊戲資料同步）
                 ↘ bot（Discord 斜線指令）
```

### 1. 準備設定檔

```bash
cp docker-compose.yml.default docker-compose.yml
cp .env.default .env
cp conf/config.ini.default conf/config.ini
```

編輯 `.env`：**`ADMIN_PASSWORD` 與 `REDIS_PASSWORD` 一定要填強密碼**
（範本值是公開的，填了範本值或留空 api / worker 會直接拒絕啟動，
見 `src/secret_guard.py`），並填入 `DISCORD_TOKEN`（不用 bot 就留空）。
`MYSQL_*` 留空即可 —— mysql 服務預設不啟動。

### 2. 調整 config.ini（主機名稱改為 Docker 服務名稱）

```ini
[MONGO]
MONGO_URI=mongodb://mongo:27017
MONGO_DB=flask_app

[MYSQL]
MYSQL_HOST=mysql
MYSQL_USER=flask_user
MYSQL_DB=flask_app

[REDIS]
REDIS_HOST=redis
```

⚠️ **密碼不要寫進 config.ini** —— 這個檔案裡只放主機名稱之類的非機密設定。
機密值一律從 `.env` 讀（`src/__init__.py` 的 `_secret`：環境變數優先，
config.ini 只是舊環境的相容 fallback）。原本兩邊都要維護同一組密碼，
對不上就是連不上，而且輪替之後很容易把真密碼提交進版控。

### 3. 首次部署

```bash
# 要寫檔的資料夾先建好、交給容器裡的 appuser（uid 1001）。不先建的話 docker 會用 root 建，
# 軟體下載上傳、艦船圖片下載都會寫不進去（後台「工具網站 › 軟體下載」與排程頁會顯示「無法寫入」）
mkdir -p data/software data/ship_images && sudo chown -R 1001:1001 data/software data/ship_images
docker compose up -d --build
```

> `--build` 會執行 multi-stage build：`api` 容器在內部跑 `npm run build`（後台管理介面）
> 打包後再建置 Flask image；`web` 容器（見 `docker/Dockerfile.web`）則在內部跑
> `npm run build:web`（玩家/藍圖/戰利品前端）。兩邊都不需要在本機手動 build，
> `docker compose up -d --build` 會自動處理。之後只改 Python 程式碼時重啟即可；
> 只有異動 `frontend/`、`requirements.txt`、`Dockerfile` / `Dockerfile.web`
> 才需要再加 `--build`。

### 4. 驗證清單（部署後立即執行，全過才算完成）

```bash
# ① 所有服務健康
docker compose ps
#    api / mongo / redis / nginx / web / worker / beat / bot 應為 Up (healthy)
#    worker：celery inspect ping 自己；beat：排程檔 10 分鐘內有更新；bot：心跳檔 3 分鐘內有更新（bot/health.py）
#    mysql 不會出現 —— 它在 profiles: ["mysql"] 裡，預設不啟動

# ② 健康端點
curl -f http://localhost/ && echo                    # 預期 ok

# ③ 登入取得 token
curl -sf -X POST http://localhost/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<你的 ADMIN_PASSWORD>"}'
#    預期 {"success": true, "token": "...", "role": "admin"}

# ④ 後台 UI 有內容（不是 404、不是空白）
curl -sf http://localhost/admin/ | head -c 200

# ⑤ bot 已連上 Discord（若有設 DISCORD_TOKEN）
docker compose logs bot --tail 20 | grep -E "已登入為|已同步"

# ⑥ 遊戲資料同步狀態
docker compose exec -T mongo mongosh flask_app --quiet --eval \
  'db.item_master.countDocuments({is_current:true})'
#    首次部署會是 0，跑過同步後應為約 12,000
```

任一項不過 → 依下方回滾步驟處理，**不要在正式環境現場 debug**。

### 5. 回滾

正式環境部署前先做快照，否則回滾無所依據。

```bash
# ── 事前快照（執行 up -d 之前）─────────────────────────────
mkdir -p .deploy
git rev-parse HEAD > .deploy/rev.txt                    # 記錄目前版本
cp .env .deploy/env.$(date +%Y%m%d%H%M).bak             # 備份設定
cp conf/config.ini .deploy/config.ini.$(date +%Y%m%d%H%M).bak
docker compose exec -T mongo mongodump --archive \
  --db=flask_app --gzip > .deploy/mongo.pre.gz          # 資料備份
docker image inspect python-flask-api:latest \
  --format '{{.Id}}' > .deploy/image.txt                # 記錄目前 image

# ── 回滾（驗證未全過就執行）───────────────────────────────
git checkout $(cat .deploy/rev.txt)
cp .deploy/env.<timestamp>.bak .env
cp .deploy/config.ini.<timestamp>.bak conf/config.ini
docker compose up -d --build
# 重跑上面的驗證清單 ①～④

# ── 只有資料寫壞才需要還原資料（會覆蓋現有資料）──────────
# ⛔ 破壞性操作，先確認 mongo.pre.gz 可讀，見「備份與還原」
```

**回滾決策點**：部署後 10 分鐘內驗證清單未全過即回滾。

### 服務一覽

| 服務 | 映像 | 說明 |
|---|---|---|
| `nginx` | nginx:1.26-alpine | 反向代理，對外唯一入口（80 / 443） |
| `api` | 本地建置（python:3.13-slim） | Flask API，非 root 執行 |
| `worker` | 同 `api` image | Celery worker（含遊戲資料同步） |
| `beat` | 同 `api` image | Celery beat（排程） |
| `bot` | 同 `api` image | Discord bot |
| `mongo` | mongo:7 | 主檔 + 庫存 + 使用者 + 日誌 |
| `mysql` | mysql:8.0 | **預設不啟動**（`profiles: ["mysql"]`），專案沒有程式用到 |
| `redis` | redis:7-alpine | Rate Limiting + Celery broker |

| 服務 | 網址 |
|---|---|
| 後台管理 | http://localhost/admin/ |
| Swagger UI | http://localhost/apidocs |
| 健康檢查 | http://localhost/ |

### 常用指令

```bash
docker compose ps                      # 各服務狀態
docker compose logs -f api             # Flask 日誌
docker compose logs -f worker          # Celery worker（同步進度看這裡）
docker compose logs -f bot             # Discord bot
docker compose exec api bash           # 進入容器
docker compose restart api             # 重啟 Flask（Python 程式碼異動後）
docker compose restart bot             # 重啟 bot（改了 bot/ 之後）
docker compose restart nginx           # 重載 nginx 設定
docker compose down                    # 停止所有服務（資料保留）
docker compose build --no-cache api    # 重新建置 Flask + Vue
```

---

## 域名部署（HTTPS）

nginx 模式透過 `.env` 的 `NGINX_MODE` 控制，不需手動換設定檔，改完重啟即可。

| `NGINX_MODE` | 說明 | 適用情境 |
|---|---|---|
| `http` | 純 HTTP（預設） | 本機、無域名、內網 |
| `cloudflare` | Cloudflare Origin CA SSL | 域名走 Cloudflare 代理 |
| `https-letsencrypt` | Let's Encrypt SSL | 自行管理憑證 |

### 模式一：HTTP（預設）

```env
NGINX_MODE=http
DOMAIN=_
```

### 模式二：Cloudflare SSL

#### 1. DNS 設定

Cloudflare Dashboard → 你的域名 → DNS → 新增 A Record：

```
類型   名稱   值              Proxy
A      @      伺服器 IP       ☁ Proxied
```

#### 2. 伺服器開放 Port

```bash
ufw allow 80 && ufw allow 443
```

#### 3. 建立 Cloudflare Origin CA 憑證

Cloudflare Dashboard → **SSL/TLS → Origin Server → Create Certificate**，
選 RSA、有效期 15 年，複製 **Origin Certificate** 與 **Private Key**。

```bash
mkdir -p /etc/ssl/cloudflare

# ⛔ 若目錄已有憑證，先備份再覆寫 —— 覆蓋掉正在使用的私鑰會導致 nginx 起不來
[ -f /etc/ssl/cloudflare/origin.key ] && \
  cp -a /etc/ssl/cloudflare /etc/ssl/cloudflare.$(date +%Y%m%d%H%M).bak

nano /etc/ssl/cloudflare/origin.pem   # 貼上 Origin Certificate
nano /etc/ssl/cloudflare/origin.key   # 貼上 Private Key
chmod 600 /etc/ssl/cloudflare/origin.key
```

#### 4. 事前快照

```bash
cp .env .deploy/env.$(date +%Y%m%d%H%M).bak
```

#### 5. 更新 `.env` 並啟動

```env
NGINX_MODE=cloudflare
DOMAIN=your.domain.com
CF_CERT_DIR=/etc/ssl/cloudflare
```

```bash
docker compose up -d
```

#### 6. 驗證清單

```bash
docker compose ps nginx                                  # Up (healthy)
docker compose exec nginx nginx -t                       # 設定語法正確
curl -fsI https://your.domain.com/ | head -1             # 200
curl -fs https://your.domain.com/ && echo                # ok
echo | openssl s_client -connect your.domain.com:443 \
  -servername your.domain.com 2>/dev/null | \
  openssl x509 -noout -dates                             # 憑證有效期
```

#### 7. 回滾

```bash
cp .deploy/env.<timestamp>.bak .env      # NGINX_MODE 回到 http
docker compose up -d nginx
curl -fs http://<伺服器IP>/ && echo      # 確認服務恢復
# 憑證有備份的話：rm -rf /etc/ssl/cloudflare && mv /etc/ssl/cloudflare.<ts>.bak /etc/ssl/cloudflare
```

> Cloudflare SSL/TLS 模式記得設為 **Full (Strict)**，確保端對端加密。

---

## 反向代理與真實 IP

登入失敗鎖定（同一 IP 15 分鐘失敗 20 次）、操作紀錄的 IP、Flask-Limiter 限流，都靠 `request.remote_addr`
分辨訪客。api 的 `ProxyFix(x_for=1)` **只信任最後一層代理**，所以前面每一層 nginx 都要把真實 IP 還原好，
否則所有訪客會變成同一個 Docker 閘道 IP（例如 `172.19.0.1`）——IP 鎖定變成全站鎖定、操作紀錄 IP 失去意義。

典型路徑：`訪客 → Cloudflare → 主機 nginx → 容器 nginx（web 或 nginx）→ api`

| 哪一層 | 要做什麼 | 本專案 |
|---|---|---|
| 主機 nginx（走 Cloudflare） | 只信任 Cloudflare IP 段送來的 `CF-Connecting-IP`：`set_real_ip_from <Cloudflare IP 段>` ＋ `real_ip_header CF-Connecting-IP` | 範本 `conf/nginx/host/cloudflare.conf`（IP 段清單：<https://www.cloudflare.com/ips/>） |
| 主機 nginx（不走 Cloudflare） | 至少用 `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for` 把訪客 IP 傳下去 | `conf/nginx/host/http.conf`、`https-letsencrypt.conf` |
| 容器 nginx（web／nginx http 模式） | 信任 Docker 私有網段送來的 `X-Forwarded-For`：`set_real_ip_from 172.16.0.0/12` ＋ `real_ip_header X-Forwarded-For` ＋ `real_ip_recursive on` | 已內建於 `conf/nginx-web/default.conf`、`conf/nginx/conf.d/default.conf.http.template` |

驗證：從外部登入失敗一次，到後台「操作紀錄」看 IP 是不是自己的公網 IP；直接連主機並偽造
`X-Forwarded-For`／`CF-Connecting-IP` 時不應該被採信。設定錯的話，api 的 log 會每 10 分鐘出現一次
「來源 IP 是私有網段 …，但 X-Forwarded-For 帶有公網 IP」的警告（`app/__init__.py` 的 `warn_if_real_ip_lost`）。

## 主機 nginx 部署

**適用情境**：主機上已安裝 nginx（或已有其他服務佔用 80/443），不想在 Docker 中再跑一個 nginx。

```
使用者 → 主機 nginx:80/443 → 127.0.0.1:5000（Docker api 容器）→ 資料庫容器
```

### Step 1：準備 no-nginx compose 檔

```bash
cp docker-compose.no-nginx.yml.sample docker-compose.no-nginx.yml
cp .env.default .env
cp conf/config.ini.default conf/config.ini
```

> 此檔已將 `api` 的 port 綁定為 `127.0.0.1:5000`，只讓主機 nginx 連入，不直接對外暴露。

調整 `conf/config.ini` 的主機名稱（同 Docker 部署 Step 2）。

### Step 2：安裝 nginx（Ubuntu / Debian）

```bash
sudo apt update && sudo apt install -y nginx
sudo systemctl enable --now nginx
```

### Step 3：事前快照

```bash
sudo mkdir -p /root/nginx-backup
sudo cp -a /etc/nginx/sites-available /root/nginx-backup/sites-available.$(date +%Y%m%d%H%M)
sudo cp -a /etc/nginx/sites-enabled   /root/nginx-backup/sites-enabled.$(date +%Y%m%d%H%M)
```

> 站台設定（`conf/nginx/host/*.conf`）在 server 層加了安全標頭：`X-Content-Type-Options`、`X-Frame-Options: DENY`、
> `Content-Security-Policy: frame-ancestors 'none'`、`Referrer-Policy`，HTTPS 版另有 HSTS（一年，不含子網域）；
> 上游（Flask、玩家站 nginx）送的同名標頭先 `proxy_hide_header` 藏掉，免得重複。location 裡自己寫 `add_header` 的話
> server 層的不會繼承，要在那個 location 再寫一次。玩家站容器用 `conf/nginx-web/security-headers.conf`（不含 HSTS）。
> 驗證：`curl -sI https://<網站>/ | grep -iE 'x-frame|nosniff|referrer|strict-transport|security-policy'`
>
> 完整的 CSP（`default-src 'self'; script-src 'self'…`）目前是 `Content-Security-Policy-Report-Only`：只回報不阻擋。
> 部署後開瀏覽器開發者工具的主控台逛一圈（玩家站各分頁、後台、`/apidocs`），沒有 CSP 回報再把那一行改成正式的
> `Content-Security-Policy`（主機 nginx 與 `conf/nginx-web/security-headers.conf` 兩處）。登入 token 存在 localStorage，CSP 是 XSS 的第二道防線。

### Step 4：建立站台設定

```bash
# ── 模式一：HTTP ────────────────────────────────────────────────
sudo cp conf/nginx/host/http.conf /etc/nginx/sites-available/sc-tool
sudo nano /etc/nginx/sites-available/sc-tool
# 將 YOUR_DOMAIN 改為實際域名，或改為 _ 接受所有請求

# ── 模式二：Cloudflare Origin CA SSL ──────────────────────────
# 前置：建立 Cloudflare 憑證（見上方模式二）
sudo cp conf/nginx/host/cloudflare.conf /etc/nginx/sites-available/sc-tool
sudo nano /etc/nginx/sites-available/sc-tool     # YOUR_DOMAIN 共 2 處

# ── 模式三：Let's Encrypt SSL ──────────────────────────────────
sudo apt install -y certbot python3-certbot-nginx
# 先用模式一啟動 nginx，再申請憑證：
sudo certbot certonly --nginx -d your.domain.com
sudo cp conf/nginx/host/https-letsencrypt.conf /etc/nginx/sites-available/sc-tool
sudo nano /etc/nginx/sites-available/sc-tool     # YOUR_DOMAIN 共 4 處
```

> 三個範本檔的 log 路徑都寫死為 `/var/log/nginx/flask-app-{access,error}.log`。
> 要改成別的名稱請一併編輯 conf 檔內的 `access_log` / `error_log` 兩行。

### Step 5：啟用站台並重載

```bash
sudo ln -sf /etc/nginx/sites-available/sc-tool /etc/nginx/sites-enabled/sc-tool
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t                        # 語法錯誤就停在這裡，不要 reload
sudo systemctl reload nginx          # reload 不中斷連線，優先用這個
```

### Step 6：啟動 Docker 容器

```bash
docker compose -f docker-compose.no-nginx.yml up -d --build
```

### Step 7：驗證清單

```bash
sudo nginx -t                                        # 設定語法正確
systemctl is-active nginx                            # active
docker compose -f docker-compose.no-nginx.yml ps     # api 為 Up (healthy)
curl -fs http://127.0.0.1:5000/ && echo              # 容器直連 → ok
curl -fs http://your.domain.com/ && echo             # 經 nginx → ok
sudo tail -5 /var/log/nginx/flask-app-error.log      # 無新錯誤
```

### Step 8：回滾

```bash
sudo rm -f /etc/nginx/sites-enabled/sc-tool
sudo cp -a /root/nginx-backup/sites-enabled.<timestamp>/. /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
docker compose -f docker-compose.no-nginx.yml down
```

### 常用指令

```bash
sudo nginx -t                                        # 驗證設定語法
sudo systemctl reload nginx                          # 重載（不中斷連線）
sudo tail -f /var/log/nginx/flask-app-error.log      # 錯誤日誌
sudo tail -f /var/log/nginx/flask-app-access.log     # 訪問日誌
sudo certbot renew --dry-run                         # 測試自動續約
```

---

## 登記藍圖資料（批量登記）

玩家頁「藍圖 → 登記藍圖資料」（`components/BlueprintMasterBrowser.vue` 的玩家模式，傳 `registeredUuids` 就能登記）。
原本只能用搜尋框一張一張登記，遊戲一次解鎖十幾張圖時要重複十幾次；
現在直接列出主檔（分頁），每列有「登記」按鈕，也能勾選多張一次送出。名稱關鍵字／類型用「藍圖」分頁頂端的共用搜尋卡，
同一組條件同時篩「我的藍圖」跟這裡（倉庫、艦隊分頁也是同樣做法：每個分頁一張共用搜尋卡）。

- 已登記的整列淡化、標示「已登記」且不能再勾。
- 勾選狀態**跨頁保留**：翻頁去看其他類型再回來，勾過的不會消失。
- 「取得方式」會套用到這批全部（可留空）。
- 送出後誠實回報「新增 N 張、跳過 M 張（已登記）、K 張主檔查不到」，
  不會把跳過的講成成功。

後端 `POST /player/blueprints/bulk`（`app/player/view.py`）：

- 單次上限 200 張（`MAX_BULK_BLUEPRINTS`），限速 20 次/分鐘。
- 名稱一律取自主檔、`unlock_status` 一律寫死，跟單筆登記同一套規則。
- **已登記的一律跳過而不是新增第二筆**：`blueprints` 沒有
  (player_id, blueprint_uuid) 唯一索引，單筆登記本來就能重複建立，
  批量登記會把這件事一次放大 —— 手滑按兩下就多一整批重複資料，
  而「誰有這張圖」的統計會跟著失真。同一次請求裡的重複 uuid 也會去重。

測試在 `tests/test_blueprint_bulk.py`（19 項，含雙擊送出、跨玩家隔離、
軟刪後可重新登記、名稱篩選的 regex escape）。

---

## 藍圖材料試算

玩家頁的「試算」分頁（`frontend/src/components/BlueprintCalculator.vue`，身分是
`playerFetch`，「帶入」按鈕的來源是自己的個人庫）。後台原本也有一個入口
（`/admin/blueprint-calc`，帶公會共享庫），已移除——後台的藍圖／礦物頁只用來看
資料庫內容，不重複玩家頁的功能。

用法：搜尋並選一張藍圖 → 畫面列出它需要的每種材料 → 在「我現有」填數量
→ 即時算出最多可做幾個、哪一種材料是瓶頸、做完各材料剩多少；填了「我想做 N 個」
之後每一列會顯示還缺多少。

### 幾個資料上的細節

- **兩種單位**：`blueprint_master.ingredients` 的每一項可能是 `quantity`（個數，
  對得上 `item_master`）或 `quantity_scu`（體積，礦石之類的原料通常只有
  `resource_type_uuid`）。兩種不能混算，所以每一列自己帶單位；只有前者能從庫存
  自動帶入，後者畫面會標「原料類，庫存無法自動對應」。
- **需求未知不當成 0**：材料明細只在同步時帶 `include` 參數才有內容，個別項目也
  可能兩個數量欄位都空。那種情況會標成「未知」並排除在瓶頸計算外，同時在摘要
  提示「實際可做數量可能更少」—— 當成 0 會算出可以做無限個。

計算邏輯在 `frontend/src/utils/craftCalc.js`（純函式），有 23 項測試：

```bash
cd frontend && npm run test:calc
```

---

## 遊戲資料同步

物品 / 載具 / 商品 / **製造藍圖**主檔由 `tasks/scdata_sync.py` 從社群 API 同步而來。

| 資源 | Collection | 筆數（4.10） | 說明 |
|---|---|---|---|
| `items` | `item_master` | ~4,700 | 物品規格、體積（庫存 SCU 計算用） |
| `vehicles` | `vehicle_master` | ~200 | 載具，含貨艙 SCU |
| `commodities` | `commodity_master` | ~100 | 商品與箱體規格 |
| `blueprints` | `blueprint_master` | ~1,600 | **製造配方**：材料、製作時間、拆解回收 |

### 製造藍圖（blueprint_master）

⚠️ **`blueprint_master` 跟 `blueprints` 是兩個不同的 collection，別搞混：**

| | `blueprint_master` | `blueprints` |
|---|---|---|
| 是什麼 | 遊戲裡存在哪些配方 | 某位玩家擁有哪張藍圖 |
| 來源 | Wiki API 同步 | 人填（玩家自助或後台） |
| 可否寫入 | 唯讀 | CRUD |
| 模型 | `src/models/item.py` 的 `BlueprintMaster` | `src/models/blueprint.py` 的 `Blueprint` |

兩者靠 `blueprints.blueprint_uuid` → `blueprint_master._id` 連起來。
**那個欄位允許為空** —— 玩家仍可自由輸入名稱（主檔還沒同步、或遊戲版本比主檔新時需要）。

抓取上有一個關鍵參數：列表端點預設把 `ingredients` / `dismantle_returns` /
`output` 留空（只給 `ingredient_count` 這種摘要），要加
`?include=ingredients,output,dismantle_returns` 才會帶完整配方。
這個設定在 `src/scdata.py` 的 `WIKI_QUERY_EXTRA`，**別拿掉** ——
沒有它就得逐筆打一千多次明細端點（藍圖數量），同步請求數會多出一千多個。

`output_item_uuid` 直接對得上 `item_master._id`，所以「這張藍圖產出哪個物品」
「這個物品要什麼材料」都能 join 現有物品主檔。查詢端點：

| 端點 | 說明 |
|---|---|
| `GET /blueprint/master` | 配方列表，可依 `output_type` 過濾、`available=1` 只看預設可用 |
| `GET /blueprint/master/search?q=` | 名稱搜尋（中英文與 `key` 都比對），給 autocomplete |
| `GET /blueprint/master/types` | 所有產出物類型 |
| `GET /blueprint/master/<uuid>` | 單一配方完整內容（材料、拆解回收） |
| `GET /blueprint/master/for-item/<item_uuid>` | 做出這個物品的所有配方 |

這些是公開遊戲資料，唯讀，只要求登入（比照 `/item/*`），不限後台角色 ——
玩家端 `/player/me` 的藍圖 autocomplete 需要打這裡。

**排程存在 DB 裡，每個資料庫各自一筆（`sync_jobs` collection，`src/models/sync_schedule.py`
的 `SyncJobs`）**：翻譯、物品、載具、商品、藍圖、勢力、任務、礦物、地點、貨物網格、配裝、CCU、Open Hangar 歷史、借用船、維克洛、AI 模型清單、艦船圖片、UEX 價格、UEX 精煉十九個同步項目，
各自有 cron、啟用狀態與上次執行結果。後台「資料同步排程」頁（`/admin/sync-schedule`）
可以個別改時間、個別「立即同步」，也可以「全部立即同步」。不用改 `tasks/celeryconfig.py`、
也不用重啟 worker/beat。

`tasks/celeryconfig.py` 只保留一個固定的 5 分鐘心跳任務
（`check-sync-schedule` → `tasks.scdata_sync.check_and_run_scheduled_sync`），
每次心跳挑出到期的項目，**各自派成一個 Celery 任務，不同項目可以同時跑**（每個項目
一把鎖，同一項不會並行）。同時跑幾個看 worker 的 concurrency（預設 4，`.env` 的
`CELERY_WORKER_CONCURRENCY` 可調，記憶體上限 `WORKER_MEMORY_LIMIT` 預設 768m），
超過的會排隊。失敗的項目 30 分鐘後重試，連續失敗 5 次回到 cron 節奏。

排程頁上方的「進行中」區塊每 3 秒更新：正在跑的項目、目前階段（例如「讀取 Star
Citizen Wiki API」）、已處理筆數／預估總數、已執行多久，以及排隊中的項目。

| 排程（celeryconfig.py，固定） | 時間 | 內容 |
|---|---|---|
| `check-sync-schedule` | 每 5 分鐘 | 檢查各同步項目是否到期，到期的一起跑 |

預設值：翻譯 `0 4 * * 1`，其他 `30 4 * * 1`（每週一，Asia/Taipei），全部啟用。
從舊版單一排程（`sync_schedule` collection）升級時，第一次讀取會沿用它的 cron／啟用狀態。

API：`GET /item/sync-jobs`（後台角色可查看）、`PUT /item/sync-jobs/<key>`（admin/operator，
`{"cron": "...", "enabled": true}`，cron 無效回 400）、`POST /item/sync`
（`{"jobs": ["missions"]}` 只同步指定項目，省略 = 全部；每項各自派送，
正在跑或排隊中的會略過）。

worker / beat 預設不啟動（`profiles: ["background"]`），排程要生效得先：

```bash
docker compose --profile background up -d worker beat
```

**遊戲改版後手動觸發**比等排程實在，有兩種方式：

**方式一：直接在 worker 容器內跑（同步執行，跑完才會有輸出）**

```bash
docker compose exec worker python -c \
  "from tasks.scdata_sync import sync_scdata; print(sync_scdata())"

# 只同步物品與任務
docker compose exec worker python -c \
  "from tasks.scdata_sync import sync_scdata; print(sync_scdata(jobs=['items', 'missions']))"
```

**方式二：後台 API 觸發（`POST /item/sync`，admin/operator 權限，需先登入拿 token）**

丟給 Celery worker 背景執行，立刻回應不用等：

```bash
TOKEN=$(curl -s -X POST http://localhost:8090/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"你的密碼"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")

curl -s -X POST http://localhost:8090/item/sync \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{}'
```

同步狀態：`GET /item/sync-status`，或直接查 `sync_runs` collection。

### 排程打的上游 API

全部只有 GET。base URL 都能在 `conf/config.ini` 的 `[SCDATA]` 覆寫（`WIKI_API_BASE`、`UEX_API_BASE`、
`SCUNPACKED_BASE`、`TRANSLATION_INI_URL`）。後台「資料同步排程」頁的「上游 API」區塊會列出同一份清單
（`src/scdata.py` 的 `UPSTREAM_PROVIDERS`／`job_upstreams()`，經 `GET /item/sync-jobs` 的
`providers`、`jobs[].upstreams` 回傳），並顯示上次同步實際打了幾次。

**次數限制**（2026-10 查證）：

| 上游 | 驗證 | 次數限制 | 本站的節流 |
|---|---|---|---|
| Star Citizen Wiki API `https://api.star-citizen.wiki/api` | 不需要 | **無公開配額**。依 [原始碼](https://github.com/StarCitizenWiki/API)（develop 分支），列表／明細 GET 沒掛 throttle，只有 search 類端點 60 次/分/IP（本站不用）。社群自費維運，請自律 | 每次請求隔 `REQUEST_DELAY`（0.25 秒） |
| UEX Corp API 2.0 `https://api.uexcorp.uk/2.0` | token | **有配額**：120 次/分、172,800 次/日，超過回 `requests_limit_reached` | `/items` 逐分類抓時每次至少隔 0.5 秒 |
| GitHub raw `https://raw.githubusercontent.com` | 不需要 | **會限流但沒公開數字**，流量過大回 429；檔案有 5 分鐘 CDN 快取（`cache-control: max-age=300`） | 全部項目共 6 個檔案 |

三個上游的 429 都會依 `Retry-After` 等待後重試（最多 `MAX_RETRIES` 次，其他錯誤指數退避）。

**各同步項目打的端點**：

| 項目 | 上游 | 端點 | 備註 |
|---|---|---|---|
| 翻譯 | GitHub raw | `StarCitizenWiki/scunpacked-data/master/labels.json` | 英文原文 |
| | GitHub raw | `cosmo-chang-1701/sc-translation-pack/main/chinese_(traditional)/global.ini` | 繁中翻譯（約 10MB）；之後重新比對任務、勢力、地點中文 |
| 物品 | Wiki | `/items?page[size]=100&page[number]=N` | 分頁 |
| 載具 | Wiki | `/vehicles?page[size]=5&page[number]=N` | 單筆約 40KB，頁要開小；之後套用星系備註 |
| 商品 | Wiki | `/commodities?page[size]=100&page[number]=N` | |
| 藍圖 | Wiki | `/blueprints?page[size]=50&page[number]=N&include=ingredients,output,dismantle_returns` | 帶 include 免逐筆打明細；之後重連任務獎勵 |
| | GitHub raw | `scunpacked-data/master/blueprints.json` | 品質試算資料 |
| 勢力 | Wiki | `/factions?page[size]=100&page[number]=N` | |
| | Wiki | `/factions/<uuid>` | 每筆明細一次（約 64 次） |
| 任務 | Wiki | `/missions?page[size]=100&page[number]=N&include=blueprints` | |
| | Wiki | `/missions/<uuid>` | 有前置條件的任務各抓一次明細（前置任務，數百筆；列表那筆含遊戲版本沒變、明細不到 14 天就沿用上次的，不重抓）；維克洛的任務在「維克洛」同步項目另外抓明細 |
| 礦物 | GitHub raw | `scunpacked-data/master/resources/resources.json`、`resources/locations.json` | |
| 地點 | GitHub raw | `scunpacked-data/master/starmap.json` | 之後重建階層、套用設施／倉儲／居住地 |
| 貨物網格 | GitHub API | `repos/sccargospace/sc-cargo.space/contents/src/grids?ref=main` | 檔案清單 |
| CCU | RSI 官方商店 | `api/account/v2/setAuthToken`、`api/ship-upgrades/setContextToken`、`pledge-store/api/upgrade/graphql`（`initShipUpgrade`：全部船的標準價與單買 SKU；`filterShips(fromId=最便宜的船)`：各船目前能買的升級 SKU） | 只看得到現在有賣的；上下架時間靠每次快照累積（`src/rsi_store.py`、`src/models/ccu.py`）。抓到的船少於原有 80%、或原本有升級 SKU 這次卻沒有，整輪失敗不下架 |
| Open Hangar 歷史 | Open Hangar | `https://openhangar.space/api/store/catalog`（`history`：每艘船 2021-11 起的每段上架 `[開始, 結束, 價格, 種類 S/W/U, 當時標準價]`；`avail`、`makers`；升級品項的 `toShipId` 用來對到 RSI 船 id） | 每次都是整份歷史、直接覆寫（`src/openhangar.py`）。抓到的船少於原有 80% 整輪失敗不寫入。跟 RSI 商店重疊的期間以 RSI 為準 |
| | GitHub raw | `sccargospace/sc-cargo.space/main/src/grids/<船>.json` | 每艘船一個檔案 → `cargo_grid_master`；之後對應艦船主檔（`src/models/cargo_grid.py` 的 `link_vehicles`：名稱、廠商＋名稱、別名完全一樣優先，對不到再用「載具名稱以船名開頭」、去掉 [Concept]、型號位置、廠商縮寫補對） |
| 配裝 | GitHub raw | `scunpacked-data/master/ship-items.json`、`ships.json` | 艦船配件數值 → `ship_item_master`、每艘船的掛點樹 → `ship_loadout_master`（不存 raw） |
| 維克洛 | Star Citizen Wiki API | `missions?filter[mission_giver]=Wikelo`（清單）、`missions/<uuid>`（每筆明細） | 維克洛的交易 → `wikelo_trades`（`src/models/wikelo.py`）：需求 `hauling_orders`、獎勵 `reward_items`、前置任務。某筆明細抓不到、或筆數少於原有 80%，整輪失敗不下架；API `GET /mission/wikelo`、`/mission/wikelo/<uuid>`（公開） |
| AI 模型清單 | Gemini／Groq／OpenAI／Cerebras／OpenRouter／NVIDIA NIM／Mistral／Cloudflare／Cohere | 各家 OpenAI 相容 API 的 `/models` | 只抓後台「AI 問答」有設 API key 的那家 → `ai_models`（`src/ai/models.py`）：第一次看到記新增日期、清單裡不見了記停用日期（又出現會清掉）、有變動更新最後編輯日期；抓失敗的那家不動。後台 AI 問答的模型下拉選單用這份清單，設定的模型被停用時改用該家預設模型 |
| 艦船圖片 | RSI | Ship Matrix `https://robertsspaceindustries.com/ship-matrix/index`＋`media.robertsspaceindustries.com` 的商店圖 | 每週三一次。每筆載具找一張圖（`src/ship_images.py` 的 `match_rows`：名稱相同 → 去掉雜字後的字子集 → 遊戲內變體沿用原型船，同名重複的載具每筆都有圖）→ `ship_image_files`（每張圖一筆）＋`ship_images`（每筆載具對到哪張）；圖檔存 `data/ship_images/rsi/<Ship Matrix id>/{thumb,medium}.jpg`（變體共用同一份）；玩家站的 `/item/ship-images/<id>/<size>` 由 web 容器的 nginx 直接從唯讀掛載的 `/srv/ship_images` 送（`conf/nginx-web/default.conf`，不經過 api；`docker-compose.web.yml` 要掛 `./data/ship_images`）（docker compose 掛 `./data/ship_images`，不進版控、可重新產生）。只有新船、官方網址變了、檔案不見／大小 0／checksum 不符才下載，下載失敗不刪舊圖；對不到的船名記在同步紀錄。圖由 `GET /item/ship-images/<Ship Matrix id>/<thumb|medium>` 提供（網址帶 `?v=` 時快取一年） |
| 雲端備份 | Google | `oauth2.googleapis.com/token`（refresh token 換存取權杖）、`upload/drive/v3/files?uploadType=resumable`（上傳）、`drive/v3/files`（列出舊備份、丟垃圾桶） | 唯一會寫入的上游；沒連結 Google 帳號就略過 |
| UEX 價格 | UEX | `/categories/` → `/items/?id_category=<id>` | 每個物品分類一次 |
| | UEX | `/terminals/`、`/items_prices_all/`、`/commodities/`、`/commodities_prices_all/`、`/commodities_raw_prices_all/`、`/vehicles/`、`/vehicles_purchases_prices_all/`、`/vehicles_rentals_prices_all/` | 價格表會刪掉這次沒出現的舊列（新筆數 ≥ 舊的 50% 才刪）；商品賣價也給玩家頁礦物卡片的「售價」（原礦／精煉品各自能賣的終端，`/mining/sell-prices`） |
| UEX 精煉 | UEX | `/refineries_yields/`、`/refineries_methods/`、`/refineries_audits/`、`/refineries_capacities/` | 紀錄（audits）以外會刪掉這次沒出現的舊列（同上規則）；精煉產量加成（含近 7／30 天）、方式等級與紀錄彙整、精煉站估算容量 % 給礦物頁用（`/mining/refinery-yields`、`/mining/refinery-methods`、`/mining/refinery-capacities`） |

沒設定 UEX token 時 UEX 價格、UEX 精煉兩個項目直接略過（共用同一個 token）。聊天用的代碼字典（chsc-tw）是用到才抓，不在排程裡。

**請求數紀錄**：`build_client()` 會計算每個 client 實際送出的請求（含重試、轉址）與收到的 429，
每一項同步完寫進 `sync_jobs.last_requests`（例如 `{"wiki": {"requests": 48, "rate_limited": 0}}`），
整輪的加總寫進 `sync_runs.requests`。

### 玩家頁面顯示（自動隱藏）

遊戲主檔（藍圖、任務、礦床、艦船、地點、物品…）每筆有 `player_visible`，玩家頁一律只列 `player_visible != False` 的
（`src/models/visibility.py`）。同步完會自動判斷：名稱像佔位、開發中、測試用、內部代碼的不顯示；**物品另外依類型判斷
「船體內建零件」**（`BUILTIN_ITEM_TYPES`：Turret、FlightController、FuelTank、QuantumFuelTank、Armor、SelfDestruct、
MainThruster、ManneuverThruster、FuelIntake、WeaponDefensive），這些綁在特定船上、不在商店賣、不能放倉庫。
另外 class_name 含 `_LowPoly` 的（主力艦遠景低模）、尺寸 S7 以上的 WeaponGun（主力艦武器，例如一整批同名的 M9A 加農砲）也不顯示。
同名重複的另外三條（`auto_reason`）：class_name 含 `_PDC_` 的「點防禦砲塔」版（例如 CF-227 的 `KLWE_LaserRepeater_PDC_S2`）；
「某船專用」版（tags 全部是艦船標籤，例如 `AEGS_Idris_M_PU`，或 class_name 結尾是艦船代碼去掉廠商，例如 `_Idris_M`），
**只有同名物品裡還有一般版時才藏**（`items_context`）；「船上內裝」（`SHIP_INTERIOR_TYPES`：Seat、SeatAccess、SeatDashboard、
Bed、Display、Door、Button、DockingCollar、LifeSupportVent、WheeledController、StatusScreen，以及 Misc／Container／Cargo／Usable
類型裡名稱是 Personal Storage、Access、Seat、Bed、Bunk 開頭的）。配裝模擬用的是另一份資料（`ship_item_master`），不受影響。
物品列表每列帶 `same_name`（同名現行物品幾筆，照同一個顯示篩選），玩家頁同名時名稱下面多一行尺寸、等級、class_name，後台標「同名 N 筆」。
重新統計：`docker compose exec api python -m src.item_same_name_report CF-227 CF-557`（先重跑物品整理，再列同名組數、類型、不顯示原因與指定名稱的每一筆）。
後台各資料庫頁可以逐筆手動改回顯示（存在 `player_visibility`，同步不會蓋掉）。
勢力（`faction_master`）與商品（後台「商品資料庫」的 UEX 商品 `uex_commodities`）也有這個欄位：後台勢力、商品資料庫頁多「玩家頁面」欄與篩選；
不顯示的勢力玩家頁的勢力列表、明細、勢力聲望都看不到（它的任務照任務自己的設定），不顯示的商品不出現在合約分配／航線的貨物選單與
「商品購買地點」。第一次部署時啟動會自動整批算一次（`visibility.ensure_applied`），之後由勢力、UEX 同步維護。

玩家端的物品類型選單（`/item/types`、`/item/facets`）也只算玩家看得到的物品，選了不會是空的；後台照常看得到全部。

改了自動判斷規則之後，要等該資料庫下次同步才會重新判斷；想馬上生效（例如部署後）：

```bash
docker compose exec api python -c "from src.models import visibility; print(visibility.apply('items'))"
```

### Collections

| Collection | `_id` | 筆數（4.9） | 說明 |
|---|---|---|---|
| `item_master` | 遊戲 uuid | ~12,300 | 物品主檔（武器、裝備、船零件、塗裝）；不含 `raw` |
| `item_master_raw` | 遊戲 uuid | ~12,300 | 物品的上游原始資料（Wiki API 整筆 `raw`，`src/models/item_raw.py`） |
| `mission_master_raw` | 遊戲 uuid | 同任務數 | 任務的上游原始資料（`src/models/master_raw.py`，任務主檔不含 `raw`） |
| `item_master_versions` | `uuid@version` | 最近 5 個版本 | 每個 patch 的唯讀快照 |
| `vehicle_master` | 遊戲 uuid | ~290 | 載具，含 SCU 容量與置物容器 |
| `commodity_master` | 遊戲 uuid | ~205 | 貨物，含可用箱體規格 |
| `uex_items` / `uex_items_prices` / `uex_terminals` | UEX id | — | 價格與終端（需 token） |
| `uex_vehicles` / `uex_vehicles_purchases` / `uex_vehicles_rentals` | UEX id／`id_vehicle:id_terminal` | — | UEX 載具與遊戲內購買價（`price_buy`）／租船價（`price_rent`），需 token；UEX 載具用 uuid（對不到再用名稱）對應 `vehicle_master`（`src/models/uex_vehicle_price.py`）。兩張價格表同步完會刪掉這次沒出現的舊列 |
| `uex_commodities_prices` | `id_commodity:id_terminal` | — | 商品（貨物）在每個交易終端的買賣價、庫存（UEX `/commodities_prices_all`，需 token）；price_buy > 0 才算買得到。同步完會刪掉這次沒出現的舊列（筆數少於上次一半時不刪） |
| `uex_commodities_raw_prices` | `id_commodity:id_terminal` | — | 原礦在各終端的賣價（UEX `/commodities_raw_prices_all`，需 token）；礦物卡片「售價 · 原礦」跟上一張表一起查。刪舊列規則同上 |
| `uex_commodities` | UEX id | — | UEX 商品與縮寫代碼 `code`（例如 AGRI、QUAN）；礦物資料庫依英文名稱自動關聯，後台礦物頁可手動指定（`mineral_uex_links`）（需 token） |
| `sync_runs` | run uuid | — | 每輪同步的統計與錯誤 |
| `scdata_json_files` | 網址 | ~110 | 靜態 JSON 檔快取（scunpacked-data、sc-cargo.space、GitHub API 清單；`src/scdata_cache.py`）：ETag、目前版本、筆數、大小、抓取／確認時間。下次同步帶 If-None-Match，上游回 304 就直接讀資料庫不下載（「地點」與「配裝」都要的 `ships.json` 同一版只下載一次；GitHub API 的 304 不算額度） |
| `scdata_json_rows` | ObjectId | — | 上表各檔案的內容，依序切段（每段最多 2000 筆或約 1 MB 的 JSON 陣列字串），保留最近兩版。下載串流寫到暫存檔、用 ijson 一筆一筆解析寫入，讀取也是游標逐段讀，大檔案不會整份放進記憶體 |
| `sync_jobs` | 同步項目 key（`items`、`missions`…） | 13 | 各資料庫的同步排程與上次結果（cron / enabled / last_*） |
| `ship_item_master` | 遊戲 uuid | ~1300 | 配裝模擬用的艦船配件（武器、飛彈、護盾、電源、冷卻、量子、雷達、砲塔、飛彈架…）：精簡數值 `stats`（DPS、穿透距離、護盾 HP…）、子槽 `ports`（含預設配件）、`tags`／`required_tags` |
| `ship_loadout_master` | 遊戲 uuid | ~320 | 配裝模擬用的每艘船：掛點樹 `slots`（只留配裝相關的槽）、船體／裝甲（減傷、偏轉、穿透抗性）、穿透倍率、飛行、油箱、同時運作護盾數 `shield_slots`、船本身提供的標籤 `tags`、電源 `power`（發電格數、武器電源池、各類耗電者預設的耗電／EM／冷卻、裝甲訊號倍率、資料集算好的預設訊號）。資料庫 › 艦船與艦長室 › 我的艦隊的「詳細」也用它顯示船體數值（`GET /item/vehicles/<uuid>/stats`，`loadout.ship_stats`：先用 uuid、對不到用 class_name；`components/VehicleStatsPanel.vue`） |
| `wikelo_trades` | 任務 uuid | ~90 | 維克洛的交易（同步項目「維克洛」）：`requirements: [{item_uuid, name, amount, max_amount, min_scu, max_scu, kind}]`（要交的物品與數量）、`rewards: [{item_uuid, name, amount}]`、維克洛聲望 `reputation_amount`、前置任務 `prerequisite_groups`；物品中文名稱讀取時對主檔 |
| `ai_models` | `<供應商>:<模型 id>` | ~150 | AI 供應商的模型清單（同步項目「AI 模型清單」）：`provider`、`model`、`chat`（是不是對話模型）、`owned_by`、`context_window`、`released_at`、新增日期 `created_at`、停用日期 `disabled_at`、最後編輯日期 `updated_at`、`last_seen_at` |
| `ship_images` | 載具 uuid | ~300 | 艦船圖片（同步項目「艦船圖片」）：對到的 `rsi_id`、`rsi_name`、`matched_by`（name／similar／variant）、`inherited`（變體沿用原型船的圖）、`urls`（RSI 官方圖片網址）、`source_url`（官方頁面）、`credit`、`sizes`（本機有的尺寸）、`checksum`、`last_error`、`is_current` |
| `ship_image_files` | RSI Ship Matrix id | ~250 | 艦船圖檔（每張圖一筆，好幾艘變體共用）：`urls`、`checksum`、`sizes`、`source_url`、`last_error`、`updated_at` |
| `cargo_grid_master` | sc-cargo.space 檔名（例如 `c2_herc`） | ~106 | 飛船貨物網格（每格位置、長寬高、貨櫃大小限制）、對到的載具 `vehicle_uuids` |
| `rsi_ships` | RSI 商店的船 id | ~250 | RSI 商店的船：標準價 `msrp`（美金未稅）、廠商、類型、可飛狀態、對到的載具 `vehicle_uuid`、標準價變動紀錄 `msrp_history`（同步項目「CCU」） |
| `ccu_offers` | `種類:SKU id:船 id` | — | 商店有賣過的單買 SKU（`ship`）與升級 SKU（`ccu`）：價格、比標準價省多少 `savings`、`is_warbond`／`is_discount`、保險、限量庫存，上架期間 `periods: [{start, end}]` 與價格變動 `price_history`。歷史抓不回來，備份在「CCU 價格紀錄」 |
| `ship_sale_history` | Open Hangar 的船名 | ~250 | 船的商店上架歷史（同步項目「Open Hangar 歷史」）：`periods: [{start, end, price, msrp, sale_type, code}]`（`standard` 單買、`warbond`、`code_u` 為 Open Hangar 的 U 代碼，意義未確認）、出現頻率 `avail`、對到的 `rsi_id`／`vehicle_uuid`，`source='openhangar'`、`credibility='歷史紀錄'`（RSI 抓到的 `ccu_offers` 是 `官方確認`） |
| `app_settings` | 設定名稱 | 少量 | 後台可改的系統設定：`uex_api_token`、`player_tab_order`（玩家頁分頁順序）、`player_tab_access`（分頁開放狀態）、`item_type_groups`（物品類型分組） |
| `player_visibility` | `<資料庫>:<id>` | 少量 | 後台手動設定的「玩家頁面顯示」（蓋過自動判斷，同步不會清掉） |
| `inventory` | ObjectId | — | 庫存 |
| `squad_boards` | ObjectId | — | 戰術小隊分配表：小隊、艦船、人員整張嵌在一筆裡，`share_token`（分享碼，partial unique）、`rev`（擋同時編輯）；備份在「會員資料」 |
| `inventory_log` | ObjectId | — | 異動稽核日誌 |
| `discord_bindings` | ObjectId | — | Discord ID ↔ RSI handle |

### 三個關鍵設計

**永不刪除。** 舊 patch 移除的物品不會從 DB 消失，只標成 `is_current: false` 並記錄
`retired_at`。庫存紀錄的 `item_id` 外鍵因此不會斷。**查主檔時記得加 `is_current: true`。**

**版本快照。** 每個 patch 各留一份 `*_versions`（`_id` 是 `uuid@version`，只在首次見到時
寫入）。要比對 4.8 → 4.9 之間某個零件的數值變動時查這裡。只留最近 5 個遊戲版本（依第一次出現的時間，
`tasks/scdata_sync.py` 的 `VERSION_KEEP`），更舊的在同步時刪掉。

**單位陷阱。** `volume_uscu` 是 **µSCU**（1 SCU = 1,000,000 µSCU），載具的
`cargo_capacity_scu` 已經是 SCU，`vehicle_inventory_uscu` 又是 µSCU。程式裡一律用
`uscu_to_scu()` 換算，不要自己除。

### 主檔文件長相

常查欄位拉平到頂層方便建索引，原始 API 回應整包留在 `raw`。物品、任務例外：`raw` 佔每筆大半，
另外存在 `item_master_raw`／`mission_master_raw`（同一個 `_id`），主檔的列表、篩選、彙整不用讀它；要讀一律走
`src/models/master_raw.py` 的 `RawStore`（`get`／`many`／`iter_docs`，舊資料 raw 還在主檔時會退回去讀）。
舊資料的搬移在物品、任務同步時自動做，也可以手動跑 `docker compose exec api python -m src.models.master_raw`。

```javascript
{
  _id: "7b21462f-b0ad-433e-9809-d1a97f9e511e",   // 遊戲 uuid，外鍵用這個
  class_name: "Paint_100i_LunarNewYears2954_Red_Gold_Dog",
  name: "100i 2954 Auspicious Red Dog Livery",
  name_lower: "100i 2954 auspicious red dog livery",  // 前綴查詢走索引用
  type: "Paints",
  size: 1,
  volume_uscu: 24000,                            // µSCU
  manufacturer_code: "ORIG",
  game_version: "4.9.0-LIVE.12232306",
  is_current: true,
  raw: { /* 完整 API 回應 */ }
}
```

### Inventory schema

```javascript
{
  scope_id: "default",        // = WMS_SCOPE_ID，Web 與 bot 要一致
  owner_type: "guild",        // "guild" = 公會共享庫，"player" = 個人庫
  player: null,               // owner_type="player" 時是 RSI handle
  location: "Area18",
  container: "Box A",         // 可為 null
  item_id: "7b21462f-...",    // → item_master._id
  quantity: 42,
  updated_by: "TomLi",
  updated_at: ISODate("...")
}
```

`(scope_id, owner_type, player, location, container, item_id)` 是 unique index ——
同一儲位的同物品只會有一筆，入庫是 `$inc` 累加而不是新增。

### 併發與一致性

出庫用 `{quantity: {$gte: n}}` 當 filter 配 `$inc`，是單一原子操作 ——
兩個人同時出庫不會扣成負數，後到的會收到「庫存不足」。

移庫要動兩份文件，但**本專案的 mongo 是獨立節點，不支援多文件交易**。做法是補償式的：
先扣來源（原子且有數量保護），再加目的地，加失敗就把來源補回去。補償也失敗會留一筆
`action: "move_rollback_failed"` 的日誌供人工對帳。

要嚴格交易保證的話，把 mongo 改成單節點 replica set（`--replSet rs0` +
`rs.initiate()`，連線字串加 `?replicaSet=rs0&directConnection=true`），
再把 `Inventory.move()` 包進 session。

---

## Discord bot

### 指令

| 指令 | 說明 |
|---|---|
| `/bind <handle> <code>` | 綁定 RSI handle，操作個人庫前必做。`code` 要先在玩家網頁「我的資料 → 產生 Discord 綁定碼」取得（8 碼，10 分鐘有效）|
| `/unbind` · `/whoami` | 解除綁定 / 看綁定狀態與資料同步時間 |
| `/stock [scope] [location] [item]` | 查庫存，有上下頁按鈕 |
| `/find <query>` | 搜物品主檔（遊戲裡有哪些物品，不是庫存） |
| `/where <item>` | 這個物品都放在哪 |
| `/capacity [location] [scope] [ship]` | 算佔用 SCU，帶 `ship` 會比對船艙裝不裝得下 |
| `/price <item>` | 查在哪買賣、多少 aUEC |
| `/add` · `/remove` · `/move` | 入庫 / 出庫 / 移庫 |
| `/history [limit]` | 最近異動紀錄 |

物品與位置都有 autocomplete，選項的 value 是遊戲 uuid，所以指令收到的一定是明確主鍵。

### 建立 bot

1. [Developer Portal](https://discord.com/developers/applications) → New Application
2. **Bot** → Reset Token → 填到後台「系統設定 › Discord」（或 `.env` 的 `DISCORD_TOKEN`）
3. **Installation** → Guild Install，Scopes 勾 `applications.commands` 與 `bot`，
   Permissions 勾 `Send Messages`、`Embed Links`、`Read Message History`（AI 問答直接打字追問時回覆用）
4. 用產生的連結邀請 bot 進伺服器
5. 開發者模式下右鍵伺服器 → 複製伺服器 ID → 填到同一個後台分頁（或 `.env` 的 `DISCORD_GUILD_ID`）

後台填的 token／伺服器 ID 存在 `app_settings` 的 `discord_bot`（`src/models/app_setting.py` 的 `DiscordBotSetting`，API `GET／PUT /data/discord/config`，只有 admin）。
機器人每 30 秒讀一次設定，改了就自己用新設定重新連線，不用重啟容器；連線狀態（已連線／等待 token／token 無效／連線失敗）
寫在 `bot_status` collection，後台同一頁看得到，3 分鐘沒回報顯示離線（容器沒開）。

### 新聞發到 Discord（Webhook）

後台「系統設定 › Discord › 新聞通知」：新增新聞（後台新增或 `/news/ingest` 匯入的 created）時，用 Discord Webhook 發到頻道，
每則新聞一張卡片（標題連到網站上的那則新聞、摘要、封面圖、標籤、原文連結），一則訊息最多 10 張。更新、內容沒變的不發；
排程發布（發布時間在未來）的不發。可以只發某些標籤的新聞、按「發送測試訊息」確認。設定存在 `app_settings` 的
`discord_news_webhook`（`src/models/discord_news.py`，API `GET／PUT /data/discord/news-webhook`、`POST /data/discord/news-webhook/test`，只有 admin）。
Webhook 網址在 Discord「伺服器設定 › 整合 › Webhooks › 新增 Webhook」選頻道後複製；網址等於發文權限，外流就刪掉重建。

不需要 Message Content Intent —— 全部走斜線指令；只有後台打開「AI 問答直接打字追問」才要在 Bot 頁打開它（沒開的話機器人連線失敗，後台狀態會顯示原因）。

### 權限與可見性

| | 誰能寫 | 回覆可見性 |
|---|---|---|
| 公會共享庫 | `WMS_OPERATOR_ROLE` 角色，或有 Manage Server 權限的人 | 公開 |
| 個人庫 | 只有本人 | ephemeral（只有自己看得到） |

`WMS_OPERATOR_ROLE` 留空時退回要求 Manage Server 權限。所有異動都寫進 `inventory_log`，
記錄操作者的 Discord ID 與 RSI handle。

### Web 與 bot 的分工

- **Web** = 管理主控台。可操作任何歸屬，但寫入需 `admin` / `operator` 角色。
- **Discord** = 玩家自助介面。玩家動自己的個人庫，公會庫需要 operator 角色。

兩邊共用 `src/models/inventory.py`，`WMS_SCOPE_ID` 相同就是同一份庫存。

---

## API 說明

### 公開端點

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/` | 健康檢查 |
| POST | `/auth/login` | 登入，回傳 JWT token |
| GET | `/admin/` | 後台管理 UI |
| GET | `/apidocs/` | Swagger UI（只接受 admin token；少斜線會 308 轉址）。後台看文件請用「API 文件」頁 |

### 使用者管理（需 `Authorization: Bearer <token>`）

| 方法 | 路徑 | 所需角色 | 說明 |
|---|---|---|---|
| GET / POST | `/user/` | admin | 列出 / 新增使用者 |
| PUT / DELETE | `/user/<id>` | admin | 更新 / 刪除 |
| GET | `/log/` | 已登入 | 操作紀錄 |

### 遊戲主檔（唯讀，需登入）

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/item/` | 物品列表（`?type=` 過濾） |
| GET | `/item/search?q=` | 名稱搜尋（前端 autocomplete 用） |
| GET | `/item/types` | 所有物品類型 |
| GET | `/item/<uuid>` | 單一物品（`?with_raw=1` 附原始回應） |
| GET | `/item/<uuid>/prices` | 在哪買賣、多少錢 |
| GET | `/item/vehicles` | 載具列表（含 SCU 貨艙容量） |
| GET | `/item/commodities` | 商品列表（含箱體規格） |
| GET | `/item/sync-status` | 資料同步狀態與遊戲版本 |

### 庫存

| 方法 | 路徑 | 所需角色 | 說明 |
|---|---|---|---|
| GET | `/inventory/` | 已登入 | 查庫存（`?owner_type=&player=&location=&item_id=`） |
| GET | `/inventory/locations` | 已登入 | 已使用過的位置清單 |
| GET | `/inventory/where/<uuid>` | 已登入 | 某物品在所有位置的分布 |
| GET | `/inventory/capacity` | 已登入 | 算佔用 SCU（`?ship=` 比對船艙） |
| GET | `/inventory/history` | 已登入 | 異動紀錄 |
| POST | `/inventory/add` | admin / operator | 入庫 |
| POST | `/inventory/remove` | admin / operator | 出庫 |
| POST | `/inventory/move` | admin / operator | 移庫 |

### 範例

```bash
TOKEN=$(curl -s -X POST http://localhost/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin"}' | jq -r .token)

# 搜尋物品
curl -s "http://localhost/item/search?q=agricium" -H "Authorization: Bearer $TOKEN"

# 入庫
curl -s -X POST http://localhost/inventory/add \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"item":"Agricium","quantity":50,"location":"Area18"}'

# 算 Freelancer MAX 裝不裝得下
curl -s "http://localhost/inventory/capacity?location=Area18&ship=Freelancer%20MAX" \
  -H "Authorization: Bearer $TOKEN"
```

`item` 欄位可以給遊戲 uuid 或完整名稱。名稱對到多筆時會回 400 要求改用 uuid。

**回應格式**：一律 `{"success": bool, "message"?: str, "data"?: any}`。
庫存不足、找不到物品這類預期錯誤回 400 並在 `message` 給可直接顯示的中文說明。

---

## 備份與還原

### 雲端備份（Google 雲端硬碟）

會員資料可以每天自動上傳到自己的 Google 雲端硬碟（後台「系統設定 › 備份 › 雲端備份」）。第一次設定：

1. [Google Cloud Console](https://console.cloud.google.com/) 建一個專案 →「API 和服務 › 程式庫」啟用 **Google Drive API**。
2. 「OAuth 同意畫面」：使用者類型選「外部」，填應用程式名稱與聯絡信箱，範圍加 `.../auth/drive.file`；
   **發布狀態改成「正式版」**（停在「測試」的話，授權 7 天就過期，排程會開始失敗；只用 `drive.file` 不需要送審）。
3. 「憑證 › 建立憑證 › OAuth 用戶端 ID」：類型選「網頁應用程式」，「已授權的重新導向 URI」貼上後台卡片上顯示的網址
   （`https://<網站>/data/cloud-backup/google/callback`，要跟瀏覽器開後台用的網址一致）。
4. 把用戶端 ID、用戶端密鑰填到後台卡片 → 儲存 →「連結 Google 帳號」，用要放備份的 Google 帳號授權。
5. 按「立即備份」確認雲端硬碟出現「星際公民工具備份」資料夾與 `sc-tool-members-*.json.gz`。

之後由「資料同步排程」的「雲端備份」每天跑一次（時間可以改）。要還原：從雲端硬碟下載檔案，在後台「資料備份」匯入。

- **軟體下載的檔案**：排程備份時一起傳到子資料夾「軟體下載檔案」，只傳還沒傳過的（記在版本的 `file.cloud_id`），
  分段上傳；後台「立即備份」不傳（網頁請求有逾時）。worker 要掛 `./data/software`（`docker-compose.worker.yml`，唯讀）。
  雲端上不會自動刪舊檔；要還原時下載回 `data/software`（檔名對照在後台「軟體下載」的版本資料）。
- **加密（可選）**：卡片填「備份加密密碼」（8 字以上）後，上傳的檔案用 AES-256-GCM 加密（`src/backup_crypto.py`，
  檔名 `sc-tool-members-*.json.gz.enc`）；在後台「資料備份」匯入時會要求輸入密碼。密碼存在設定裡（排程要用），
  **密碼遺失＝備份無法還原**，請另外記下來。
- **失敗通知**：卡片填「失敗通知 Discord Webhook」（頻道設定 › 整合 › Webhooks）與天數（預設 3），
  超過天數沒有成功備份（包含一直沒連結 Google）就發一則到那個頻道，一天最多一則；可以先按「發送測試通知」。

### RPO / RTO 目標

| 系統 | 內容 | RPO（最多可丟資料） | RTO（最多可停機） |
|---|---|---|---|
| MongoDB | 使用者、庫存、稽核日誌 | ≤ 24 小時 | ≤ 1 小時 |
| MongoDB（主檔部分） | 遊戲主檔 | 不適用（可重新同步取得） | ≤ 2 小時（重跑同步） |
| MySQL | 選用功能 | ≤ 24 小時 | ≤ 1 小時 |
| Redis | Rate Limit 計數 + Celery queue | 全部可丟，屬預期 | ≤ 15 分鐘 |

主檔可以重新同步，庫存與稽核日誌不行 —— **備份的重點是 `inventory`、`inventory_log`、
`users`、`discord_bindings`**。

### 備份

```bash
mkdir -p backup

# MongoDB 全庫
docker compose exec -T mongo mongodump --archive --db=flask_app --gzip \
  > backup/mongo-$(date +%Y%m%d%H%M).gz

# 只備份不可重建的 collection（快很多，日常用這個）
docker compose exec -T mongo mongodump --archive --gzip --db=flask_app \
  --collection=inventory > backup/inventory-$(date +%Y%m%d%H%M).gz
docker compose exec -T mongo mongodump --archive --gzip --db=flask_app \
  --collection=inventory_log > backup/inventory_log-$(date +%Y%m%d%H%M).gz
docker compose exec -T mongo mongodump --archive --gzip --db=flask_app \
  --collection=users > backup/users-$(date +%Y%m%d%H%M).gz

# MySQL
docker compose exec -T mysql sh -c \
  'mysqldump -u root -p"$MYSQL_ROOT_PASSWORD" --single-transaction flask_app' \
  | gzip > backup/mysql-$(date +%Y%m%d%H%M).sql.gz

# 設定檔（含 SECRET_KEY，請與資料備份同等保護）
tar czf backup/conf-$(date +%Y%m%d%H%M).tar.gz conf/config.ini conf/flask.json .env
```

**備份不等於可還原。** 驗證備份檔可讀：

```bash
docker compose exec -T mongo sh -c 'mongorestore --archive --gzip --dryRun' \
  < backup/mongo-<timestamp>.gz
```

### 還原

```bash
# ⛔ --drop 會先清掉現有 collection，不可逆。確認你要的是還原而不是合併。
docker compose exec -T mongo mongorestore --archive --gzip --drop \
  < backup/mongo-<timestamp>.gz

# 單一 collection
docker compose exec -T mongo mongorestore --archive --gzip --drop \
  --nsInclude='flask_app.inventory' < backup/inventory-<timestamp>.gz

# MySQL
gunzip -c backup/mysql-<timestamp>.sql.gz | docker compose exec -T mysql sh -c \
  'mysql -u root -p"$MYSQL_ROOT_PASSWORD" flask_app'

# 還原後驗證
docker compose restart api worker bot
curl -fs http://localhost/ && echo
docker compose exec -T mongo mongosh flask_app --quiet --eval \
  'print("inventory:", db.inventory.countDocuments({}),
         "logs:", db.inventory_log.countDocuments({}),
         "users:", db.users.countDocuments({}))'
```

主檔壞掉不用還原，重跑同步就好（見[遊戲資料同步](#遊戲資料同步)）。

### 還原演練

**每 90 天至少一次**：取最近的備份，在非正式環境還原並驗證資料可查。

合格標準 = 在 RTO 內完成還原 **且** 資料落差 ≤ RPO。任一超標就要檢討備份頻率或流程。

| 演練日期 | 備份檔時間 | 還原耗時 | 資料落差 | 結果 |
|---|---|---|---|---|
| _(待填)_ | | | | |

---

## 危險操作清單

以下操作不可逆或會造成服務中斷。執行前務必先做[事前快照](#5-回滾)，
正式環境請先取得負責人同意。

| ⛔ 操作 | 後果 | 執行前必做 |
|---|---|---|
| `docker compose down -v` | **刪除所有資料庫 volume，資料全失** | 完整 mongodump + mysqldump 並驗證可讀 |
| `mongorestore --drop` | 覆蓋現有 collection | 先備份現況，確認要還原而非合併 |
| `db.<collection>.drop()` / `deleteMany()` | 資料永久消失 | 先 `mongodump --collection` |
| MySQL DDL（`ALTER` / `DROP TABLE`） | 可能鎖表或遺失欄位 | `mysqldump --single-transaction` |
| 覆寫 `origin.key` / `origin.pem` | nginx 起不來，服務中斷 | `cp -a` 備份整個憑證目錄 |
| `certbot certonly --force-renewal` | 觸及 Let's Encrypt 速率限制（每週 5 次） | 先 `--dry-run` |
| 換掉 `conf/flask.json` 的 `SECRET_KEY` | 所有既有 JWT / session 立即失效 | 確認可接受全員重新登入 |
| 刪除或覆蓋 backup 目錄的檔案 | 失去還原能力 | 只新增與驗證，不刪除 |
| `docker compose up -d` 於正式環境（未快照） | 出事無法回滾 | 先做事前快照 |
| 調高 `REQUEST_DELAY=0` 或加大 page size | 可能被社群 API 封鎖來源 IP | 不要做 |
| `systemctl restart nginx`（正式） | 中斷既有連線 | 優先用 `reload` |

### 變更凍結

以下期間禁止非緊急的正式環境變更：

- 還原演練進行中
- 已知外部服務異常期間（Git 託管、雲供應商、社群 API 事故）

---

## 設定檔說明

### conf/config.ini

| 區塊 | 參數 | 說明 |
|---|---|---|
| `[LOG]` | `LOG_DISABLE` / `LOG_PATH` / `LOG_LEVEL` / `LOG_FILE_DISABLE` | 日誌開關、路徑、等級 |
| `[SETTING]` | `FLASK_JSON_PATH` / `ADMIN_TITLE` | flask.json 路徑、後台頁面名稱 |
| `[GUNICORN]` | `WORKERS` / `BIND` / `TIMEOUT` / `WORKER_CLASS` … | WSGI 參數（見檔內註解） |
| `[MONGO]` | `MONGO_URI` / `MONGO_DB` | MongoDB 連線 |
| `[MYSQL]` | `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_DB` | MySQL 連線 |
| `[REDIS]` | `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` / `REDIS_DB` | Redis 連線 |
| `[SCDATA]` | `WIKI_API_BASE` / `UEX_API_BASE` | 社群 API base URL |
| | `REQUEST_DELAY` | 請求間隔秒數（預設 0.25，**不要調到 0**） |
| | `HTTP_TIMEOUT` / `MAX_RETRIES` / `BULK_SIZE` | 逾時、重試次數、批次大小 |
| | `PAGE_SIZE_ITEMS` / `PAGE_SIZE_VEHICLES` / `PAGE_SIZE_COMMODITIES` | 每頁筆數。載具單筆約 40KB，**不要調大** |
| | `USER_AGENT` | **請改成能聯絡到你的資訊** |

各參數的預設值與說明見 `conf/config.ini.default` 的行內註解。
機密值（`UEX_API_TOKEN`、`DISCORD_TOKEN`）只放 `.env`，不寫進 `config.ini`。

### .env

欄位清單見[環境事實 › `.env` 欄位清單](#env-欄位清單)。

### conf/flask.json

```json
{ "SECRET_KEY": "" }
```

留空時 `run.py` 啟動會自動產生並寫入。此檔不納入版控，但**屬於機密**，
備份時請與資料備份同等保護。

---

## 擴充模組教學

以新增「商品管理」模組為例。

### 步驟一：建立 Blueprint

```
app/product/
├── __init__.py    （空白）
└── view.py
```

```python
# app/product/view.py
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required
from src.permissions import require_role

app_product = Blueprint('app_product', __name__)


@app_product.route('/', methods=['GET'])
@jwt_required()
def list_products():
    return jsonify({'success': True, 'data': []})


@app_product.route('/', methods=['POST'])
@jwt_required()
@require_role('admin', 'operator')
def create_product():
    data = request.get_json() or {}
    return jsonify({'success': True}), 201
```

### 步驟二：建立 Model

商業邏輯放 model，不要寫在 view —— view 只負責解析參數與組回應。
這樣邏輯才能被 Discord bot 或 Celery 任務重用（`src/models/inventory.py` 就是這樣被兩邊共用的）。

```python
# src/models/product.py
from datetime import datetime
from src.mongo import get_db


class Product:
    COLLECTION = 'products'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def find_all(cls) -> list:
        return list(cls._col().find({}, {'_id': 0}))

    @classmethod
    def create(cls, name: str, price: float) -> str:
        result = cls._col().insert_one({
            'name': name, 'price': price, 'created_at': datetime.utcnow()
        })
        return str(result.inserted_id)
```

MySQL 用 `from src.mysql import query, execute`；Redis 快取用 `from src.redis_client import get_redis`。

### 步驟三：註冊藍圖與索引

```python
# app/__init__.py
from app.product.view import app_product

def create_app(config_object=None):
    ...
    app.register_blueprint(blueprint=app_product, url_prefix='/product')
```

```python
# src/mongo.py 的 ensure_indexes()
db['products'].create_index('name', unique=True)
```

### 步驟四：（選用）Swagger 文件

直接寫在 docstring 的 `---` 之後（見 `app/item/view.py`），或用 `@swag_from` 指向 yaml。

### 步驟五：寫測試

`tests/conftest.py` 已備好 mongomock / fakeredis / 停用的 limiter，
以及 `client`、`auth_headers`、`seed_admin` 等 fixture。

```python
def test_create_product(client, auth_headers):
    resp = client.post('/product/', headers=auth_headers, json={'name': 'x', 'price': 1})
    assert resp.status_code == 201
```

### 角色說明

| 角色 | 可存取範圍 |
|---|---|
| `admin` | 完整權限（含使用者管理、庫存異動） |
| `operator` | 一般操作 + 庫存異動（不可管理使用者） |
| `viewer` | 唯讀 |

```python
@require_role('admin')              # 僅 admin
@require_role('admin', 'operator')  # admin 或 operator
```

### 寫入操作紀錄

```python
from src.models.log import Log
from flask_jwt_extended import get_jwt_identity

Log.create(username=get_jwt_identity(), action='create_product',
           detail=f'name={name}', success=True)
```

---

## 注意事項

**登入防暴力破解**（後台 `/auth/login`、玩家 `/player/login`）：
- 每 IP 限速：每分鐘 10 次、每小時 60 次（Flask-Limiter，Redis）。
- 失敗鎖定（`src/models/login_guard.py`）：同一帳號 15 分鐘內失敗 5 次、或同一 IP 失敗 20 次，暫停登入 15 分鐘（回 429，鎖定期間密碼對也不放行）；登入成功清掉該帳號的失敗次數。失敗紀錄存在 `login_failures`，1 天後自動清掉。
- 登入失敗與鎖定都會寫進「操作紀錄」，每筆紀錄附 **IP 來源**（經 nginx 的 X-Forwarded-For，ProxyFix 還原成真正的用戶端 IP）。
- 玩家自助註冊：每 IP 每分鐘 10 次、每天 20 次。

**token 撤銷**（`src/token_version.py`）：帳號（`users`／`players`）記 `token_version`，發 token 時放進 claims（`tv`），每次請求核對（同一帳號每個 process 快取 5 秒）。改密碼（玩家本人、後台重設玩家密碼、後台使用者改密碼）時版本 +1，之前所有裝置的 access／refresh token 立刻失效；本人改自己的密碼會拿到新 token 繼續用。這個機制上線前發的 token 沒有 `tv`，視為版本 0，部署不會把大家登出。後台使用者被刪除後，他的 token 也一律失效。

| 項目 | 說明 |
|---|---|
| `conf/flask.json` | 首次啟動自動產生，已 gitignore，**勿提交版控**；屬機密，備份要保護 |
| `conf/config.ini` | 由 `.default` 複製而來，已 gitignore |
| `docker-compose.yml` | 由 `.default` 複製而來，已 gitignore |
| `app/static/admin/` | Vue build 輸出，已 gitignore（Docker build 時自動產生） |
| 環境變數密碼 | `.env` 中的密碼均為公開的範本預設值，**正式環境務必修改** |
| 預設帳號 | `admin / admin`，**首次啟動後立即修改** |
| Rate Limiting | `/auth/login` 10 次/分鐘，`/auth/refresh` 30 次/分鐘（Redis 跨 worker 共享） |
| MAX_CONTENT_LENGTH | 請求 body 上限 16 MB，超過回 `413` |
| MongoDB Index | 啟動時自動建立（`src/mongo.py` 的 `ensure_indexes()`） |
| debug 模式 | 預設 `TestingConfig`，正式部署請改用 `ProductionConfig` |
| MySQL / Redis | Redis 為必要（Rate Limit + Celery）；MySQL 目前選用 |
| 資料庫 port | 三個資料庫都不對主機映射，要連線一律走 `docker compose exec` |
| MongoDB 交易 | 獨立節點不支援多文件交易，移庫是補償式的（見[併發與一致性](#併發與一致性)） |
| 第一輪同步 | 主檔是空的時候 autocomplete 沒有結果，先跑一次同步 |
| UEX 欄位名稱 | `src/scdata.py` 的 `UEX_RESOURCES` 依官方文件撰寫，未經實測。第一次拿到 token 同步後請 `db.uex_items.findOne()` 確認 |

---

## AI 協作制度

本專案遵循 `ai-governance` 的協作制度文件（同一 Git 帳號下另一個 repo）。
交給 AI 執行任務前，相關規範重點：

| 文件 | 與本專案的關聯 |
|---|---|
| `F_權限與危險操作邊界` | 執行任何指令前先對照。本 README 的[危險操作清單](#危險操作清單)是專案化的版本 |
| `G_環境事實檔` | 環境資訊一律查 G，不重新探索。本 README 的[環境事實](#環境事實)一節對應此文件 |
| `H_變更管理與回滾規範` | **寫不出回滾步驟的變更不准執行。** 本 README 每個部署流程都附事前快照、驗證清單、回滾步驟 |
| `E_事故處置手冊` | 告警時第一個打開的檔案 |
| `D_任務交辦模板` | 交辦任務前複製填空；變更／部署類用 H 第 1 章的變更單 |
| `L_CLAUDE_md規範` | 要往 `CLAUDE.md` 加東西之前先看 |

三條與本專案最相關的鐵律：

1. **動正式環境前先開變更單**，回滾欄空白的單一律無效。
2. **驗證清單全過才算完成**，不接受「理論上會過」；任一項不過就依回滾決策點回滾，不現場 debug。
3. **環境事實有變動**（換版本、開 port、換金鑰）時，當場更新本 README 的[環境事實](#環境事實)一節與 `G_環境事實檔`。

---

## 免責聲明

This is an unofficial Star Citizen fan tool, not affiliated with the Cloud Imperium group
of companies. All content not authored by its host or users are property of their
respective owners.

本專案為非官方星際公民粉絲工具，與 Cloud Imperium 集團無任何關聯。

Star Citizen®, Squadron 42®, Roberts Space Industries® and Cloud Imperium® are
registered trademarks of Cloud Imperium Rights LLC.

CIG 允許非商業的社群工具使用遊戲資料，條件是清楚標示非官方身分。對外可見的介面
（網頁、Discord embed、匯出檔案）都要帶上這段聲明 —— Discord bot 的每個 embed footer
已透過 `bot/ui.py` 的 `DISCLAIMER` 自動附帶。避免使用會讓人誤認為官方的網域或 logo；
商業化（收費、廣告）需另外向 CIG 申請授權。

### 資料來源

| 來源 | 用途 | 授權 |
|---|---|---|
| [Star Citizen Wiki API](https://api.star-citizen.wiki) | 物品 / 載具 / 商品規格 | [原始碼](https://github.com/StarCitizenWiki/API)，AGPL-3.0 |
| [UEX Corp](https://uexcorp.space) | 價格、終端與商店位置 | 社群眾包，可能與實際伺服器有落差 |
| [unp4k](https://github.com/dolkensp/unp4k) · [ScDataDumper](https://github.com/octfx/ScDataDumper) | 遊戲檔案解包工具（上游 API 使用） | — |

資料以遊戲檔案與社群回報為基礎，非即時抓取伺服器狀態。遊戲每次改版都可能造成數值變動，
請以遊戲內顯示為準。目前資料版本可查 `GET /item/sync-status`。
