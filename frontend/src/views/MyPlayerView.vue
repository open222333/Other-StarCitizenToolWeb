<!--
  玩家個人頁（需要玩家登入，不是後台登入）。滿版版面，4 個主分頁：

  - 倉庫（我自己的物品，看現況也在這裡動；一頁，下面三個用按鈕展開，比照艦隊）
      · 物品庫存：目前登記了哪些物品。上方有共用搜尋卡（物品名稱／物品類型／星系／行星／地點）
      · 物品資料：瀏覽物品主檔（名稱、類型、數值、購買地點），唯讀
      · 商品購買地點：勾選多種商品，列出全部都買得到的交易終端（原本在「查詢」）
      · 新增／異動：一次增減多筆，每列各自可選「＋增加」或「－減少」
        （原本的「新增物品」「庫存異動」合併；增加一個還沒登記的物品就是新增）
      · 庫存紀錄：增加／減少的歷史。上方同樣有篩選區
  - 藍圖：自己的藍圖名冊，可增刪（一頁；「登記藍圖資料」用按鈕展開，原本的藍圖資料＋批量登記合併）。**只能從主檔選**，不接受自由輸入
    （見 src/models/blueprint.py 與 app/player/view.py 的 add_my_blueprint）。
    玩家端不顯示也不選「狀態」—— 登記的意思就是「我有這張圖」，一律送
    obtained（已取得）。後端與後台管理頁仍保留完整的 UNLOCK_STATUSES，
    管理員設過的非 obtained 狀態在「查詢 › 持有藍圖」還是會標出來。
  - 查詢持有資訊（原「查詢」；別人的東西，唯讀）
      一個區塊：一張搜尋卡（名稱、玩家、種類＋單一種類的專用條件）＋一張整合列表（物品／藍圖／船艦，不屬於那一類的欄位留空）
      · 持有物品（公會庫＋所有玩家個人庫，見 app/inventory/view.py 的 search_stock）
      · 持有藍圖：某張藍圖誰登記了
      · 持有船艦：誰有哪款船
  - 個人資料：暱稱／Discord／備註可以自己改，遊戲ID（star_citizen_id）不開放修改
    （它同時是 inventory.player / discord_bindings.handle 的鍵值，改了個人庫存會對不起來）

  Discord 有一個「公開給其他玩家」的勾選（discord_public，預設 false）。
  勾了之後別人在「查詢」的結果裡才看得到聯絡方式，用意是「找到有這張圖的人
  去問他能不能幫做」。遮蔽是在**後端**做的（見 Player.display_names_by_scid
  與 Blueprint._redact_contact），前端只判斷「有沒有拿到值」，不自己解讀旗標。

  「新增／異動」是跳出視窗（components/StockWizard.vue）：先選地點、再勾物品（數量不限）、最後設定數量送出。

  地點的搜尋一律是「星系／行星／地點」三段（utils/locationArea.js、
  components/LocationAreaFilter.vue）。

  查詢持有資訊拆在 components/PlayerHoldersSearch.vue：「持有者」都顯示成「暱稱（遊戲ID）」（見那邊的 holderLabel）。
  物品那張的 nickname 是後端 /inventory/where 補的 ——
  inventory.player 只存 RSI handle，沒有暱稱（見 Player.display_names_by_scid）。

  畫面上不放固定的使用說明（CLAUDE.md 介面文字原則；工具網站的連結描述直接顯示在卡片上）。
  會隨狀態變的訊息（「以下 3 筆都會登記到
  Area18」、「顯示 2 / 3 筆」、選中物品的綠色勾勾）留在原地常駐顯示。

  藍圖刻意獨立在頂層，不塞進倉庫：它是布林狀態的名冊（有／沒有這張圖），
  跟數量會變動的庫存物品不是同一種東西（見 src/models/blueprint.py 的開頭說明）。
  它跟「查詢 › 持有藍圖」的分界是**資料範圍**：這裡是我的、可寫入，
  查詢那邊是全部玩家的、唯讀。

  版面：.scifi-app（滿版）+ sticky 頂端工具列 + 分頁列（放不下時折行）+ 下層分頁，
  配色由 stores/scifiTheme.js 管，玩家可自行更換（ScifiThemePicker）。
  分頁狀態同步在 URL 的 ?tab= 與 ?sub=。
-->
<template>
  <div class="scifi-page scifi-app has-bottom-nav">
    <!-- ══════════ 跳出視窗（v-show 一直掛著；登記藍圖／船艦資料的搜尋卡用 Teleport defer 移進來）══════════ -->
    <!-- 個人資料（點最上方的名字打開，舊網址 ?tab=profile 也會打開） -->
    <SfModal v-if="!isGuest" id="profile" v-model:open="profileOpen" title="個人資料" icon="bi bi-person-gear" width="760px">
        <Transition name="alert-slide">
          <div v-if="profileError" class="alert alert-danger py-2">{{ profileError }}</div>
        </Transition>

        <div v-if="player" class="card scifi-card">
          <div class="card-body">
            <div class="mb-3">
              <label class="form-label small fw-semibold" for="profile-scid">遊戲ID（Star Citizen ID）</label>
              <input id="profile-scid" :value="player.star_citizen_id" type="text" class="form-control" disabled>
            </div>
            <div class="mb-3">
              <label class="form-label small fw-semibold" for="profile-nickname">暱稱</label>
              <input id="profile-nickname" v-model="profileForm.nickname" type="text" class="form-control">
            </div>
            <!-- Discord 兩個欄位放在同一張卡裡，公開勾選就在下面 ——
                 勾選管的是這兩個欄位，分開放會看不出關聯。 -->
            <div class="card scifi-card mb-3">
              <div class="card-body py-3">
                <div class="row g-2">
                  <div class="col-12 col-md-6">
                    <label class="form-label small fw-semibold mb-1" for="profile-discord-name">Discord 名稱</label>
                    <input id="profile-discord-name" v-model="profileForm.discord_name" type="text" class="form-control form-control-sm">
                  </div>
                  <div class="col-12 col-md-6">
                    <label class="form-label small fw-semibold mb-1" for="profile-discord-id">Discord ID</label>
                    <input id="profile-discord-id" v-model="profileForm.discord_id" type="text" class="form-control form-control-sm">
                  </div>
                </div>

                <div class="form-check mt-3">
                  <input class="form-check-input" type="checkbox" id="discord-public"
                    v-model="profileForm.discord_public">
                  <label class="form-check-label small" for="discord-public">
                    公開給其他玩家
                  </label>
                </div>
              </div>
            </div>
            <div class="mb-3">
              <label class="form-label small fw-semibold" for="profile-notes">備註</label>
              <textarea id="profile-notes" v-model="profileForm.notes" class="form-control" rows="2"></textarea>
            </div>
            <button class="btn btn-primary" :disabled="savingProfile" @click="saveProfile">
              <span v-if="savingProfile" class="spinner-border spinner-border-sm me-1"></span>
              儲存
            </button>
          </div>
        </div>

        <!-- 顯示的分頁：勾掉的分頁不出現在分頁列（手機底部列／更多），存在帳號上，換裝置也一樣；後台設成「預設不顯示」的要在這裡打開 -->
        <div v-if="player" class="card scifi-card mt-3">
          <div class="card-body">
            <h3 class="sf-drawer__title"><i class="bi bi-ui-checks-grid me-1"></i>顯示的分頁</h3>
            <div class="tab-prefs">
              <div v-for="tab in orderedTabs" :key="tab.key" class="form-check mb-0">
                <input :id="`tab-show-${tab.key}`" class="form-check-input" type="checkbox"
                  :checked="isTabShown(tab.key)"
                  :disabled="savingTabs" @change="toggleTab(tab.key, $event.target.checked)">
                <label class="form-check-label" :for="`tab-show-${tab.key}`">
                  {{ tab.label }}
                </label>
              </div>
            </div>
            <div v-if="tabsError" class="sf-bad mt-2">{{ tabsError }}</div>
          </div>
        </div>

        <!-- 更改密碼：只在「個人資料」視窗打開時才放進 DOM，並包成自己的 <form>（附隱藏的帳號欄位）。
             否則瀏覽器會把自動填入的「目前密碼」跟其他分頁的搜尋欄位湊成一組帳密，
             打完搜尋字、切分頁（網址改變）時就跳出「要儲存密碼嗎」。 -->
        <div v-if="player && profileOpen" class="card scifi-card mt-3">
          <form class="card-body" autocomplete="on" @submit.prevent="changePassword">
            <input type="text" name="username" autocomplete="username" :value="player.star_citizen_id"
              readonly hidden aria-hidden="true" tabindex="-1">
            <h3 class="sf-drawer__title"><i class="bi bi-key me-1"></i>更改密碼</h3>
            <Transition name="alert-slide">
              <div v-if="pwError" class="alert alert-danger py-2">{{ pwError }}</div>
            </Transition>

            <div class="mb-3">
              <label class="form-label small fw-semibold" for="pw-current">目前密碼</label>
              <input id="pw-current" v-model="pwForm.current_password" type="password" class="form-control"
                autocomplete="current-password">
            </div>
            <div class="mb-3">
              <label class="form-label small fw-semibold" for="pw-new">新密碼</label>
              <input id="pw-new" v-model="pwForm.new_password" type="password" class="form-control" minlength="6"
                :class="{ 'is-invalid': pwShort }" :aria-invalid="pwShort ? 'true' : undefined" aria-describedby="pw-new-err"
                placeholder="至少 6 個字元" autocomplete="new-password">
              <div id="pw-new-err" class="invalid-feedback">新密碼至少需要 6 個字元</div>
            </div>
            <div class="mb-3">
              <label class="form-label small fw-semibold" for="pw-confirm">確認新密碼</label>
              <input id="pw-confirm" v-model="pwForm.confirm_password" type="password" class="form-control" minlength="6"
                :class="{ 'is-invalid': pwMismatch }" :aria-invalid="pwMismatch ? 'true' : undefined" aria-describedby="pw-confirm-err"
                placeholder="再輸入一次新密碼" autocomplete="new-password">
              <div id="pw-confirm-err" class="invalid-feedback">兩次輸入的新密碼不一致</div>
            </div>
            <button type="submit" class="btn btn-primary" :disabled="changingPassword || pwShort || pwMismatch">
              <span v-if="changingPassword" class="spinner-border spinner-border-sm me-1"></span>
              更改密碼
            </button>
          </form>
        </div>

        <!-- Discord 綁定碼：Discord 帳號沒辦法自己證明它屬於哪個遊戲帳號，
             所以「證明」這一步只能放在需要密碼登入的這一頁。 -->
        <div v-if="player" class="card scifi-card mt-3">
          <div class="card-body">
            <h3 class="sf-drawer__title"><i class="bi bi-discord me-1"></i>Discord 綁定</h3>

            <Transition name="alert-slide">
              <div v-if="bindError" class="alert alert-danger py-2">{{ bindError }}</div>
            </Transition>

            <div v-if="bindCode" class="mb-3">
              <div class="p-3 rounded" style="background: var(--sf-panel-2, rgba(255,255,255,.06))">
                <code class="d-block" style="user-select: all; word-break: break-all">
                  /bind handle:{{ player.star_citizen_id }} code:{{ bindCode }}
                </code>
              </div>
              <div class="small mt-2" style="color: var(--sf-text-muted)">
                有效期限至 {{ fmtTime(bindCodeExpiresAt) }}
              </div>
            </div>

            <button class="btn btn-primary" :disabled="issuingCode" @click="issueDiscordCode">
              <span v-if="issuingCode" class="spinner-border spinner-border-sm me-1"></span>
              {{ bindCode ? '重新產生綁定碼' : '產生 Discord 綁定碼' }}
            </button>
          </div>
        </div>
    </SfModal>

    <!-- 定居點（頂端名字右邊的按鈕）：從可選居住地（/starmap/home-locations）選一個，下面是「全部物品轉移到定居點」 -->
    <SfModal id="home" v-model:open="homeOpen" title="定居點" icon="bi bi-house">
      <div class="card scifi-card">
        <div class="card-body py-3">
          <div class="row g-2 align-items-end">
            <div class="col-12 col-md-6">
              <label class="form-label small fw-semibold mb-1" for="home-select">定居點</label>
              <select id="home-select" v-model="homeDraft" class="form-select form-select-sm">
                <option value="">未設定</option>
                <optgroup v-for="g in homeGroups" :key="g.system" :label="g.system_zh ? `${g.system_zh}（${g.system}）` : g.system">
                  <option v-for="h in g.items" :key="h.name" :value="h.name">{{ homeOptionLabel(h) }}</option>
                </optgroup>
              </select>
            </div>
            <div class="col-12 col-md-6 d-flex gap-2">
              <button type="button" class="btn btn-sm btn-primary" :disabled="savingHome || homeDraft === (homeLocation || '')"
                @click="saveHome(homeDraft)">儲存</button>
              <button v-if="homeLocation" type="button" class="btn btn-sm btn-warning" :disabled="savingHome"
                @click="saveHome('')">清除定居點</button>
            </div>
          </div>
        </div>
      </div>
      <div v-if="homeLocation" class="card scifi-card mt-2">
        <div class="card-body py-3">
          <h4 class="sf-drawer__title mb-2"><i class="bi bi-box-arrow-in-down me-1"></i>全部物品轉移到定居點</h4>
          <div v-if="!moveAllPending.length" class="text-muted">所有物品都已經在 {{ locLabel(homeLocation) }}。</div>
          <template v-else>
            <div class="mb-2">
              將 {{ moveAllPending.length }} 筆、共 {{ moveAllUnits }} 件物品（來自 {{ moveAllSources }} 個地點）移到
              <span class="fw-semibold">{{ locLabel(homeLocation) }}</span>。
            </div>
            <button type="button" class="btn btn-sm btn-primary" :disabled="movingAll" @click="moveAllHome">
              <span v-if="movingAll" class="spinner-border spinner-border-sm me-1"></span>確定轉移
            </button>
          </template>
        </div>
      </div>
    </SfModal>
    <!-- 藍圖 › 登記藍圖資料：遊戲藍圖資料庫，點一列看配方與解鎖任務；每列「登記」，或勾選多張一次登記。
         上方是藍圖分頁的共用搜尋卡（開視窗時用 Teleport 移進來），舊網址 ?tab=blueprints&sub=data|bulk 一進來就打開 -->
    <SfModal id="bp-data" v-model:open="bpDataOpen" title="登記藍圖資料" icon="bi bi-journal-text" width="1440px">
      <div id="bp-modal-filters"></div>
      <BlueprintMasterBrowser v-if="bpDataOnce('open')" player :fetcher="playerAuth.playerFetch" card-class="card scifi-card"
        :active="activePane === 'blueprints' && bpDataOpen" :shared-filters="bpFilters"
        :registered-uuids="myBlueprintUuids" @registered="onBulkRegistered" />
    </SfModal>
    <!-- 任務 › 勢力聲望：勢力的聲望階級與每一階解鎖的任務（見 components/FactionReputation.vue） -->
    <!-- 任務列表點勢力名稱打開（repFaction＝那個勢力，直接顯示、不出現搜尋卡）；舊網址 ?open=reputation 沒指定勢力時照舊可以搜尋 -->
    <SfModal id="faction-rep" v-model:open="factionRepOpen" :title="repFaction.name ? `勢力聲望 · ${repFaction.name}` : '勢力聲望'"
      icon="bi bi-award" width="1100px">
      <FactionReputation v-if="factionRepOnce('open')" :key="repFaction.id" :faction-id="repFaction.id" :fetcher="playerAuth.playerFetch"
        :active="activePane === 'missions' && factionRepOpen"
        :registered-uuids="isGuest ? null : myBlueprintUuids" :can-register="!isGuest" @registered="onBulkRegistered" />
    </SfModal>
    <!-- 艦隊 › 編輯：數量（多艘同款）、每一艘的識別名稱與配件網址 -->
    <SfModal id="fleet-edit" v-model:open="fleetEditOpen" :title="fleetEditRow ? `編輯 ${fleetEditRow.vehicle?.name_zh || fleetEditRow.name}` : '編輯'"
      icon="bi bi-pencil-square" width="960px">
      <template v-for="row in (fleetEditRow ? [fleetEditRow] : [])" :key="row._id">
      <!-- 數量：－／＋ 一次加減 1，也可以直接輸入數字 -->
      <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
        <label class="mb-0" :for="`fleet-qty-${row._id}`">數量</label>
        <div class="input-group input-group-sm myfleet-qty">
          <button type="button" class="btn btn-secondary" aria-label="減少 1 艘"
            :disabled="savingFleetId === row._id || row.quantity <= 1"
            @click="setFleetQuantity(row, row.quantity - 1)"><i class="bi bi-dash-lg"></i></button>
          <input :id="`fleet-qty-${row._id}`" type="number" min="1" :max="fleetMaxQuantity"
            class="form-control text-center" :value="row.quantity"
            :disabled="savingFleetId === row._id" @change="updateFleetQuantity(row, $event)">
          <button type="button" class="btn btn-success" aria-label="增加 1 艘"
            :disabled="savingFleetId === row._id || row.quantity >= fleetMaxQuantity"
            @click="setFleetQuantity(row, row.quantity + 1)"><i class="bi bi-plus-lg"></i></button>
        </div>
      </div>
      <!-- 每一艘一列：識別名稱公開在「查詢持有資訊」（玩家 · 識別名稱 · 配件碼），後台列表不放；
           配件網址設在每一艘上（「設置配件網址」），一樣公開給其他玩家 -->
      <template v-for="n in row.quantity" :key="n">
      <div class="sf-tree-leaf">
        <span class="sf-tree-title text-nowrap">第 {{ n }} 艘</span>
        <input :id="`unit-name-${row._id}-${n}`" type="text" class="form-control form-control-sm" style="max-width: 18rem"
          maxlength="50" placeholder="識別名稱" :value="row.unit_names?.[n - 1] || ''"
          :aria-label="`${row.vehicle?.name_zh || row.name} 第 ${n} 艘的識別名稱`"
          :disabled="savingFleetId === row._id" @keydown.enter="saveUnitName(row, n - 1, $event)">
        <!-- 輸入後按這個（或 Enter）才存 -->
        <button type="button" class="btn btn-sm btn-primary text-nowrap" :disabled="savingFleetId === row._id"
          @click="saveUnitNameFromInput(row, n)">設置識別名稱</button>
        <VehicleLoadoutLinks v-if="loadoutEditId !== `${row._id}:${n}` && row.unit_loadouts?.[n - 1]?.length"
          :links="row.unit_loadouts[n - 1]" button-class="btn-loadout" hide-label />
        <span class="ms-auto"></span>
        <!-- 設置按鈕放最右、用綠色，跟左邊已設好的網址按鈕（主題色）區分 -->
        <button type="button" class="btn btn-sm btn-success text-nowrap"
          :aria-expanded="loadoutEditId === `${row._id}:${n}` ? 'true' : 'false'"
          @click="toggleLoadoutEdit(row, n)">
          <i class="bi me-1" :class="loadoutEditId === `${row._id}:${n}` ? 'bi-x-lg' : 'bi-gear'"></i>設置配件網址
        </button>
        <!-- 好幾艘時可以只刪這一艘（只剩 1 艘時用船名右邊的刪除） -->
        <template v-if="row.quantity > 1 && confirmDeleteKey === `unit:${row._id}:${n}`">
          <span class="text-nowrap">確定刪除第 {{ n }} 艘？</span>
          <button type="button" class="btn btn-sm btn-danger text-nowrap" :aria-label="`確定刪除第 ${n} 艘`"
            :disabled="savingFleetId === row._id || deletingKey === `unit:${row._id}:${n}`" @click="removeFleetUnit(row, n)">
            <span v-if="deletingKey === `unit:${row._id}:${n}`" class="spinner-border spinner-border-sm me-1"></span>刪除
          </button>
          <button type="button" class="btn btn-sm btn-secondary text-nowrap"
            :disabled="deletingKey === `unit:${row._id}:${n}`" @click="confirmDeleteKey = ''">取消</button>
        </template>
        <button v-else-if="row.quantity > 1" type="button" class="btn btn-sm btn-danger text-nowrap"
          :aria-label="`刪除第 ${n} 艘`" :disabled="savingFleetId === row._id"
          @click="confirmDeleteKey = `unit:${row._id}:${n}`">
          <i class="bi bi-trash"></i>
        </button>
      </div>
      <div v-if="loadoutEditId === `${row._id}:${n}`" class="sf-tree-leaf d-block">
        <div class="mb-1">第 {{ n }} 艘的配件網址</div>
        <div v-for="(link, i) in loadoutDraft" :key="i" class="d-flex flex-wrap gap-2 mb-1">
          <input v-model="link.label" type="text" class="form-control form-control-sm loadout-label-input"
            placeholder="標籤（選填）" maxlength="50" :aria-label="`第 ${i + 1} 條標籤`">
          <input v-model="link.url" type="text" class="form-control form-control-sm loadout-url-input"
            placeholder="abcd1234 或 https://erkul.games/s/abcd1234" :aria-label="`第 ${i + 1} 條配件網址`">
          <!-- 預設公開（查詢持有資訊看得到）；關掉就只有自己看得到 -->
          <div class="form-check form-switch mb-0 align-self-center text-nowrap">
            <input :id="`loadout-public-${i}`" v-model="link.public" class="form-check-input" type="checkbox" role="switch">
            <label class="form-check-label" :for="`loadout-public-${i}`">公開</label>
          </div>
          <button type="button" class="btn btn-sm btn-danger" :aria-label="`移除第 ${i + 1} 條`"
            @click="loadoutDraft.splice(i, 1)"><i class="bi bi-x-lg"></i></button>
        </div>
        <div class="d-flex flex-wrap align-items-center gap-2 mt-1">
          <button v-if="loadoutDraft.length < 10" type="button" class="btn btn-sm btn-success"
            @click="loadoutDraft.push({ label: '', url: '', public: true })"><i class="bi bi-plus-lg me-1"></i>新增</button>
          <button type="button" class="btn btn-sm btn-primary" :disabled="savingFleetId === row._id"
            @click="saveLoadouts(row, n)">儲存</button>
          <button type="button" class="btn btn-sm btn-secondary" @click="loadoutEditId = ''">取消</button>
        </div>
      </div>
      </template>
      </template>
    </SfModal>
    <!-- 艦隊 › JSON 匯入：HangarXPLOR 匯出的機庫船單（見 components/FleetImport.vue）；每次打開都是新的匯入 -->
    <SfModal id="fleet-import" v-model:open="fleetImportOpen" title="JSON 匯入" icon="bi bi-filetype-json" width="960px">
      <FleetImport v-if="fleetImportOpen" :fetcher="playerAuth.playerFetch" card-class="card scifi-card" @imported="onFleetImported" />
    </SfModal>
    <!-- 艦隊 › 登記船艦資料：載具主檔＋官網價／遊戲內購買價／租船價，在這裡登記（單艘或勾選批量，
         components/VehicleDataBrowser.vue）；上方是艦隊分頁的共用搜尋卡（Teleport 移進來）；舊網址 ?tab=fleet&sub=data|bulk 直接打開 -->
    <SfModal id="fleet-data" v-model:open="fleetDataOpen" title="登記船艦資料" icon="bi bi-info-circle" width="1440px">
      <div id="fleet-modal-filters"></div>
      <VehicleDataBrowser v-if="fleetDataOnce('open')" :fetcher="playerAuth.playerFetch" :filters="fleetFilters"
        :registered-uuids="fleetVehicleUuids" :active="activePane === 'fleet' && fleetDataOpen"
        @registered="loadFleet" />
    </SfModal>

    <!-- ══════════ 頂端工具列（捲動時固定） ══════════ -->
    <header class="scifi-topbar">
      <!-- 三欄：左邊空白、中間玩家名稱（置中）、右邊配色與登出 -->
      <span class="scifi-topbar__side" aria-hidden="true"></span>

      <div class="scifi-topbar__center">
        <h1 v-if="isGuest || !player" class="scifi-topbar__title">
          <span>{{ isGuest ? '星際公民工具' : '個人資料' }}</span>
        </h1>
        <!-- 名字＋遊戲ID：點了打開「個人資料」視窗（暱稱、Discord、顯示的分頁、密碼、Discord 綁定） -->
        <h1 v-else class="scifi-topbar__title">
          <button type="button" class="scifi-topbar__me" aria-haspopup="dialog" title="個人資料"
            :aria-label="`個人資料：${player.nickname || player.star_citizen_id}`" @click="profileOpen = true">
            <span class="scifi-topbar__name">{{ player.nickname || player.star_citizen_id }}</span>
            <span v-if="player.nickname" class="scifi-topbar__id d-none d-sm-inline">{{ player.star_citizen_id }}</span>
            <i class="bi bi-gear scifi-topbar__me-gear" aria-hidden="true"></i>
          </button>
        </h1>
        <!-- 定居點：設定／清除＋全部物品轉移到定居點，都在跳出的視窗裡 -->
        <button v-if="player" type="button" class="btn btn-sm btn-success scifi-topbar__home" aria-haspopup="dialog"
          :aria-label="homeLocation ? `定居點：${locLabel(homeLocation)}` : '設置定居點'" @click="toggleHome">
          <i class="bi bi-house"></i>
          <span class="d-none d-md-inline ms-1">{{ homeLocation ? locLabel(homeLocation) : '設置定居點' }}</span>
        </button>
      </div>

      <div class="scifi-topbar__side scifi-topbar__actions">
        <!-- 前往分頁（Ctrl+K／⌘K 也能開，components/SfCommandPalette.vue） -->
        <button type="button" class="btn btn-secondary btn-sm" aria-haspopup="dialog" aria-label="前往分頁" title="前往分頁（Ctrl+K）"
          aria-keyshortcuts="Control+K Meta+K" @click="paletteOpen = true">
          <i class="bi bi-command"></i></button>
        <!-- 使用說明（公開頁面 /player/help） -->
        <RouterLink :to="PLAYER_HELP_PATH" class="btn btn-info btn-sm" aria-label="使用說明" title="使用說明">
          <i class="bi bi-question-circle"></i><span class="d-none d-lg-inline ms-1">說明</span></RouterLink>
        <ScifiThemePicker />
        <!-- 沒登入：一個「登入／註冊」按鈕，打開跳出視窗（components/PlayerAuthModal.vue，視窗上方切換登入或註冊） -->
        <button v-if="isGuest" type="button" class="btn btn-primary btn-sm" aria-haspopup="dialog" aria-label="登入／註冊"
          @click="openAuth('login')">
          <i class="bi bi-person-circle"></i><span class="d-none d-sm-inline ms-1">登入／註冊</span></button>
        <button v-else class="btn btn-danger btn-sm" aria-label="登出" title="登出" @click="logout">
          <i class="bi bi-box-arrow-right"></i>
          <span class="d-none d-sm-inline ms-1">登出</span>
        </button>
      </div>
    </header>

    <!-- ══════════ 分頁列（放不下時折到下一列；手機改成底部導覽；「個人資料」視窗可以選要顯示哪些分頁） ══════════ -->
    <nav class="scifi-tabs">
      <ul class="nav nav-tabs" role="tablist">
        <li class="nav-item" v-for="tab in visibleTabs" :key="tab.key" role="presentation">
          <button
            class="nav-link"
            :class="{ active: activeTab === tab.key }"
            role="tab"
            :aria-selected="activeTab === tab.key"
            :aria-controls="`panel-${tab.key}`"
            :id="`tab-${tab.key}`"
            @click="setTab(tab.key)"
          >
            {{ tab.label }}
          </button>
        </li>
      </ul>
    </nav>

    <!-- ══════════ 下層分頁（倉庫／查詢才有） ══════════ -->
    <nav v-if="subTabsOf(activeTab).length && !(isGuest && activeTabMeta?.member)" class="scifi-subtabs">
      <div class="btn-group" role="tablist">
        <button
          v-for="sub in subTabsOf(activeTab)"
          :key="sub.key"
          class="btn btn-subtab"
          :class="{ active: activeSub === sub.key }"
          role="tab"
          :aria-selected="activeSub === sub.key"
          :aria-controls="`panel-${activeTab}-${sub.key}`"
          :id="`subtab-${activeTab}-${sub.key}`"
          @click="setSub(sub.key)"
        >{{ sub.label }}</button>
      </div>
    </nav>

    <!-- ══════════ 內容區（滿版） ══════════ -->
    <div class="scifi-body sf-split">
    <SfState v-if="loadingPlayer || playerError" class="mb-3" :loading="loadingPlayer" :error="playerError" @retry="loadPlayer" />
    <!-- ══════════ 倉庫 › 工具列：展開區塊的開關＋重新整理放最上面，開關不用捲到列表那邊 ══════════ -->
    <div v-show="!isGuest && activePane === 'warehouse'" class="sf-toolbar">
      <button aria-label="新增／異動" class="btn btn-sm btn-success" @click="stockWizardRef?.openNew()">
        <i class="bi bi-plus-slash-minus me-1"></i><span class="sf-btn-text">新增／異動</span>
      </button>
      <button :aria-label="historyOpen ? '收起紀錄' : '庫存紀錄'" class="btn btn-sm" :class="historyOpen ? 'btn-secondary' : 'btn-info'"
        :aria-expanded="historyOpen ? 'true' : 'false'" @click="historyOpen = !historyOpen">
        <i class="bi me-1" :class="historyOpen ? 'bi-x-lg' : 'bi-clock-history'"></i><span class="sf-btn-text">{{ historyOpen ? '收起紀錄' : '庫存紀錄' }}</span>
      </button>
      <button class="btn btn-sm btn-primary" @click="refreshWarehouse" aria-label="重新整理"><i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span></button>
    </div>
    <!-- 倉庫 › 共用篩選：只有這一張，同時篩「物品庫存」跟展開的「庫存紀錄」 -->
    <InventoryFilterBar v-show="!isGuest && activePane === 'warehouse'"
      :rows="warehouseFilterRows" :known-locations="locations" :counts="warehouseFilterCounts" :loc-label="locLabel"
      :type-options="itemTypeOptions" v-model:q="stockFilter.q" v-model:types="stockFilter.types"
      v-model:dismantle="stockFilter.dismantle" :dismantle-options="dismantleOptions"
      v-model:systems="stockFilter.systems"
      v-model:planets="stockFilter.planets" v-model:locations="stockFilter.locations" />


    <!-- ══════════ 資料庫：搜尋條件、排序、頁碼、展開的那一筆都記在網址上（composables/useUrlSync.js），
         複製下來貼給別人就是同一個畫面 ══════════ -->
    <div v-show="dbPaneActive" class="sf-toolbar">
      <button type="button" class="btn btn-sm btn-primary" aria-label="複製這一頁的連結" @click="copyDbLink">
        <i class="bi bi-link-45deg me-1"></i><span class="sf-btn-text">複製連結</span>
      </button>
      <!-- 列表要顯示哪些欄位（各列表用 composables/useColumns.js 登記，key＝網址前綴） -->
      <ColumnPicker :list-key="DB_URL_PREFIX[activePane] || ''" />
    </div>

    <!-- ══════════ 物品 › 物品資料：瀏覽物品主檔（唯讀），自己的搜尋卡（不含地點） ══════════ -->
    <div v-show="activeTab === 'items' && activeSub === 'data'" id="panel-items-data" class="sf-split">
      <InventoryFilterBar :rows="[]" :show-locations="false" show-buyable :type-options="itemTypeTreeOpts"
        v-model:q="itemDataFilter.q" v-model:types="itemDataFilter.types" v-model:buyable="itemDataFilter.buyable"
        v-model:dismantlable="itemDataFilter.dismantlable" v-model:dismantle="itemDataFilter.dismantle"
        :dismantle-options="dismantleOptions" />
      <ItemDataBrowser v-if="paneOnce('data')" url-prefix="di_" :fetcher="playerAuth.playerFetch" :filters="itemDataFilters"
        :active="activeTab === 'items' && activeSub === 'data'" />
    </div>

    <!-- ══════════ 資料庫 › 藍圖：遊戲藍圖資料庫（不登入也能看；登入後每列多「登記」）。
         搜尋卡跟「艦長室 › 藍圖」共用（Teleport 移進來）══════════ -->
    <div v-show="itemsBpActive" id="panel-items-bpdata" class="sf-split">
      <div id="items-bp-filters" class="sf-split__side"></div>
      <BlueprintMasterBrowser v-if="paneOnce('bpdata')" url-prefix="db_" player :fetcher="playerAuth.playerFetch" card-class="card scifi-card"
        :active="itemsBpActive" :shared-filters="itemsBpFilters"
        :registered-uuids="isGuest ? null : myBlueprintUuids" @registered="onBulkRegistered" />
    </div>

    <!-- ══════════ 資料庫 › 艦船：載具主檔＋價格（不登入也能看；登入後可以登記到我的艦隊）。
         搜尋卡跟「艦長室 › 艦隊」共用（Teleport 移進來）══════════ -->
    <div v-show="itemsVehActive" id="panel-items-vehicles" class="sf-split">
      <div id="items-veh-filters" class="sf-split__side"></div>
      <VehicleDataBrowser v-if="paneOnce('vehicles')" url-prefix="dv_" :fetcher="playerAuth.playerFetch" :filters="fleetFilters" :can-register="!isGuest"
        :registered-uuids="fleetVehicleUuids" :active="itemsVehActive" @registered="loadFleet" />
    </div>

    <!-- ══════════ 資料庫 › 勢力：全部勢力（聲望種類、任務類型、任務數），展開看聲望階級與任務（見 components/FactionDatabase.vue）══════════ -->
    <div v-if="paneOnce('factions')" v-show="activePane === 'factions'" id="panel-items-factions">
      <FactionDatabase url-prefix="df_" :fetcher="playerAuth.playerFetch" :active="activePane === 'factions'" card-class="card scifi-card"
        :registered-uuids="isGuest ? null : myBlueprintUuids" :can-register="!isGuest" @registered="onBulkRegistered" />
    </div>

    <!-- ══════════ 資料庫 › 維克洛：維克洛的交易（獎勵、要交的物品與數量，見 components/WikeloDatabase.vue）══════════ -->
    <div v-if="paneOnce('wikelo')" v-show="activePane === 'wikelo'" id="panel-items-wikelo">
      <WikeloDatabase url-prefix="dw_" :fetcher="playerAuth.playerFetch" :active="activePane === 'wikelo'" :inventory="isGuest ? null : myInventory" :find="wikeloFind" />
    </div>

    <!-- ══════════ 資料庫 › 船價：RSI 商店美金價與上架紀錄（components/ShipPriceDatabase.vue）══════════ -->
    <div v-if="paneOnce('shipprices')" v-show="activePane === 'shipprices'" id="panel-items-shipprices">
      <ShipPriceDatabase url-prefix="dp_" :fetcher="playerAuth.playerFetch" :active="activePane === 'shipprices'" />
    </div>

    <!-- ══════════ 資料庫 › 飛船組件：選種類列出全部組件與參數（components/ShipComponentDatabase.vue）══════════ -->
    <div v-if="paneOnce('components')" v-show="activePane === 'components'" id="panel-items-components">
      <ShipComponentDatabase url-prefix="dc_" :fetcher="playerAuth.playerFetch" :active="activePane === 'components'" />
    </div>

    <!-- ══════════ 資料庫 › 礦物：每種礦物可以在哪裡挖到（scunpacked 的礦床與地點資料，見 components/MineralDatabase.vue）══════════ -->
    <div v-if="paneOnce('minerals')" v-show="activeTab === 'items' && activeSub === 'minerals'" id="panel-items-minerals">
      <MineralDatabase url-prefix="dn_" :find="mineralFind" :fetcher="playerAuth.playerFetch" :active="activeTab === 'items' && activeSub === 'minerals'"
        card-class="card scifi-card" />
    </div>

    <!-- ══════════ 資料庫 › 商品購買地點：勾選多種商品，列出全部都買得到的交易終端（UEX 價格表）══════════ -->
    <div v-show="activeTab === 'items' && activeSub === 'commodities'" id="panel-items-commodities">
      <CommodityBuyFinder v-if="paneOnce('commodities')" url-prefix="dk_" :fetcher="playerAuth.playerFetch" card-class="card scifi-card"
        :active="activeTab === 'items' && activeSub === 'commodities'" />
    </div>

    <!-- ══════════ 查詢持有資訊（components/PlayerHoldersSearch.vue）══════════ -->
    <PlayerHoldersSearch v-if="!isGuest && tabOnce('search')" v-show="activeTab === 'search'"
      :fetcher="playerAuth.playerFetch" :active="!isGuest && activeTab === 'search'" :locations="locations"
      :loc-label="locLabel" :item-type-tree-opts="itemTypeTreeOpts" :blueprint-type-options="blueprintTypeOptions"
      :vehicle-facets="vehicleFacets" :vehicle-size-options="vehicleSizeOptions" :manufacturer-options="manufacturerOptions" />

    <!-- ══════════ 倉庫 › 庫存紀錄（原本的獨立分頁，改成物品庫存上方按「庫存紀錄」展開；
         舊網址 ?tab=warehouse&sub=history 直接展開）══════════ -->
    <div v-show="!isGuest && activePane === 'warehouse' && historyOpen" class="sf-drawer">
      <h3 class="sf-drawer__title"><i class="bi bi-clock-history me-1"></i>庫存紀錄</h3>
      <SfState :skeleton="6" :loading="loadingHistory" :empty="!filteredHistory.length"
        :empty-text="history.length ? '沒有符合篩選條件的紀錄。' : '目前沒有任何紀錄。'">
      <div class="card scifi-card">
      <div class="card-body p-0">
      <div style="overflow-x: auto">
      <table class="table table-hover align-middle mb-0 sf-stack history-stack">
        <thead class="table-light">
          <tr>
            <SortTh :sort="historySort" field="ts" class="ps-3">時間</SortTh>
            <SortTh :sort="historySort" field="action">動作</SortTh>
            <SortTh :sort="historySort" field="item">物品</SortTh>
            <SortTh :sort="historySort" field="location">地點</SortTh>
            <SortTh :sort="historySort" field="delta" class="text-end">數量</SortTh>
            <SortTh :sort="historySort" field="note" class="sf-wrap pe-3">備註</SortTh>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in historySort.sorted.value" :key="i">
            <td class="ps-3 text-muted text-nowrap" data-label="時間">{{ formatTs(row.ts) }}</td>
            <td data-label="動作">
              <span v-if="row.delta > 0" class="badge text-bg-success">增加</span>
              <span v-else class="badge text-bg-danger">減少</span>
            </td>
            <td class="sf-stack__title">
              <span class="fw-semibold">{{ row.item_name_zh || row.item_name }}</span>
              <span v-if="row.item_name_zh" class="sf-name__en">{{ row.item_name }}</span>
            </td>
            <td data-label="地點">{{ locLabel(row.location) }}<span v-if="row.container" class="text-muted"> / {{ row.container }}</span></td>
            <td class="text-end" data-label="數量">{{ row.delta > 0 ? '+' : '' }}{{ row.delta }}</td>
            <td class="text-muted sf-wrap pe-3" data-label="備註">{{ row.note || '—' }}</td>
          </tr>
        </tbody>
      </table>
      </div>
      </div>
      </div>
      </SfState>
    </div>

    <!-- ══════════ 倉庫 › 物品庫存 ══════════ -->
    <!-- 有展開工具時隱藏列表（工具一次只開一個，見 exclusiveDrawers） -->
    <div v-show="!isGuest && activePane === 'warehouse' && !warehouseDrawerOpen" role="tabpanel"
         id="panel-warehouse" :aria-labelledby="'tab-warehouse'">
      <SfState :skeleton="6" :loading="loadingInventory" :empty="!filteredInventory.length"
        :empty-text="myInventory.length ? '沒有符合篩選條件的物品。' : '目前沒有登記任何物品。'">
      <SortSelect v-if="isPhone" class="mb-2" :sort="inventorySort" :options="INVENTORY_SORT_OPTIONS" />
      <div class="card scifi-card">
      <div class="card-body p-0">
      <div style="overflow-x: auto">
      <!-- sf-stack：手機上每一列變成一張卡片（td 的 data-label 是卡片裡的欄位名稱） -->
      <table class="table table-hover align-middle mb-0 sf-stack">
        <thead class="table-light">
          <tr>
            <SortTh :sort="inventorySort" field="item" class="ps-3">物品</SortTh>
            <SortTh :sort="inventorySort" field="location">地點</SortTh>
            <SortTh :sort="inventorySort" field="quantity" class="text-end">數量</SortTh>
            <th class="pe-3"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in inventorySort.sorted.value" :key="row.item_id + row.location + (row.container || '')">
            <td class="ps-3 sf-stack__title">
              <span class="fw-semibold">{{ row.item_name_zh || row.item_name }}</span>
              <span v-if="row.item_name_zh" class="sf-name__en">{{ row.item_name }}</span>
              <div v-if="stockFilter.dismantle.length" class="small text-muted">
                拆解回收：{{ dismantleHits(dismantleMap[row.item_id], stockFilter.dismantle).join('、') || '—' }}
              </div>
            </td>
            <td data-label="地點">{{ locLabel(row.location) }}<span v-if="row.container" class="text-muted"> / {{ row.container }}</span></td>
            <td class="text-end" data-label="數量">{{ row.quantity }}</td>
            <td class="text-end pe-3 sf-stack__actions">
              <button type="button" class="btn btn-sm btn-info" @click="stockWizardRef?.openAdjust(row)">異動</button>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      </div>
      </div>
      </SfState>
    </div>

    <!-- ══════════ 藍圖 › 工具列（同倉庫：開關＋重新整理放最上面）══════════ -->
    <div v-show="!isGuest && activePane === 'blueprints'" class="sf-toolbar">
      <button aria-label="登記藍圖資料" aria-haspopup="dialog" class="btn btn-sm btn-success" @click="bpDataOpen = true">
        <i class="bi bi-journal-text me-1"></i><span class="sf-btn-text">登記藍圖資料</span>
      </button>
      <button class="btn btn-sm btn-primary" @click="loadBlueprints" aria-label="重新整理"><i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span></button>
    </div>
    <!-- 藍圖 › 共用搜尋：同一組名稱／類型／需任務解鎖同時篩「我的藍圖」「登記藍圖資料」；
         展開登記藍圖資料時多一個「只顯示未登記」（預設勾選）。
         預設可用的藍圖視同已登記，兩邊都不列（不需要勾選）。
         名稱打字就即時篩（子字串），同時跳出主檔的候選，點一個就代入名稱 -->
    <Teleport defer :to="bpCardTarget || '#bp-modal-filters'" :disabled="!bpCardTarget">
    <div v-show="(!isGuest && activePane === 'blueprints') || itemsBpActive" class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <div class="row g-2 g-md-3 align-items-start">
          <div class="col col-md-5">
            <label class="form-label small fw-semibold mb-1" for="bp-filter-q">藍圖名稱</label>
            <AutocompleteField id="bp-filter-q" v-model="bpFilterQuery" :search="q => searchBlueprintNames(playerAuth.playerFetch, q)"
              :get-label="nameLabel" :get-meta="blueprintNameMeta"
              aria-label="藍圖名稱" placeholder="輸入藍圖名稱（中英文皆可）" :min-chars="1" />
          </div>
          <!-- 手機：類型與勾選收進「篩選」底部面板 -->
          <SfFilterSheet :count="bpSheetCount" @clear="clearBpFilter">
            <div class="col-12 col-md-4">
              <label class="form-label small fw-semibold mb-1" for="bp-filter-type">類型</label>
              <MultiSelectFilter id="bp-filter-type" v-model="myBpTypes" :options="blueprintTypeOptions"
                label="類型" placeholder="全部" block searchable />
            </div>
            <div class="col-12 col-md-3">
              <span id="bp-filter-more-l" class="form-label small fw-semibold mb-1 d-block">條件</span>
              <div class="sf-pills sf-pills--field" role="group" aria-labelledby="bp-filter-more-l">
                <SfToggle v-model="bpHasMissionsOnly">只看需任務解鎖</SfToggle>
                <SfToggle v-if="bpDataOpen" v-model="bpUnregisteredOnly">只顯示未登記</SfToggle>
                <SfToggle v-else-if="itemsBpUnregShown" v-model="itemsBpUnregisteredOnly">只顯示未登記</SfToggle>
              </div>
            </div>
          </SfFilterSheet>
        </div>
        <div v-if="(bpFilterActive && activePane === 'blueprints') || (bpFilterActive && !isPhone)" class="d-flex flex-wrap align-items-center gap-2 mt-2">
          <span v-if="bpFilterActive && activePane === 'blueprints'" class="small text-muted">我的藍圖 符合 {{ filteredBlueprints.length }} / {{ visibleBlueprints.length }} 張</span>
          <button v-if="bpFilterActive && !isPhone" type="button" class="btn btn-sm btn-warning ms-auto" @click="clearBpFilter">清除篩選</button>
        </div>
      </div>
    </div>
    </Teleport>

    <!-- ══════════ 藍圖（自己的名冊，可增刪） ══════════ -->
    <div v-show="!isGuest && activePane === 'blueprints'" role="tabpanel"
         id="panel-blueprints" :aria-labelledby="'tab-blueprints'">
      <Transition name="alert-slide">
        <div v-if="blueprintError" class="alert alert-danger py-2">{{ blueprintError }}</div>
      </Transition>
      <Transition name="alert-slide">
      </Transition>

      <!-- 列表外觀：卡片＋一般字級的 hover 表格；手機上每列變卡片（sf-stack） -->
      <SfState :skeleton="6" :loading="loadingBlueprints" :empty="!filteredBlueprints.length"
        :empty-text="visibleBlueprints.length ? '沒有符合篩選條件的藍圖。' : '目前沒有登記任何藍圖。'">
      <SortSelect v-if="isPhone" class="mb-2" :sort="myBpSort" :options="MY_BP_SORT_OPTIONS" />
      <div class="card scifi-card">
      <div class="card-body p-0">
      <div style="overflow-x: auto">
      <table class="table table-hover align-middle mb-0 sf-stack">
        <thead class="table-light">
          <tr>
            <SortTh :sort="myBpSort" field="name" class="ps-3">名稱</SortTh>
            <SortTh :sort="myBpSort" field="type">類型</SortTh>
            <SortTh :sort="myBpSort" field="craft_time" class="d-none d-lg-table-cell">製作時間</SortTh>
            <SortTh :sort="myBpSort" field="ingredients">材料</SortTh>
            <SortTh :sort="myBpSort" field="notes" class="sf-wrap d-none d-md-table-cell">備註</SortTh>
            <th class="pe-3"></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="bp in myBpSort.sorted.value" :key="bp._id">
          <tr>
            <td class="ps-3 sf-stack__title">
              <button v-if="bp.blueprint_uuid && bp.master?.mission_count" type="button" class="btn btn-sm btn-info px-2 text-start fw-semibold"
                @click="openBpMissions({ uuid: bp.blueprint_uuid, name: bp.name, name_zh: bp.master.name_zh, output_type: bp.master.output_type })">
                {{ bp.master?.name_zh || bp.name }}
              </button>
              <span v-else class="fw-semibold">{{ bp.master?.name_zh || bp.name }}</span>
              <i v-if="!bp.blueprint_uuid" class="bi bi-pencil text-muted ms-1"
                 title="自由輸入，沒有對應到遊戲配方"></i>
              <span v-if="bp.master?.name_zh" class="sf-name__en">{{ bp.name }}</span>
              <!-- 手機藏了備註欄，改顯示在名稱下面 -->
              <div v-if="bp.notes" class="small text-muted d-md-none">{{ bp.notes }}</div>
            </td>
            <td data-label="類型">{{ bp.master?.output_type ? blueprintTypeLabel(bp.master.output_type) : (bp.master?.output_type_label || '—') }}</td>
            <td class="d-none d-lg-table-cell" data-label="製作時間">{{ bp.master?.craft_time_label || '—' }}</td>
            <td data-label="材料">
              <button v-if="bp.blueprint_uuid" class="btn btn-sm btn-info"
                @click="showRecipe(bp)">{{ bp.master?.ingredient_count ?? '?' }} 種</button>
              <span v-else class="text-muted">—</span>
            </td>
            <td class="text-muted sf-wrap d-none d-md-table-cell">{{ bp.notes || '—' }}</td>
            <td class="text-end text-nowrap pe-3 sf-stack__actions">
              <button v-if="bp.blueprint_uuid" class="btn btn-sm btn-info me-2"
                @click="bpQualityRef?.open({ uuid: bp.blueprint_uuid, name: bp.master?.name_zh || bp.name })">
                <i class="bi bi-sliders me-1"></i>品質試算
              </button>
              <!-- 刪除先確認（同一格換成「確定刪除？ 刪除／取消」），送出中停用 -->
              <template v-if="confirmDeleteKey === `bp:${bp._id}`">
                <span class="me-2">確定刪除？</span>
                <button class="btn btn-sm btn-danger me-2" :disabled="deletingKey === `bp:${bp._id}`"
                  :aria-label="`確定刪除 ${bp.master?.name_zh || bp.name}`" @click="removeBlueprint(bp)">
                  <span v-if="deletingKey === `bp:${bp._id}`" class="spinner-border spinner-border-sm me-1"></span>刪除
                </button>
                <button class="btn btn-sm btn-secondary" :disabled="deletingKey === `bp:${bp._id}`" @click="confirmDeleteKey = ''">取消</button>
              </template>
              <button v-else class="btn btn-sm btn-danger" @click="confirmDeleteKey = `bp:${bp._id}`">刪除</button>
            </td>
          </tr>
          <tr v-if="recipeFor === bp._id" class="sf-stack__detail">
            <!-- colspan 要跟 thead 的欄數一致（移除「狀態」欄後是 6） -->
            <td colspan="6">
              <div class="sf-sheet__head sf-stack__sheet-head">
                <h3 class="sf-sheet__title">材料 · {{ bp.master?.name_zh || bp.name }}</h3>
                <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="recipeFor = null"><i class="bi bi-x-lg"></i></button>
              </div>
              <!-- 材料試算：輸入要做幾個，列出每種材料需要多少（附 sc-datahub 對應頁面） -->
              <BlueprintCalculator :fetcher="playerAuth.playerFetch"
                :blueprint="{ _id: bp.blueprint_uuid, name: bp.name, name_zh: bp.master?.name_zh }"
                card-class="card scifi-card" />
            </td>
          </tr>
          </template>
        </tbody>
      </table>
      </div>
      </div>
      </div>
      </SfState>
    </div>

    <!-- ══════════ 任務（唯讀任務資料庫；藍圖欄標出自己已登記幾張，見 components/MissionBrowser.vue）══════════ -->
    <!-- 任務 › 共用搜尋：名稱即時篩；類型／勢力／星系／合法性／條件手機收進「篩選」面板。
         排版：第一列名稱＋類型＋勢力（下拉，選項多），第二列星系／合法性／條件（選項少，直接列出來） -->
    <div v-show="activePane === 'missions'" class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <div class="row g-2 g-md-3 align-items-start">
          <div class="col col-md-6">
            <label class="form-label small fw-semibold mb-1" for="ms-filter-q">任務名稱</label>
            <input id="ms-filter-q" v-model="msFilter.q" type="search" class="form-control form-control-sm"
              placeholder="輸入任務名稱（中英文皆可）" autocomplete="off">
          </div>
          <SfFilterSheet :count="msSheetCount" @clear="clearMsFilter">
            <div class="col-6 col-md-3">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-scope">類型</label>
              <MultiSelectFilter id="ms-filter-scope" v-model="msFilter.scopes" :options="msScopeOptions"
                label="類型" placeholder="全部" block searchable />
            </div>
            <div class="col-6 col-md-3">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-faction">勢力</label>
              <MultiSelectFilter id="ms-filter-faction" v-model="msFilter.factions" :options="msFactionOptions"
                label="勢力" placeholder="全部" block searchable />
            </div>
            <div class="col-12 col-md-6">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-system">星系</label>
              <MultiSelectFilter id="ms-filter-system" v-model="msFilter.systems" :options="msSystemOptions"
                label="星系" placeholder="全部" block />
            </div>
            <div class="col-12 col-md-3">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-legal">合法性</label>
              <MultiSelectFilter id="ms-filter-legal" v-model="msFilter.legality" :options="MS_LEGALITY_OPTIONS"
                label="合法性" placeholder="全部" block />
            </div>
            <!-- 聲望：完成後給的聲望種類、得到的聲望數量、聲望門檻（接任務要到哪個階級；「沒有門檻」＝誰都能接） -->
            <div class="col-6 col-md-3">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-repscope">聲望種類</label>
              <MultiSelectFilter id="ms-filter-repscope" v-model="msFilter.repScopes" :options="msRepScopeOptions"
                label="聲望種類" placeholder="全部" block searchable />
            </div>
            <div class="col-6 col-md-3">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-standing">聲望門檻</label>
              <MultiSelectFilter id="ms-filter-standing" v-model="msFilter.standings" :options="msStandingOptions"
                label="聲望門檻" placeholder="全部" block searchable />
            </div>
            <div class="col-12 col-md-6">
              <label class="form-label small fw-semibold mb-1" for="ms-filter-rep">得到的聲望</label>
              <SfRangeFilter id="ms-filter-rep" v-model="msFilter.rep" :max="msRepMax" :presets="MS_REP_PRESETS" label="得到的聲望" />
            </div>
            <div class="col-12 col-md-3">
              <span id="ms-filter-more-l" class="form-label small fw-semibold mb-1 d-block">條件</span>
              <div class="sf-pills sf-pills--field" role="group" aria-labelledby="ms-filter-more-l">
                <SfToggle v-model="msFilter.hasBlueprints">只看有藍圖</SfToggle>
                <SfToggle v-model="msFilter.hasReward">只看固定報酬</SfToggle>
              </div>
            </div>
          </SfFilterSheet>
        </div>
        <div v-if="msFilterActive && !isPhone" class="d-flex mt-2">
          <button type="button" class="btn btn-sm btn-warning ms-auto" @click="clearMsFilter">清除篩選</button>
        </div>
      </div>
    </div>
    <div v-show="activePane === 'missions'" role="tabpanel" id="panel-missions" :aria-labelledby="'tab-missions'">
      <MissionBrowser v-if="paneOnce('missions')" url-prefix="dm_" :fetcher="playerAuth.playerFetch" :active="activePane === 'missions'"
        :filters="msFilter" :registered-uuids="isGuest ? null : myBlueprintUuids" :can-register="!isGuest"
        @registered="onBulkRegistered" @faction="openFactionRep" />
    </div>

    <!-- ══════════ 艦隊（我的艦隊＋登記船艦資料／JSON 匯入） ══════════ -->
    <div v-show="!isGuest && activePane === 'fleet'" role="tabpanel" id="panel-fleet" :aria-labelledby="'tab-fleet'" class="sf-split">
      <Transition name="alert-slide">
      </Transition>

      <!-- 工具列（同倉庫：開關＋重新整理放最上面） -->
      <div class="sf-toolbar">
        <button aria-label="登記船艦資料" aria-haspopup="dialog" class="btn btn-sm btn-success" @click="fleetDataOpen = true">
          <i class="bi bi-info-circle me-1"></i><span class="sf-btn-text">登記船艦資料</span>
        </button>
        <button aria-label="JSON 匯入" aria-haspopup="dialog" class="btn btn-sm btn-success" @click="fleetImportOpen = true">
          <i class="bi bi-filetype-json me-1"></i><span class="sf-btn-text">JSON 匯入</span>
        </button>
        <button class="btn btn-sm btn-primary" @click="loadFleet" aria-label="重新整理"><i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span></button>
      </div>

      <!-- 共用搜尋：同一組條件同時篩「我的艦隊」跟「登記船艦資料」（開視窗時用 Teleport 移進視窗） -->
      <Teleport defer :to="fleetCardTarget || '#fleet-modal-filters'" :disabled="!fleetCardTarget">
      <div class="card scifi-card sf-search mb-3">
        <div class="card-body py-3">
          <!-- 排版：第一列名稱＋類型＋取得方式（或概念船），第二列尺寸／廠商／角色，第三列價格、貨物量兩個框並排 -->
          <div class="row g-2 g-md-3 align-items-start fleet-search">
            <div class="col col-lg-5">
              <label class="form-label small mb-1" for="myfleet-q">名稱關鍵字</label>
              <input id="myfleet-q" v-model="myFleetQuery" type="search" class="form-control form-control-sm"
                placeholder="搜尋船艦名稱（中英文皆可）" autocomplete="off">
            </div>
            <!-- 手機：名稱以外的條件收進「篩選」底部面板 -->
            <SfFilterSheet :count="fleetSheetCount" @clear="clearMyFleetFilters">
              <div class="col-12 col-md-6 col-lg-3">
                <label class="form-label small mb-1" for="myfleet-type">類型</label>
                <MultiSelectFilter id="myfleet-type" v-model="myFleetTypes" :options="myFleetTypeOptions"
                  label="類型" placeholder="全部" block />
              </div>
              <!-- 取得方式只篩我的艦隊；「資料庫 › 艦船」這一格換成「只顯示概念船」 -->
              <div v-if="!itemsVehActive" class="col-12 col-md-6 col-lg-4">
                <label class="form-label small mb-1" for="myfleet-acquire">取得方式</label>
                <MultiSelectFilter id="myfleet-acquire" v-model="myFleetAcquire" :options="VEHICLE_ACQUIRE_OPTIONS"
                  label="取得方式" placeholder="全部" block />
              </div>
              <!-- 只列 RSI 商店的概念／製作中船（遊戲內數值的條件對它們不套） -->
              <div v-else class="col-12 col-md-6 col-lg-4">
                <span class="form-label small mb-1 d-none d-md-block" aria-hidden="true">&nbsp;</span>
                <div class="sf-pills sf-pills--field">
                  <SfToggle v-model="myFleetConceptOnly">只顯示概念船</SfToggle>
                </div>
              </div>
              <div class="col-12 col-md-4">
                <label class="form-label small mb-1" for="myfleet-size">尺寸</label>
                <MultiSelectFilter id="myfleet-size" v-model="myFleetSizes" :options="myFleetSizeOptions"
                  label="尺寸" placeholder="全部" block />
              </div>
              <div class="col-6 col-md-4">
                <label class="form-label small mb-1" for="myfleet-mfr">廠商</label>
                <MultiSelectFilter id="myfleet-mfr" v-model="myFleetMfrs" :options="myFleetMfrOptions"
                  label="廠商" placeholder="全部" block searchable />
              </div>
              <div class="col-6 col-md-4">
                <label class="form-label small mb-1" for="myfleet-role">角色</label>
                <MultiSelectFilter id="myfleet-role" v-model="myFleetRoles" :options="myFleetRoleOptions"
                  label="角色" placeholder="全部" block searchable />
              </div>
              <!-- 價格：選哪幾種貨幣就出現哪幾條範圍（拉條＋輸入框＋級距，components/SfRangeFilter.vue），條件之間 AND -->
              <div class="col-12 col-md-6 align-self-start">
                <div class="fleet-box">
                  <div class="fleet-box__head">
                    <span id="myfleet-price-l" class="fleet-box__title">價格</span>
                    <MultiSelectFilter id="myfleet-price" v-model="myFleetRange.priceOn" :options="PRICE_CURRENCY_OPTIONS"
                      label="價格貨幣" block />
                  </div>
                  <div v-for="c in PRICE_CURRENCIES.filter(x => myFleetRange.priceOn.includes(x.key))" :key="c.key" class="fleet-range">
                    <span class="fleet-range__label">{{ c.label }}</span>
                    <SfRangeFilter v-model="myFleetRange.price[c.key]" :max="c.max" :presets="c.presets" :unit="c.unit"
                      :label="`${c.label}價格`" />
                  </div>
                </div>
              </div>
              <div class="col-12 col-md-6 align-self-start">
                <div class="fleet-box">
                  <div class="fleet-box__head">
                    <label class="fleet-box__title mb-0" for="myfleet-scu">貨物量</label>
                  </div>
                  <SfRangeFilter id="myfleet-scu" v-model="myFleetRange.scu" :max="SCU_RANGE.max" :presets="SCU_RANGE.presets"
                    unit="SCU" label="貨物量" />
                </div>
              </div>
            </SfFilterSheet>
          </div>
          <div v-if="fleet.length || myFleetHasFilter" class="d-flex flex-wrap align-items-center gap-2 mt-2">
            <span v-if="fleet.length && !itemsVehActive" class="small text-muted">
              <template v-if="myFleetHasFilter">符合 {{ filteredFleet.length }} 款、{{ filteredFleetShipCount }} 艘、{{ scuLabel(fleetScuOf(filteredFleet)) }} · </template>
              共 {{ fleet.length }} 款、{{ fleetShipCount }} 艘、載貨 {{ scuLabel(fleetScuOf(fleet)) }}
            </span>
            <button v-if="myFleetHasFilter && !isPhone" type="button" class="btn btn-sm btn-warning ms-auto" @click="clearMyFleetFilters">清除篩選</button>
          </div>
        </div>
      </div>

      </Teleport>

      <div>
      <div v-if="loadingFleet" class="text-muted small">載入中…</div>
      <div v-else-if="fleetLoaded && !fleet.length" class="text-muted small">還沒有登記任何船／載具。</div>
      <div v-else-if="fleet.length && !filteredFleet.length" class="text-muted small">沒有符合篩選條件的船／載具。</div>
      <!-- 列表外觀跟倉庫、藍圖一致：卡片＋hover 表格＋表頭排序；「詳細」展開船艦資訊、數量與每一艘的識別名稱／配件網址 -->
      <template v-else-if="fleet.length">
      <SortSelect v-if="isPhone" class="mb-2" :sort="myFleetSort" :options="MY_FLEET_SORT_OPTIONS" />
      <div class="card scifi-card">
      <div class="card-body p-0">
      <div style="overflow-x: auto">
      <table class="table table-hover align-middle mb-0 sf-stack">
        <thead class="table-light">
          <tr>
            <SortTh :sort="myFleetSort" field="name" class="ps-3">船艦</SortTh>
            <SortTh :sort="myFleetSort" field="type" class="d-none d-md-table-cell">類型</SortTh>
            <SortTh :sort="myFleetSort" field="size" class="d-none d-lg-table-cell">尺寸</SortTh>
            <SortTh :sort="myFleetSort" field="manufacturer" class="d-none d-lg-table-cell">廠商</SortTh>
            <SortTh :sort="myFleetSort" field="role" class="d-none d-lg-table-cell">角色</SortTh>
            <SortTh :sort="myFleetSort" field="cargo" class="text-end">載貨</SortTh>
            <SortTh :sort="myFleetSort" field="usd" class="text-end">美金</SortTh>
            <SortTh :sort="myFleetSort" field="auec" class="text-end">遊戲幣</SortTh>
            <SortTh :sort="myFleetSort" field="rent" class="text-end d-none d-xl-table-cell">租用</SortTh>
            <SortTh :sort="myFleetSort" field="ratio" class="text-end d-none d-xxl-table-cell">aUEC／美金</SortTh>
            <SortTh :sort="myFleetSort" field="quantity" class="text-end">數量</SortTh>
            <th class="pe-3"></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="row in myFleetSort.sorted.value" :key="row._id">
          <tr>
            <td class="ps-3 sf-stack__title">
              <div class="myfleet-title">
              <ShipImage :image="row.vehicle?.image" size="thumb" :alt="row.vehicle?.name_zh || row.name" class="myfleet-thumb" />
              <div class="myfleet-title__text">
              <span class="fw-semibold">{{ row.vehicle?.name_zh || row.name }}</span>
              <span v-if="row.vehicle?.system_note" class="sf-tree-chip ms-1" title="系統說明：同名變體的區別">{{ row.vehicle.system_note }}</span>
              <span v-if="row.vehicle && row.vehicle.is_current === false"
                class="sf-tree-chip ms-1" title="目前遊戲版本的資料裡已經沒有這款">已下架</span>
              <span v-if="row.vehicle?.name_zh" class="sf-name__en">{{ row.name }}</span>
              <!-- 配件網址直接列在船名下面（好幾艘時按鈕前面標是哪一艘） -->
              <VehicleLoadoutLinks v-for="u in fleetUnitLoadouts(row)" :key="u.n" :links="u.links" :prefix="u.prefix"
                button-class="btn-loadout" hide-label />
              </div>
              </div>
            </td>
            <!-- 手機／平板藏次要欄位（「詳細」裡都看得到）；尺寸 ≥992、租用 ≥1200、aUEC／美金 ≥1400 才顯示，平板與一般筆電不用橫向捲 -->
            <td class="d-none d-md-table-cell" data-label="類型">{{ vehicleTypeLabel(row.vehicle?.vehicle_type) || '—' }}</td>
            <td class="d-none d-lg-table-cell" data-label="尺寸">{{ vehicleSizeLabel(row.vehicle?.size_class) || '—' }}</td>
            <td class="d-none d-lg-table-cell" data-label="廠商"><MfrTag :name="row.vehicle?.manufacturer_name" :code="row.vehicle?.manufacturer_code" /></td>
            <td class="d-none d-lg-table-cell" data-label="角色">{{ vehicleRoleLabel(row.vehicle?.role, row.vehicle?.role_zh) || '—' }}</td>
            <td class="text-end text-nowrap" data-label="載貨">{{ scuLabel(row.vehicle?.cargo_capacity_scu) }}</td>
            <td class="text-end text-nowrap" data-label="美金">{{ fmtUsd(row.vehicle?.msrp) }}</td>
            <td class="text-end text-nowrap" data-label="遊戲幣">{{ fmtAuec(row.vehicle?.uex_price?.buy_min) }}</td>
            <td class="text-end text-nowrap d-none d-xl-table-cell" data-label="租用">{{ fmtAuec(row.vehicle?.uex_price?.rent_min) }}</td>
            <td class="text-end text-nowrap d-none d-xxl-table-cell" data-label="aUEC／美金">{{ fmtAuecPerUsd(auecPerUsd(row.vehicle)) }}</td>
            <td class="text-end" data-label="數量">{{ row.quantity }}</td>
            <td class="text-end text-nowrap pe-3 sf-stack__actions">
              <!-- 有貨物網格資料的船：跳出視窗看 3D 貨艙網格 -->
              <CargoGridButton :fetcher="playerAuth.playerFetch" :vehicle-uuid="row.vehicle_uuid"
                :name="row.vehicle?.name_zh || row.name" button-class="me-2" />
              <button type="button" class="btn btn-sm btn-info me-2"
                :aria-label="`編輯 ${row.vehicle?.name_zh || row.name}`" @click="openFleetEdit(row)">
                <i class="bi bi-pencil-square me-1"></i>編輯
              </button>
              <button type="button" class="btn btn-sm btn-info me-2"
                :aria-expanded="openMyFleet.has(row._id) ? 'true' : 'false'" @click="toggleMyFleet(row._id)">
                <i class="bi me-1" :class="openMyFleet.has(row._id) ? 'bi-chevron-up' : 'bi-chevron-down'"></i>詳細
              </button>
              <template v-if="confirmDeleteKey === `fleet:${row._id}`">
                <span class="me-2">確定刪除全部 {{ row.quantity }} 艘？</span>
                <button type="button" class="btn btn-sm btn-danger me-2" :disabled="deletingKey === `fleet:${row._id}`"
                  :aria-label="`確定刪除 ${row.vehicle?.name_zh || row.name}（全部 ${row.quantity} 艘）`" @click="removeFleet(row)">
                  <span v-if="deletingKey === `fleet:${row._id}`" class="spinner-border spinner-border-sm me-1"></span>刪除
                </button>
                <button type="button" class="btn btn-sm btn-secondary" :disabled="deletingKey === `fleet:${row._id}`"
                  @click="confirmDeleteKey = ''">取消</button>
              </template>
              <button v-else type="button" class="btn btn-sm btn-danger"
                :aria-label="`刪除 ${row.vehicle?.name_zh || row.name}（全部 ${row.quantity} 艘）`"
                @click="confirmDeleteKey = `fleet:${row._id}`">刪除</button>
            </td>
          </tr>
          <tr v-if="openMyFleet.has(row._id)" class="sf-stack__detail">
            <!-- colspan 要跟 thead 的欄數一致（12）；手機上這一列變成底部面板。數量、識別名稱、配件網址改在「編輯」視窗 -->
            <td colspan="12" class="myfleet-detail">
                <div class="sf-sheet__head sf-stack__sheet-head">
                  <h3 class="sf-sheet__title">{{ row.vehicle?.name_zh || row.name }}</h3>
                  <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="toggleMyFleet(row._id)"><i class="bi bi-x-lg"></i></button>
                </div>
                <!-- 大圖（附版權與官方頁面，src/ship_images.py） -->
                <ShipImage v-if="row.vehicle?.image" :image="row.vehicle.image" size="medium" :alt="row.vehicle?.name_zh || row.name"
                  credit class="myfleet-img" />
                <!-- 船艦資訊：欄位名稱＋值的格子，比一長串「·」好讀 -->
                <div class="myfleet-info">
                  <div v-for="f in fleetInfoFields(row.vehicle)" :key="f.label" class="myfleet-info__item">
                    <span class="myfleet-info__label">{{ f.label }}</span>
                    <span class="myfleet-info__value">{{ f.value }}</span>
                  </div>
                </div>
                <div v-if="row.vehicle?.note" class="sf-tree-info vehicle-note">{{ row.vehicle.note }}</div>
                <!-- 解包船體數值（跟資料庫 › 艦船的詳細同一個元件） -->
                <VehicleStatsPanel v-if="row.vehicle_uuid" :vehicle-uuid="row.vehicle_uuid" :fetcher="playerAuth.playerFetch" />
            </td>
          </tr>
          </template>
        </tbody>
      </table>
      </div>
      </div>
      </div>
      </template>
      </div>
    </div>

    <!-- ══════════ 礦物參考查詢 ══════════ -->

    <!-- ══════════ 航線規劃／合約分配（見 components/RoutePlanner.vue、ContractPlanner.vue、src/models/nav.py、haul.py）══════════ -->
    <div v-if="tabOnce('route')" v-show="activeTab === 'route' && activeSub === 'plan'" role="tabpanel" id="panel-route-plan"
      aria-labelledby="subtab-route-plan">
      <RoutePlanner :fetcher="playerAuth.playerFetch" :active="activeTab === 'route' && activeSub === 'plan'"
        :fleet-uuids="fleetVehicleUuids" card-class="card scifi-card" />
    </div>
    <div v-if="tabOnce('route')" v-show="activeTab === 'route' && activeSub === 'contracts'" role="tabpanel" id="panel-route-contracts"
      aria-labelledby="subtab-route-contracts">
      <ContractPlanner :fetcher="playerAuth.playerFetch" :active="activeTab === 'route' && activeSub === 'contracts'"
        :fleet-uuids="fleetVehicleUuids" card-class="card scifi-card" />
    </div>

    <!-- ══════════ 工具箱（原本各自是主分頁，見 utils/playerTabs.js 的 toolbox）══════════ -->
    <!-- 工具箱 › 礦物回波（元件跟後台「礦物參考查詢」頁共用，差別只在帶進去的身分） -->
    <div v-if="paneOnce('mining')" v-show="activePane === 'mining'" role="tabpanel" id="panel-toolbox-mining" aria-labelledby="subtab-toolbox-mining">
      <MiningLookup :fetcher="playerAuth.playerFetch" :active="activePane === 'mining'"
        card-class="card scifi-card" />
    </div>

    <!-- 工具箱 › 配裝模擬（見 components/LoadoutSimulator.vue、utils/loadoutCalc.js、src/models/loadout.py） -->
    <div v-if="paneOnce('loadout')" v-show="activePane === 'loadout'" role="tabpanel" id="panel-toolbox-loadout" aria-labelledby="subtab-toolbox-loadout">
      <LoadoutSimulator :fetcher="playerAuth.playerFetch" :active="activePane === 'loadout'"
        :fleet-uuids="fleetVehicleUuids" :fleet="fleet" :member="!isGuest" card-class="card scifi-card" @fleet-changed="loadFleet" />
    </div>

    <!-- 工具箱 › 戰術小隊：分配表（小隊 → 艦船 → 人員，可分享唯讀連結；見 components/SquadBoards.vue、src/models/squad.py）。會員功能 -->
    <div v-if="!isGuest && paneOnce('squads')" v-show="activePane === 'squads'" role="tabpanel" id="panel-toolbox-squads"
      aria-labelledby="subtab-toolbox-squads">
      <SquadBoards :fetcher="playerAuth.playerFetch" :active="activePane === 'squads'"
        :fleet-uuids="fleetVehicleUuids" :me="playerAuth.starCitizenId" card-class="card scifi-card" />
    </div>

    <!-- 工具箱 › 貨艙網格（見 components/CargoLoader.vue） -->
    <div v-if="paneOnce('cargo')" v-show="activePane === 'cargo'" role="tabpanel" id="panel-toolbox-cargo" aria-labelledby="subtab-toolbox-cargo">
      <CargoLoader :fetcher="playerAuth.playerFetch" :active="activePane === 'cargo'"
        :fleet-uuids="fleetVehicleUuids" card-class="card scifi-card" />
    </div>

    <!-- 工具箱 › 貨櫃試算（總量拆成哪幾種貨櫃、各幾個；純前端，見 components/CrateCalculator.vue） -->
    <div v-if="paneOnce('crates')" v-show="activePane === 'crates'" role="tabpanel" id="panel-toolbox-crates" aria-labelledby="subtab-toolbox-crates">
      <CrateCalculator card-class="card scifi-card" />
    </div>

    <!-- 工具箱 › 酬勞分配（總金額依人數／成數分，扣稅前後；純前端，見 components/PayoutCalculator.vue） -->
    <div v-if="paneOnce('payout')" v-show="activePane === 'payout'" role="tabpanel" id="panel-toolbox-payout" aria-labelledby="subtab-toolbox-payout">
      <PayoutCalculator card-class="card scifi-card" />
    </div>

    <!-- 工具箱 › LOG 解析（Game.log 在瀏覽器裡解析，不上傳；見 components/GameLogReader.vue） -->
    <div v-if="paneOnce('gamelog')" v-show="activePane === 'gamelog'" role="tabpanel" id="panel-toolbox-gamelog" aria-labelledby="subtab-toolbox-gamelog">
      <GameLogReader card-class="card scifi-card" :player-name="playerAuth.starCitizenId" />
    </div>

    <!-- 工具箱 › 中文轉碼（遊戲聊天用的 中文 ↔ @代碼，見 components/ChatCodeTranslator.vue） -->
    <div v-if="paneOnce('chatcode')" v-show="activePane === 'chatcode'" role="tabpanel" id="panel-toolbox-chatcode" aria-labelledby="subtab-toolbox-chatcode">
      <ChatCodeTranslator :fetcher="playerAuth.playerFetch" :active="activePane === 'chatcode'"
        card-class="card scifi-card" />
    </div>

    <!-- ══════════ 新聞（後台或外部程式寫入，不登入也能看；見 components/NewsBoard.vue） ══════════ -->
    <div v-if="tabOnce('news')" v-show="activeTab === 'news'" role="tabpanel" id="panel-news" aria-labelledby="tab-news">
      <NewsBoard :fetcher="playerAuth.playerFetch" :active="activeTab === 'news'" card-class="card scifi-card" />
    </div>

    <!-- ══════════ 工具網站（後台維護的外部連結） ══════════ -->
    <div v-if="tabOnce('tools')" v-show="activeTab === 'tools'" role="tabpanel" id="panel-tools" :aria-labelledby="'tab-tools'">
      <ToolLinksBoard :fetcher="playerAuth.playerFetch" :active="activeTab === 'tools'" />
    </div>
  </div>

  <!-- 玩家登入／註冊（右上角按鈕；舊網址 /player/login、/player/register 導過來時帶 ?login=1／?register=1） -->
  <PlayerAuthModal v-if="isGuest" v-model:open="authOpen" v-model:mode="authMode" @done="afterLogin" />

  <!-- 倉庫 › 新增／異動（跳出視窗：地點 → 物品 → 數量） -->
  <StockWizard ref="stockWizardRef" :fetcher="playerAuth.playerFetch" :locations="locations" :loc-label="locLabel"
    :loc-zh="locZh" :home-location="homeLocation" :history="history" :type-options="itemTypeOptions"
    :dismantle-options="dismantleOptions" @done="onStockDone" />
  <BlueprintQualityModal ref="bpQualityRef" :fetcher="playerAuth.playerFetch" />
  <BlueprintMissionsModal ref="bpMissionsRef" :fetcher="playerAuth.playerFetch" :registered-uuids="isGuest ? null : myBlueprintUuids" />

  <!-- ══════════ 手機底部導覽列（上方分頁列在手機上藏起來）：常用的四個＋「更多」 ══════════ -->
  <nav v-if="isPhone" class="sf-bottom-nav" aria-label="主分頁">
    <button v-for="tab in bottomTabs" :key="tab.key" type="button" class="sf-bottom-nav__item"
      :class="{ active: activeTab === tab.key }" :aria-current="activeTab === tab.key ? 'page' : null"
      @click="setTab(tab.key); moreOpen = false">
      <i :class="tab.icon"></i>{{ tab.short || tab.label }}
    </button>
    <button type="button" class="sf-bottom-nav__item" :class="{ active: moreOpen || moreTabActive }"
      :aria-expanded="moreOpen ? 'true' : 'false'" @click="moreOpen = !moreOpen">
      <i class="bi bi-three-dots"></i>更多
    </button>
  </nav>
  <template v-if="isPhone && moreOpen">
    <div class="sf-sheet-backdrop" @click="moreOpen = false"></div>
    <div ref="moreSheetEl" class="sf-sheet sf-more-list" role="dialog" aria-modal="true" tabindex="-1" aria-label="更多分頁"
      style="bottom: calc(64px + env(safe-area-inset-bottom))">
      <div class="sf-sheet__grip"></div>
      <button v-for="tab in moreTabs" :key="tab.key" type="button" :class="{ active: activeTab === tab.key }"
        @click="setTab(tab.key); moreOpen = false">
        {{ tab.label }}<i class="bi bi-chevron-right"></i>
      </button>
    </div>
  </template>

  <!-- 回到頂部（右下角；往下捲超過一個畫面才出現，手機避開底部導覽列） -->
  <SfBackToTop />
  <SfCommandPalette v-model:open="paletteOpen" :items="paletteItems" @select="goPalette" />
  </div>
</template>

<script setup>
import { toast } from '@/utils/toast'
import { passwordMismatch, passwordTooShort } from '@/utils/fieldCheck'
import { clearMyBlueprints, onBlueprintsChanged, setMyBlueprints } from '@/utils/myBlueprints'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import NewsBoard from '@/components/NewsBoard.vue'
import { useRoute, useRouter } from 'vue-router'
import { usePlayerAuthStore } from '@/stores/playerAuth'
import { PLAYER_HELP_PATH, PLAYER_HOME, safeRedirect } from '@/router'
import PlayerAuthModal from '@/components/PlayerAuthModal.vue'
import { useScifiThemeStore } from '@/stores/scifiTheme'
import ScifiThemePicker from '@/components/ScifiThemePicker.vue'
import InventoryFilterBar from '@/components/InventoryFilterBar.vue'
import SortTh from '@/components/SortTh.vue'
import SortSelect from '@/components/SortSelect.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SfState from '@/components/SfState.vue'
import { useSheet } from '@/composables/useSheet'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { useTableSort } from '@/composables/useTableSort'
import { loadLocationAreas, matchArea } from '@/utils/locationArea'
import BlueprintQualityModal from '@/components/BlueprintQualityModal.vue'
import StockWizard from '@/components/StockWizard.vue'
import SfModal from '@/components/SfModal.vue'
import { itemTypeOption, itemTypeTreeOptions, loadItemTypeZh } from '@/utils/itemType'
import ShipImage from '@/components/ShipImage.vue'
import { DB_URL_PREFIX, boolOff, dbUrlKeysToDrop, flushUrlNow, rangeIn, rangeOut, urlArr, urlBool, urlStr, useUrlSync } from '@/composables/useUrlSync'
import { copyText } from '@/utils/clipboard'
import { REP_PRESETS, keepIn, repFacetFor, repMaxOf, repScopeOptions, standingOptions } from '@/utils/missionRepFilter'
import { auecPerUsd, emptyVehicleRange, fmtAuec, fmtAuecPerUsd, fmtUsd, PRICE_CURRENCIES, SCU_RANGE, vehicleInRanges, vehicleRangeCount, VEHICLE_ACQUIRE_OPTIONS } from '@/utils/uexCommodity'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import SfToggle from '@/components/SfToggle.vue'
import SfBackToTop from '@/components/SfBackToTop.vue'
import SfCommandPalette from '@/components/SfCommandPalette.vue'
import ColumnPicker from '@/components/ColumnPicker.vue'
import MfrTag from '@/components/MfrTag.vue'
import { LEGACY_TABS, PLAYER_TABS, SEARCH_URL_KEYS, isTabClosed, normalizeHiddenTabs, normalizeTabAccess, normalizeTabKeys, openSubTabs, orderTabs } from '@/utils/playerTabs'
// 戰術小隊：多數人不會打開，拆成另一個檔案，用到才下載
// 大元件按需載入（第一次打開那個分頁才下載，見待辦 A6／2-1）；新聞是所有人的首頁，同步載入（待辦 D6）
const SquadBoards = defineAsyncComponent(() => import('@/components/SquadBoards.vue'))
const MineralDatabase = defineAsyncComponent(() => import('@/components/MineralDatabase.vue'))
const RoutePlanner = defineAsyncComponent(() => import('@/components/RoutePlanner.vue'))
const ContractPlanner = defineAsyncComponent(() => import('@/components/ContractPlanner.vue'))
const LoadoutSimulator = defineAsyncComponent(() => import('@/components/LoadoutSimulator.vue'))
const FactionDatabase = defineAsyncComponent(() => import('@/components/FactionDatabase.vue'))
const ShipComponentDatabase = defineAsyncComponent(() => import('@/components/ShipComponentDatabase.vue'))
const ShipPriceDatabase = defineAsyncComponent(() => import('@/components/ShipPriceDatabase.vue'))
const WikeloDatabase = defineAsyncComponent(() => import('@/components/WikeloDatabase.vue'))
const CrateCalculator = defineAsyncComponent(() => import('@/components/CrateCalculator.vue'))
const ToolLinksBoard = defineAsyncComponent(() => import('@/components/ToolLinksBoard.vue'))
// 工具箱的這幾個只在自己的分頁用到：第一次切到才下載、建立（面板用 paneOnce），不放進玩家頁的主 chunk（優化檢查 E1）
const MiningLookup = defineAsyncComponent(() => import('@/components/MiningLookup.vue'))
const CargoLoader = defineAsyncComponent(() => import('@/components/CargoLoader.vue'))
const PayoutCalculator = defineAsyncComponent(() => import('@/components/PayoutCalculator.vue'))
const GameLogReader = defineAsyncComponent(() => import('@/components/GameLogReader.vue'))
const ChatCodeTranslator = defineAsyncComponent(() => import('@/components/ChatCodeTranslator.vue'))
// 資料庫各分頁、查詢持有資訊、登記視窗、勢力聲望視窗、JSON 匯入、藍圖配方試算：同上，第一次用到才下載、建立
// （分頁用 paneOnce／tabOnce，視窗用下面的 *Once；網址條件在元件建立時才讀，進到那個分頁時就會建立，不影響分享連結）
const ItemDataBrowser = defineAsyncComponent(() => import('@/components/ItemDataBrowser.vue'))
const BlueprintMasterBrowser = defineAsyncComponent(() => import('@/components/BlueprintMasterBrowser.vue'))
const VehicleDataBrowser = defineAsyncComponent(() => import('@/components/VehicleDataBrowser.vue'))
const MissionBrowser = defineAsyncComponent(() => import('@/components/MissionBrowser.vue'))
const CommodityBuyFinder = defineAsyncComponent(() => import('@/components/CommodityBuyFinder.vue'))
const FactionReputation = defineAsyncComponent(() => import('@/components/FactionReputation.vue'))
const PlayerHoldersSearch = defineAsyncComponent(() => import('@/components/PlayerHoldersSearch.vue'))
const FleetImport = defineAsyncComponent(() => import('@/components/FleetImport.vue'))
const BlueprintCalculator = defineAsyncComponent(() => import('@/components/BlueprintCalculator.vue'))
import BlueprintMissionsModal from '@/components/BlueprintMissionsModal.vue'
import VehicleLoadoutLinks from '@/components/VehicleLoadoutLinks.vue'
import VehicleStatsPanel from '@/components/VehicleStatsPanel.vue'
import CargoGridButton from '@/components/CargoGridButton.vue'
import AutocompleteField from '@/components/AutocompleteField.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import { blueprintTypeLabel, blueprintTypeOptions as blueprintTypeOptionsOf } from '@/utils/blueprintOutputType'
import { dismantleHits, materialLabel } from '@/utils/blueprintMaterial'
import { groupRoleOptions, manufacturerLabel, scuLabel, vehicleRoleLabel, vehicleSizeLabel, vehicleTypeLabel } from '@/utils/vehicle'
// 地點中文：跟全站一樣查資料庫的翻譯（utils/translations.js），不在前端放對照表
import { loadKnownLocations, loadStorageLocations, loadTranslations, translate } from '@/utils/translations'
import { nameLabel, searchBlueprintNames } from '@/utils/nameLookup'
import { useMountOnce } from '@/composables/useMountOnce'
import { dateTime as formatTs } from '@/utils/format'

const router     = useRouter()
const playerAuth = usePlayerAuthStore()
// 沒登入（訪客）：只能用遊戲資料與工具分頁，會員功能分頁（utils/playerTabs.js 的 member）顯示登入提示
const isGuest = computed(() => !playerAuth.isLoggedIn)

// 點藍圖名稱看解鎖任務（「我的藍圖」「查詢 › 持有藍圖」共用一個彈窗）
const bpMissionsRef = ref(null)
function openBpMissions(bp) {
  bpMissionsRef.value?.open(bp)
}
const scifiTheme = useScifiThemeStore()

function locZh(en) { return translate('location', en) }
// 中文為主、英文為輔：「中文（English）」，沒有中文就只有英文
function locLabel(en) { const zh = locZh(en); return zh && zh !== en ? `${zh}（${en}）` : en }


// 主分頁。目前都沒有下層分頁（subTabs，保留機制備用），
// 頂層 6 個項目，手機上放不下時分頁列可以左右滑（見 scifi-theme.css 的 .scifi-tabs）。
const tabs = PLAYER_TABS
// 後台設定的分頁順序（/player/me 的 tab_order）
const TAB_ORDER_CACHE = 'sc_player_tab_order'
const tabOrder = ref((() => {
  try {
    const v = JSON.parse(localStorage.getItem(TAB_ORDER_CACHE) || '[]')
    return Array.isArray(v) ? v : []
  } catch {
    return []
  }
})())
// 後台設定的開放狀態（/player/me 的 tab_access：{分頁: hidden（預設不顯示）／closed（不開放）}，沒列到的＝開放）
const TAB_ACCESS_CACHE = 'sc_player_tab_access'
const tabAccess = ref((() => {
  try {
    const v = JSON.parse(localStorage.getItem(TAB_ACCESS_CACHE) || '{}')
    return v && typeof v === 'object' && !Array.isArray(v) ? normalizeTabAccess(v) : {}
  } catch {
    return {}
  }
})())
// 不開放的分頁整個拿掉（分頁列、更多、個人資料的勾選都不出現）
// 下層分頁全部不開放的主分頁也拿掉
// 沒登入：會員功能（我的、查詢持有資訊…）整個藏起來，要用的人按右上角登入
// 「不開放」的判斷跟說明頁共用 utils/playerTabs.js 的 isTabClosed／openSubTabs，這裡只再疊上訪客的 member 過濾
const orderedTabs = computed(() => orderTabs(tabs, tabOrder.value).filter(t => !isTabClosed(tabAccess.value, t.key)
  && !(isGuest.value && t.member)
  && !(t.subTabs?.length && !subTabsOf(t.key).length)))

// 手機／平板（方案見專案文件「星際公民工具-玩家頁手機平板UI方案」）：
// 手機上方分頁列換成底部導覽列，常用四個直接放，其餘收進「更多」
const { isPhone } = useBreakpoint()
const BOTTOM_TAB_KEYS_MEMBER = ['my', 'items', 'toolbox', 'route']
const BOTTOM_TAB_KEYS_GUEST = ['news', 'items', 'route', 'toolbox']
const BOTTOM_TAB_KEYS = computed(() => (isGuest.value ? BOTTOM_TAB_KEYS_GUEST : BOTTOM_TAB_KEYS_MEMBER))
const BOTTOM_COUNT = 4

// ── 顯示的分頁（個人資料可勾選；存在帳號上 hidden_tabs／shown_tabs，這台瀏覽器另存一份避免載入時閃一下）──
// 一般分頁：勾掉的記在 hidden_tabs；後台設成「預設不顯示」的分頁：玩家自己打開的記在 shown_tabs
const tabsCacheKey = () => `sc_player_hidden_tabs:${playerAuth.starCitizenId || ''}`
function readTabsCache() {
  try {
    const v = JSON.parse(localStorage.getItem(tabsCacheKey()) || '[]')
    return Array.isArray(v) ? normalizeHiddenTabs(v) : []
  } catch {
    return []
  }
}
const hiddenTabs = ref(readTabsCache())
const shownCacheKey = () => `sc_player_shown_tabs:${playerAuth.starCitizenId || ''}`
const shownTabs = ref((() => {
  try {
    const v = JSON.parse(localStorage.getItem(shownCacheKey()) || '[]')
    return Array.isArray(v) ? normalizeTabKeys(v.filter(k => typeof k === 'string')) : []
  } catch {
    return []
  }
})())
function applyShownTabs(keys) {
  // 舊分頁（倉庫、藍圖、艦隊、任務）換成「艦長室」「資料庫」
  shownTabs.value = normalizeTabKeys((keys || []).filter(k => typeof k === 'string'))
  try { localStorage.setItem(shownCacheKey(), JSON.stringify(shownTabs.value)) } catch { /* 存不了就算了 */ }
}
/** 這個分頁現在要不要顯示 */
function isTabShown(key) {
  if (tabAccess.value[key] === 'hidden') return shownTabs.value.includes(key)
  return !hiddenTabs.value.includes(key)
}
const savingTabs = ref(false)
const tabsError = ref('')
function applyHiddenTabs(keys) {
  hiddenTabs.value = normalizeHiddenTabs(keys)
  try { localStorage.setItem(tabsCacheKey(), JSON.stringify(hiddenTabs.value)) } catch { /* 存不了就算了 */ }
}
// 被隱藏的分頁如果正好是目前這頁（例如從舊連結進來），還是照常顯示
const visibleTabs = computed(() => orderedTabs.value.filter(t => t.key === activeTab.value || isTabShown(t.key)))
const bottomTabs = computed(() => {
  const shown = visibleTabs.value
  const first = shown.filter(t => BOTTOM_TAB_KEYS.value.includes(t.key))   // 照後台排的順序
  const rest = shown.filter(t => !BOTTOM_TAB_KEYS.value.includes(t.key))
  return [...first, ...rest].slice(0, BOTTOM_COUNT)
})
const moreTabs = computed(() => visibleTabs.value.filter(t => !bottomTabs.value.includes(t)))

async function toggleTab(key, show) {
  const before = { hidden: hiddenTabs.value, shown: shownTabs.value }
  let hidden = before.hidden
  let shown = before.shown
  if (tabAccess.value[key] === 'hidden') shown = show ? [...shown.filter(k => k !== key), key] : shown.filter(k => k !== key)
  else hidden = show ? hidden.filter(k => k !== key) : [...hidden.filter(k => k !== key), key]
  tabsError.value = ''
  applyHiddenTabs(hidden)
  applyShownTabs(shown)
  savingTabs.value = true
  const res = await playerAuth.playerFetch('/player/me/tabs', {
    method: 'PUT', body: JSON.stringify({ hidden_tabs: hidden, shown_tabs: shown }),
  })
  savingTabs.value = false
  const data = res ? await res.json().catch(() => null) : null
  if (!res?.ok || !data?.success) {
    applyHiddenTabs(before.hidden)
    applyShownTabs(before.shown)
    tabsError.value = data?.message || '儲存失敗。'
  }
}

const moreOpen = ref(false)
// 「更多」底部面板：Esc 關閉、開啟時焦點移進面板、關閉後回到「更多」按鈕
const moreSheetEl = ref(null)
useSheet(moreOpen, moreSheetEl)

// 刪除確認（藍圖／整款船艦／單一艘共用）：confirmDeleteKey＝正在問「確定刪除？」的那一列，
// deletingKey＝送出中的那一列（按鈕停用＋轉圈）。key：bp:<id>、fleet:<id>、unit:<id>:<第幾艘>
const confirmDeleteKey = ref('')
const deletingKey = ref('')
const moreTabActive = computed(() => !bottomTabs.value.some(t => t.key === activeTab.value))
// 手機的排序下拉選項（表頭在手機上看不到）
const INVENTORY_SORT_OPTIONS = [{ field: 'item', label: '物品' }, { field: 'location', label: '地點' }, { field: 'quantity', label: '數量' }]
const MY_BP_SORT_OPTIONS = [{ field: 'name', label: '名稱' }, { field: 'type', label: '類型' },
  { field: 'craft_time', label: '製作時間' }, { field: 'ingredients', label: '材料' }]
const MY_FLEET_SORT_OPTIONS = [{ field: 'name', label: '船艦' }, { field: 'type', label: '類型' }, { field: 'size', label: '尺寸' },
  { field: 'manufacturer', label: '廠商' }, { field: 'role', label: '角色' }, { field: 'cargo', label: '載貨' }, { field: 'usd', label: '美金' }, { field: 'auec', label: '遊戲幣' }, { field: 'rent', label: '租用' }, { field: 'ratio', label: 'aUEC／美金' }, { field: 'quantity', label: '數量' }]

/** 某個主分頁的下層分頁清單（沒有就回空陣列）。 */
/** 主分頁的下層分頁：照後台排的順序，拿掉後台設成「不開放」的（代號「主分頁.下層分頁」，見 utils/playerTabs.js） */
function subTabsOf(key) {
  return openSubTabs(tabAccess.value, key, tabOrder.value).filter(s => !(isGuest.value && s.member))
}
// 分頁狀態同步到 URL 的 ?tab= —— 這樣重新整理、手機切回瀏覽器、
// 分享連結給隊友都會停在同一個分頁，瀏覽器的返回鍵也會退回上一個分頁
// 而不是直接離開 /me。
const route = useRoute()
const validTabs = tabs.map(t => t.key)
// 舊網址：商品購買地點（?tab=search|warehouse&sub=commodities、?tab=commodities）、
// 物品資料（?tab=warehouse&sub=items、?tab=itemdata）改到「資料庫」分頁的下層分頁
const legacyItemsSub = (['search', 'warehouse'].includes(route.query.tab) && route.query.sub === 'commodities')
  || route.query.tab === 'commodities' ? 'commodities'
  : (route.query.tab === 'warehouse' && route.query.sub === 'items') || route.query.tab === 'itemdata' ? 'data' : ''
// 舊的主分頁：倉庫、藍圖、艦隊 → 我的；任務 → 資料庫；礦物、配裝模擬等 → 工具箱（utils/playerTabs.js 的 LEGACY_TABS）
const legacyTab = legacyItemsSub ? null : LEGACY_TABS[route.query.tab] || null
// 「個人資料」原本是分頁，現在是點名字打開的視窗：舊網址 ?tab=profile 開場就打開視窗（分頁回到預設）
const legacyProfile = route.query.tab === 'profile'
const profileOpen = ref(legacyProfile && !isGuest.value)
// 沒指定分頁時：會員、訪客都從「新聞」開始；新聞被後台關掉時，
// 會員從「艦長室」、訪客從第一個不用登入的分頁開始（照後台排的順序）
const HOME_TAB = 'news'
const firstTab = () => {
  const home = HOME_TAB
  if (orderedTabs.value.some(t => t.key === home) && isTabShown(home)) return home
  return isGuest.value
    ? (orderedTabs.value.find(t => !t.member && isTabShown(t.key)) || orderedTabs.value.find(t => !t.member))?.key || 'items'
    : 'my'
}
const requestedTab = legacyItemsSub ? 'items' : legacyTab ? legacyTab.tab
  : (validTabs.includes(route.query.tab) ? route.query.tab : '')
// 沒登入卻指定了會員分頁（舊連結、別人分享的網址）：先停在第一個公開分頁，跳出登入視窗，登入後回到原本那頁
const guestWanted = isGuest.value && !!requestedTab && !!tabs.find(t => t.key === requestedTab)?.member
const initTab = requestedTab && !guestWanted ? requestedTab : firstTab()
// 下層分頁是會員功能（工具箱 › 戰術小隊）時同理
const guestWantedSub = isGuest.value && !guestWanted && !!route.query.sub
  && !!tabs.find(t => t.key === initTab)?.subTabs?.find(x => x.key === route.query.sub)?.member
const initSub = legacyItemsSub || (legacyTab && !guestWanted ? legacyTab.sub
  : (validSub(initTab, route.query.sub) ? route.query.sub : defaultSub(initTab)))
// 舊網址要改寫成新的（onMounted 呼叫 syncUrl）
const legacyRewrite = !!(legacyItemsSub || legacyTab || legacyProfile || guestWanted || guestWantedSub
  || route.query.login || route.query.register || route.query.redirect)
const activeTab = ref(initTab)
const activeSub = ref(initSub)
// 「艦長室」「資料庫」「工具箱」底下的內容用下層分頁判斷：我的 › 倉庫＝'warehouse'、資料庫 › 任務＝'missions'、
// 工具箱 › 配裝模擬＝'loadout'；其他分頁就是分頁本身
const paneOf = (tab, sub) => (tab === 'my' || tab === 'items' || tab === 'toolbox' ? sub : tab)
const activePane = computed(() => paneOf(activeTab.value, activeSub.value))
const initPane = paneOf(initTab, initSub)
const activeTabMeta = computed(() => tabs.find(t => t.key === activeTab.value) || null)
// 沒登入時要顯示登入提示的分頁（整個主分頁是會員功能，或下層分頁是，例如工具箱 › 戰術小隊）
// 第一次切到才建立的分頁（之後 v-show 切換）：戰術小隊、勢力、貨櫃試算、新聞、艦長室公告（composables/useMountOnce.js）
const paneOnce = useMountOnce(activePane)
const tabOnce = useMountOnce(activeTab)
// 資料庫 › 藍圖、艦船：搜尋卡跟「艦長室 › 藍圖／艦隊」共用（Teleport 移過來）
const itemsBpActive = computed(() => activeTab.value === 'items' && activeSub.value === 'bpdata')
const itemsVehActive = computed(() => activeTab.value === 'items' && activeSub.value === 'vehicles')
// ── 登入／註冊視窗（components/PlayerAuthModal.vue）──
// ?login=1／?register=1（舊的登入頁、註冊頁導過來）開場就打開；?redirect= 是登入後要去的頁面（只接受 /player/ 底下）
const authMode = ref(route.query.register ? 'register' : 'login')
const authOpen = ref(isGuest.value && !!(route.query.login || route.query.register || guestWanted || guestWantedSub))
const authRedirect = guestWanted || guestWantedSub ? route.fullPath : safeRedirect(route.query.redirect, '/player/')
function openAuth(mode) {
  authMode.value = mode
  authOpen.value = true
}
// 登入成功：整頁重新載入（會員資料、分頁設定一次讀齊），回到要去的那頁（沒有就留在目前這頁）
function afterLogin() {
  const q = { ...route.query }
  ;['login', 'register', 'redirect'].forEach(k => delete q[k])
  window.location.assign(authRedirect || router.resolve({ path: PLAYER_HOME, query: q }).href)
}

/** 某個主分頁的預設下層分頁（沒有下層就回 ''）。 */
function defaultSub(tabKey) {
  return subTabsOf(tabKey)[0]?.key || ''
}

function validSub(tabKey, sub) {
  return subTabsOf(tabKey).some(t => t.key === sub)
}

// 開場就展開的視窗：?open=history|add|adjust|data|bulk|reputation（舊網址寫在 sub，例如 ?tab=fleet&sub=data）
const openOnMount = String(route.query.open || (legacyTab ? route.query.sub || '' : ''))
// 倉庫 › 新增／異動：跳出視窗（components/StockWizard.vue）
const openStockOnMount = initPane === 'warehouse' && ['add', 'adjust'].includes(openOnMount)
const stockWizardRef = ref(null)
function onStockDone() {
  loadMyInventory()
  loadLocations()
  loadHistory()
}
// 艦隊的「登記船艦資料」（open=data；原本的批量登記已併進來，bulk 也展開它）
const fleetDataOpen = ref(initPane === 'fleet' && ['data', 'bulk'].includes(openOnMount))
// 視窗第一次打開才建立裡面的列表（之後留著，關掉再開不會重新載入）
const fleetDataOnce = useMountOnce(() => fleetDataOpen.value && 'open')
// 倉庫的庫存紀錄（open=history）
const historyOpen = ref(initPane === 'warehouse' && openOnMount === 'history')
// 藍圖的「登記藍圖資料」（open=data|bulk）
const bpDataOpen = ref(initPane === 'blueprints' && ['data', 'bulk'].includes(openOnMount))
const bpDataOnce = useMountOnce(() => bpDataOpen.value && 'open')
const fleetImportOpen = ref(false)


function syncUrl() {
  const query = { ...route.query, tab: activeTab.value }
  if (activeSub.value) query.sub = activeSub.value
  else delete query.sub
  delete query.open
  ;['login', 'register', 'redirect'].forEach(k => delete query[k])
  // 「查詢持有資訊」的條件只留在那個分頁的網址上
  if (activeTab.value !== 'search') SEARCH_URL_KEYS.forEach(k => delete query[k])
  // 配裝模擬的船與配裝（components/LoadoutSimulator.vue）同理
  if (activePane.value !== 'loadout') ['ship', 'lo'].forEach(k => delete query[k])
  // 戰術小隊開啟中的表（components/SquadBoards.vue）同理
  if (activePane.value !== 'squads') delete query.board
  // 新聞全文與搜尋條件（components/NewsBoard.vue 的 ?news=、nq／ntag／ndate）同理
  if (activeTab.value !== 'news') ['news', 'nq', 'ntag', 'ndate'].forEach(k => delete query[k])
  // 資料庫各分頁的條件（composables/useUrlSync.js 的前綴 di_、db_、dv_…）只留目前分頁的
  dbUrlKeysToDrop(query, activeTab.value === 'items' ? activePane.value : '').forEach(k => delete query[k])
  // replace 而不是 push：切分頁不該在歷史紀錄裡堆一堆項目，
  // 但仍然讓「重新整理後留在同一分頁」成立。
  router.replace({ query })
}


function setTab(key) {
  if (!validTabs.includes(key)) return
  activeTab.value = key
  // 切主分頁時回到它的第一個下層分頁（沒有下層就清空）
  activeSub.value = defaultSub(key)
  syncUrl()
}

// 目前的分頁被後台設成「不開放」（例如舊連結、或剛載入到最新設定）：換到第一個看得到的分頁
// 下層分頁被設成不開放（例如資料庫 › 任務）：換到同一個主分頁的第一個下層分頁
watch([activeTab, tabAccess], () => {
  if (orderedTabs.value.some(t => t.key === activeTab.value)) {
    const subs = subTabsOf(activeTab.value)
    if (subs.length && !subs.some(t => t.key === activeSub.value)) setSub(subs[0].key)
    return
  }
  const next = isGuest.value ? firstTab() : (orderedTabs.value.find(t => isTabShown(t.key)) || orderedTabs.value[0])?.key
  if (next) setTab(next)
}, { immediate: true })

function setSub(key) {
  if (!validSub(activeTab.value, key)) return
  activeSub.value = key
  syncUrl()
}

// ── 指令面板（Ctrl+K／⌘K）：看得到的主分頁與下層分頁，選了就切過去 ──
const paletteOpen = ref(false)
const paletteItems = computed(() => visibleTabs.value.flatMap(t => {
  const subs = subTabsOf(t.key)
  if (!subs.length) return [{ id: t.key, tab: t.key, sub: '', label: t.label, icon: t.icon, current: activeTab.value === t.key }]
  return subs.map(s => ({ id: `${t.key}.${s.key}`, tab: t.key, sub: s.key, label: s.label, group: t.label, icon: t.icon,
    current: activeTab.value === t.key && activeSub.value === s.key }))
}))
function goPalette(it) {
  if (activeTab.value !== it.tab) setTab(it.tab)
  if (it.sub) setSub(it.sub)
}
function onPaletteKey(e) {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}
window.addEventListener('keydown', onPaletteKey)
onBeforeUnmount(() => window.removeEventListener('keydown', onPaletteKey))

// 某些分頁的資料是進去才載入的，刻意不在 onMounted 全部預載 ——
// 多數玩家不會用到這些分頁，沒必要每次開頁都多打幾次 API。
//
// 用具名函式而不是把邏輯寫在 watch 裡，是因為 onMounted 也要呼叫一次：
// syncUrl() 會把分頁寫進 ?tab=，所以「在藍圖分頁按重新整理」「把連結貼給隊友」
// 都會直接以該分頁開場，此時 watch 不會觸發（值沒變過），資料就永遠不會載。
// 不用 { immediate: true } 是因為 bpHolders 等宣告在下面，
// 立即執行會踩到 const 的 TDZ。
function loadForTab(tab, sub) {
  const pane = paneOf(tab, sub)
  // 資料庫（不用登入）：搜尋卡的類型、尺寸、廠商等選項
  if (pane === 'data' && !itemTypeTree.value.length) loadItemTypeTree()
  if (pane === 'data' && !dismantleMaterials.value.length) loadDismantleMaterials()
  if (pane === 'bpdata' && !blueprintOutputTypes.value.length) loadBlueprintOutputTypes()
  if (pane === 'vehicles' && !vehicleFacetsLoaded) loadVehicleFacets()
  // 沒登入：「艦長室」、查詢持有資訊、戰術小隊是登入提示，沒有東西要載
  if (isGuest.value) return
  // 「查詢持有資訊」：搜尋卡的選項（資料本身由 PlayerHoldersSearch 第一次顯示時自己載）
  if (tab === 'search') {
    if (!itemTypeTree.value.length) loadItemTypeTree()
    if (!blueprintOutputTypes.value.length) loadBlueprintOutputTypes()
    if (!vehicleFacetsLoaded) loadVehicleFacets()
  }
  // 艦隊、航線、貨艙網格、配裝模擬、戰術小隊（機庫的船排前面）、資料庫 › 艦船（標已登記）
  if ((pane === 'fleet' || pane === 'vehicles' || tab === 'route' || pane === 'cargo' || pane === 'loadout' || pane === 'squads')
    && !fleetLoaded.value) loadFleet()
  // 倉庫搜尋卡的「物品類型」「拆解材料」選項
  if (pane === 'warehouse' && !itemTypes.value.length) loadItemTypes()
  if (pane === 'warehouse' && !dismantleMaterials.value.length) loadDismantleMaterials()
  // 倉庫的庫存紀錄（紀錄區塊、篩選選項、新增視窗的「最近用過」都用它）：進倉庫才載
  if (pane === 'warehouse' && !historyLoaded.value) loadHistory()
  // 藍圖、艦隊共用搜尋卡的選項
  if (pane === 'blueprints' && !blueprintOutputTypes.value.length) loadBlueprintOutputTypes()
  if (pane === 'fleet' && !vehicleFacetsLoaded) loadVehicleFacets()
}

watch([activeTab, activeSub], ([tab, sub]) => loadForTab(tab, sub))

// 使用者直接改網址（或按上一頁）時，畫面要跟著走
watch(() => [route.query.tab, route.query.sub], ([tab, sub]) => {
  // 訪客在頁面裡被導到會員分頁（返回鍵、站內連結）：不切過去，跳登入視窗、網址改回目前這頁
  // （以前會切過去顯示「登入後才能使用」的鎖定畫面；現在會員分頁一律走登入視窗，見待辦 C7）
  const target = LEGACY_TABS[tab]?.tab || tab
  const targetSub = LEGACY_TABS[tab]?.sub || sub
  if (isGuest.value && (tabs.find(t => t.key === target)?.member
    || tabs.find(t => t.key === target)?.subTabs?.find(x => x.key === targetSub)?.member)) {
    openAuth('login')
    syncUrl()
    return
  }
  // 舊網址（?tab=warehouse、?tab=missions…）換到「艦長室」「資料庫」
  const legacy = LEGACY_TABS[tab]
  if (legacy) {
    activeTab.value = legacy.tab
    activeSub.value = legacy.sub
    syncUrl()
    return
  }
  if (validTabs.includes(tab) && tab !== activeTab.value) {
    activeTab.value = tab
    activeSub.value = validSub(tab, sub) ? sub : defaultSub(tab)
  } else if (validSub(activeTab.value, sub) && sub !== activeSub.value) {
    activeSub.value = sub
  }
})

// ── 玩家名冊資料 ──────────────────────────────────────────────
const player        = ref(null)
const loadingPlayer  = ref(!isGuest.value)
const playerError    = ref('')
const profileForm    = reactive({ nickname: '', discord_name: '', discord_id: '',
                                  discord_public: false, notes: '' })
const savingProfile  = ref(false)
const profileError   = ref('')

// ── 更改密碼：獨立的表單／狀態，跟上面的個人資料儲存分開送出 ──────
// 這樣密碼打錯不會連帶蓋掉「暱稱／Discord 已經存好了」的成功訊息，
// 反之亦然。
const pwForm = reactive({ current_password: '', new_password: '', confirm_password: '' })
const pwShort = computed(() => passwordTooShort(pwForm.new_password))
const pwMismatch = computed(() => passwordMismatch(pwForm.new_password, pwForm.confirm_password))
const changingPassword = ref(false)
const pwError   = ref('')

async function loadPlayer() {
  loadingPlayer.value = true
  playerError.value = ''
  const res = await playerAuth.playerFetch('/player/me')
  loadingPlayer.value = false
  if (!res) { playerError.value = '網路錯誤，請稍後再試'; return }
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) {
    player.value = data.data
    applyHiddenTabs(data.data.hidden_tabs)
    applyShownTabs(data.data.shown_tabs)
    tabAccess.value = data.data.tab_access && typeof data.data.tab_access === 'object' ? normalizeTabAccess(data.data.tab_access) : {}
    try { localStorage.setItem(TAB_ACCESS_CACHE, JSON.stringify(tabAccess.value)) } catch { /* 存不了就算了 */ }
    tabOrder.value = Array.isArray(data.data.tab_order) ? data.data.tab_order : []
    try { localStorage.setItem(TAB_ORDER_CACHE, JSON.stringify(tabOrder.value)) } catch { /* 存不了就算了 */ }
    profileForm.nickname     = data.data.nickname || ''
    profileForm.discord_name = data.data.discord_name || ''
    profileForm.discord_id   = data.data.discord_id || ''
    profileForm.notes        = data.data.notes || ''
    profileForm.discord_public = !!data.data.discord_public
  } else {
    playerError.value = data?.message || '無法載入資料，請重新登入'
  }
}

async function saveProfile() {
  profileError.value = ''
  savingProfile.value = true
  try {
    const res = await playerAuth.playerFetch('/player/me', {
      method: 'PUT',
      body: JSON.stringify({ ...profileForm }),
    })
    if (!res) { profileError.value = '網路錯誤，請稍後再試'; return }
    const data = await res.json().catch(() => null)
    if (res.ok && data?.success) {
      toast('個人資料已更新')
      loadPlayer()
    } else {
      profileError.value = data?.message || '更新失敗，請稍後再試'
    }
  } finally {
    savingProfile.value = false
  }
}

async function changePassword() {
  pwError.value = ''

  const current = pwForm.current_password
  const next     = pwForm.new_password
  if (!current)         { pwError.value = '請輸入目前密碼'; return }
  if (next.length < 6)  { pwError.value = '新密碼至少需要 6 個字元'; return }
  if (next !== pwForm.confirm_password) { pwError.value = '兩次輸入的新密碼不一致'; return }

  changingPassword.value = true
  try {
    const res = await playerAuth.playerFetch('/player/me/password', {
      method: 'PUT',
      body: JSON.stringify({ current_password: current, new_password: next }),
    })
    if (!res) { pwError.value = '網路錯誤，請稍後再試'; return }
    const data = await res.json().catch(() => null)
    if (res.ok && data?.success) {
      toast('密碼已更新')
      pwForm.current_password = ''
      pwForm.new_password = ''
      pwForm.confirm_password = ''
    } else {
      pwError.value = data?.message || '更改密碼失敗，請稍後再試'
    }
  } finally {
    changingPassword.value = false
  }
}

// ── 藍圖批量登記 ──────────────────────────────────────────────
// 我的藍圖已登記的主檔 uuid（登記藍圖資料標「已登記」、不能再勾）
const myBlueprintUuids = computed(() => blueprints.value.map(bp => bp.blueprint_uuid).filter(Boolean))

/** 批量登記完成後，把「我的藍圖」那一頁的清單也更新（否則要手動重新整理）。 */
// 登記完會同時收到元件的 @registered 與 utils/myBlueprints 的通知：同一輪只重新載入一次
let bpReload = null
function onBulkRegistered() {
  if (!bpReload) bpReload = Promise.resolve().then(loadBlueprints).finally(() => { bpReload = null })
  return bpReload
}

// ── Discord 綁定碼 ────────────────────────────────────────────
// 碼只在這一次回應裡出現（後端不會再回傳它，玩家名冊 API 也一律把它濾掉），
// 所以存在元件狀態就好，不要寫進 localStorage。
const bindCode          = ref('')
const bindCodeExpiresAt = ref('')
const issuingCode       = ref(false)
const bindError         = ref('')

function fmtTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleTimeString('zh-TW')
}

async function issueDiscordCode() {
  bindError.value = ''
  issuingCode.value = true
  try {
    const res = await playerAuth.playerFetch('/player/me/discord-code', { method: 'POST' })
    if (!res) { bindError.value = '網路錯誤，請稍後再試'; return }
    const data = await res.json().catch(() => null)
    if (res.ok && data?.success) {
      bindCode.value = data.code
      bindCodeExpiresAt.value = data.expires_at
    } else {
      bindError.value = data?.message
        || (res.status === 429 ? '產生太頻繁，請稍等一分鐘再試' : '產生綁定碼失敗')
    }
  } finally {
    issuingCode.value = false
  }
}

// 登出、登入過期都用整頁換頁而不是 router.push：登入頁是延遲載入的 chunk，載入慢或部署後
// 舊 chunk 已經不在時畫面會停在原地；整頁換掉也順便把上一位玩家留在記憶體裡的資料清乾淨。

// 登出：留在這頁當訪客
let loggingOut = false
function logout() {
  loggingOut = true
  playerAuth.clearAuth()
  clearMyBlueprints()
  const tab = activeTabMeta.value?.member ? undefined : activeTab.value
  window.location.replace(router.resolve({ path: PLAYER_HOME, query: tab ? { tab } : {} }).href)
}

// 登入過期（refresh 也失敗，playerFetch 清掉登入狀態）→ 重新載入成訪客、跳出登入視窗，登入完回到這一頁
watch(() => playerAuth.isLoggedIn, (loggedIn) => {
  if (!loggedIn && !loggingOut) {
    window.location.replace(router.resolve({ path: PLAYER_HOME, query: { login: '1', redirect: route.fullPath } }).href)
  }
})

// 訪客：分頁順序與開放狀態另外查（登入時跟著 /player/me 一起拿）
async function loadTabConfig() {
  const res = await playerAuth.playerFetch('/player/tab-config')
  const data = res?.ok ? await res.json().catch(() => null) : null
  if (!data?.success) return
  tabAccess.value = data.data.tab_access && typeof data.data.tab_access === 'object' ? normalizeTabAccess(data.data.tab_access) : {}
  tabOrder.value = Array.isArray(data.data.tab_order) ? data.data.tab_order : []
  try {
    localStorage.setItem(TAB_ACCESS_CACHE, JSON.stringify(tabAccess.value))
    localStorage.setItem(TAB_ORDER_CACHE, JSON.stringify(tabOrder.value))
  } catch { /* 存不了就算了 */ }
}

// ── 地點清單（給新增物品的地點下拉選單用） ─────────────────────
// 來源有兩個：資料庫裡已經用過的地點（/inventory/locations，排前面），加上
// 地點資料庫裡「可存放」的地點（/starmap/storage-locations，即使還沒有人登記過庫存
// 也能選）。地點資料還沒同步時退回翻譯表裡的遊戲地點名稱。
const locations = ref([])
async function loadLocations() {
  const [res, storage] = await Promise.all([
    playerAuth.playerFetch('/inventory/locations'),
    loadStorageLocations(),
    loadLocationAreas(),
  ])
  const known = storage.length ? storage : await loadKnownLocations()
  const data = res ? await res.json().catch(() => null) : null
  const used = (res?.ok && data?.success) ? (data.data || []) : []
  const seen = new Set(used.map(loc => loc.toLowerCase()))
  locations.value = [...[...used].sort(), ...known.filter(loc => !seen.has(loc.toLowerCase()))]
}

// ── 「查詢」頁分頁篩選欄位要用的類型清單（各自進分頁時才載，見 loadForTab）──
const itemTypes = ref([])
async function loadItemTypes() {
  const res = await playerAuth.playerFetch('/item/types')
  if (!res) return
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) {
    itemTypes.value = data.data || []
    loadItemTypeZh(itemTypes.value)
  }
}
// 物品類型選項：中文（代碼），依中文排序（倉庫共用搜尋卡、查詢持有資訊 › 持有物品）
const itemTypeOptions = computed(() => itemTypes.value.map(itemTypeOption)
  .sort((a, b) => a.label.localeCompare(b.label, 'zh-Hant')))

// 資料庫 › 物品：類型再細分到子類型（例如 個人武器 › 附件 › 瞄具），值是「類型」或「類型/子類型」
const itemTypeTree = ref([])
async function loadItemTypeTree() {
  const res = await playerAuth.playerFetch('/item/types?with_sub=1')
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) {
    itemTypeTree.value = data.data || []
    loadItemTypeZh(itemTypeTree.value.map(n => n.type), itemTypeTree.value.flatMap(n => n.sub_types || []))
  }
}
const itemTypeTreeOpts = computed(() => itemTypeTreeOptions(itemTypeTree.value))

const blueprintOutputTypes = ref([])
async function loadBlueprintOutputTypes() {
  const res = await playerAuth.playerFetch('/blueprint/master/types')
  if (!res) return
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) blueprintOutputTypes.value = data.data || []
}

// ── 篩選區（倉庫分頁頂端共用一張：同一組條件同時篩物品庫存與庫存紀錄）──────
// 庫存紀錄已經併成同一頁的展開區塊，上下兩份清單看同一個物品／地點才直覺。
// '' = 全部。用 item_id 比對而不是名稱，見 InventoryFilterBar 的說明。
// 地點是「星系／行星／地點」三段多選（utils/locationArea.js 的 matchArea）。
// 物品名稱比對英文＋中文（含即符合）、物品類型比對 item_type；名稱＋類型也帶給「物品資料」。
// buyable（只看買得到）只給物品資料用
const stockFilter   = reactive({ q: '', types: [], systems: [], planets: [], locations: [], buyable: false, dismantlable: false, dismantle: [] })
// 物品資料分頁自己的搜尋條件（名稱、類型、只看買得到、只看可拆解、拆解材料）
const itemDataFilter = reactive({ q: '', types: [], buyable: false, dismantlable: false, dismantle: [] })
const itemDataFilters = computed(() => ({
  q: itemDataFilter.q.trim(), types: itemDataFilter.types, buyable: itemDataFilter.buyable,
  dismantlable: itemDataFilter.dismantlable, dismantle: itemDataFilter.dismantle }))

// 拆解材料：拆解後會回收所選材料的物品 {物品 uuid: [符合的拆解回收]}（後端從藍圖的拆解回收反查）。
// 物品庫存、庫存紀錄在前端篩，物品資料把條件帶去後端
const dismantleMap = ref({})
let dismantleSeq = 0
watch(() => [...stockFilter.dismantle], async (names) => {
  const mine = ++dismantleSeq
  if (!names.length) { dismantleMap.value = {}; return }
  const qs = names.map(n => `material=${encodeURIComponent(n)}`).join('&')
  const res = await playerAuth.playerFetch(`/blueprint/master/dismantle-items?${qs}`)
  const data = res?.ok ? await res.json().catch(() => null) : null
  if (mine === dismantleSeq) dismantleMap.value = data?.success ? (data.data || {}) : {}
})

function applyFilter(rows, f) {
  const q = f.q.trim().toLowerCase()
  return rows.filter(r =>
    (!q || [r.item_name, r.item_name_zh].some(t => (t || '').toLowerCase().includes(q)))
    && (!f.types.length || f.types.includes(r.item_type))
    && (!f.dismantle?.length || !!dismantleMap.value[r.item_id])
    && matchArea(r.location, f))
}

// ── 我的個人庫 ────────────────────────────────────────────────
const myInventory      = ref([])
const loadingInventory = ref(false)
const filteredInventory = computed(() => applyFilter(myInventory.value, stockFilter))
const itemNameOf = r => r.item_name_zh || r.item_name
const inventorySort = useTableSort(filteredInventory, { accessors: {
  item: itemNameOf, location: r => locLabel(r.location) + (r.container ? ` / ${r.container}` : ''),
} })

async function loadMyInventory() {
  loadingInventory.value = true
  const res = await playerAuth.playerFetch('/player/inventory')
  loadingInventory.value = false
  if (!res) return
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) myInventory.value = data.data || []
}

// ── 庫存紀錄（增加／減少歷史） ────────────────────────────────
const history        = ref([])
const loadingHistory  = ref(false)
const historyLoaded   = ref(false)   // 載過一次就不在切分頁時重抓（loadForTab）
const filteredHistory = computed(() => applyFilter(history.value, stockFilter))
const historySort = useTableSort(filteredHistory, { accessors: {
  ts: r => new Date(r.ts).getTime(), action: r => (r.delta > 0 ? 1 : 0), item: itemNameOf,
  location: r => locLabel(r.location) + (r.container ? ` / ${r.container}` : ''),
} })
// 共用篩選的選項涵蓋兩份清單；紀錄區塊收起時只顯示庫存的筆數
const warehouseFilterRows = computed(() => [...myInventory.value, ...history.value])
const warehouseFilterCounts = computed(() => [
  { label: '物品庫存', matched: filteredInventory.value.length, total: myInventory.value.length },
  ...(historyOpen.value
    ? [{ label: '庫存紀錄', matched: filteredHistory.value.length, total: history.value.length }]
    : []),
])

// 倉庫工具列的「重新整理」：庫存一定重抓，紀錄有展開才一起重抓
function refreshWarehouse() {
  loadMyInventory()
  if (historyOpen.value) loadHistory()
}

// ── 定居點（玩家自己設定，只能選可選居住地）＋全部物品轉移到定居點 ────────
const homeOpen = ref(false)
const homeLocations = ref([])
const homeDraft = ref('')
const savingHome = ref(false)
const homeLocation = computed(() => player.value?.home_location || '')

async function loadHomeLocations() {
  if (homeLocations.value.length) return
  const res = await playerAuth.playerFetch('/starmap/home-locations')
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) homeLocations.value = data.data || []
}
function toggleHome() {
  homeOpen.value = !homeOpen.value
  if (homeOpen.value) {
    homeDraft.value = homeLocation.value
    loadHomeLocations()
  }
}
const homeGroups = computed(() => {
  const groups = new Map()
  for (const h of homeLocations.value) {
    const key = h.system || ''
    if (!groups.has(key)) groups.set(key, { system: key, system_zh: h.system_zh, items: [] })
    groups.get(key).items.push(h)
  }
  return [...groups.values()]
})
function homeOptionLabel(h) {
  const where = h.planet || h.parent
  const name = h.name_zh && h.name_zh !== h.name ? `${h.name}（${h.name_zh}）` : locLabel(h.name)
  return `${name}${where && where !== h.system ? ` — ${h.planet_zh || h.parent_zh || where}` : ''}`
}
async function saveHome(name) {
  savingHome.value = true
  const res = await playerAuth.playerFetch('/player/me/home', {
    method: 'PUT', body: JSON.stringify({ home_location: name || null }),
  })
  const data = res ? await res.json().catch(() => null) : null
  savingHome.value = false
  if (!(res?.ok && data?.success)) {
    toast(data?.message || '儲存失敗', 'danger')
    return
  }
  player.value = { ...player.value, home_location: data.data.home_location }
  homeDraft.value = data.data.home_location || ''
  toast(data.data.home_location ? `定居點已設為 ${locLabel(data.data.home_location)}` : '已清除定居點')
}

const movingAll = ref(false)
/** 會被移動的庫存（已經在定居點、沒放容器的不動；跟後端 Inventory.move_all 同一個規則） */
const moveAllPending = computed(() => myInventory.value.filter(r =>
  r.quantity > 0 && !(r.location === homeLocation.value && !r.container)))
const moveAllUnits = computed(() => moveAllPending.value.reduce((n, r) => n + (r.quantity || 0), 0))
const moveAllSources = computed(() => new Set(moveAllPending.value.map(r => `${r.location}|${r.container || ''}`)).size)

async function moveAllHome() {
  movingAll.value = true
  const res = await playerAuth.playerFetch('/player/inventory/move-all-home', { method: 'POST' })
  const data = res ? await res.json().catch(() => null) : null
  movingAll.value = false
  if (!(res?.ok && data?.success)) {
    toast(data?.message || '轉移失敗，請稍後再試', 'danger')
    return
  }
  const d = data.data
  toast(`已轉移 ${d.moved} 筆、共 ${d.units} 件到 ${locLabel(d.home_location)}`
    + (d.failed?.length ? `；${d.failed.length} 筆失敗：${d.failed.map(f => f.message).join('；')}` : ''),
  d.failed?.length ? 'warning' : 'success')
  loadMyInventory()
  loadHistory()
  loadLocations()
}

async function loadHistory() {
  loadingHistory.value = true
  const res = await playerAuth.playerFetch('/player/inventory/history?limit=100')
  loadingHistory.value = false
  if (!res) return
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) {
    history.value = data.data || []
    historyLoaded.value = true
  }
}

// ── 藍圖（規格書第 5 節，跟 inventory 分開的獨立名冊） ────────────
// 玩家自助只填藍圖與備註。「狀態」「取得方式」「取得地點」不開放給玩家選，
// 欄位還留在後端模型跟後台管理頁（BlueprintFormModal.vue）。

const blueprints           = ref([])
const loadingBlueprints    = ref(false)

// 「藍圖」分頁頂端的共用搜尋（名稱關鍵字＋類型可多選、取聯集）：
// 「我的藍圖」整份已載入，直接在前端篩；「登記藍圖資料」把同一組條件帶去後端查主檔。
// 類型選項用主檔的全部類型（/blueprint/master/types），三區才會一致。
const bpFilterQuery = ref('')
const myBpTypes = ref([])
const dismantleMaterials = ref([])
const dismantleOptions = computed(() => dismantleMaterials.value.map(name => ({
  value: name, label: materialLabel({ name, resource_type_uuid: 'x' }),
})))
async function loadDismantleMaterials() {
  const res = await playerAuth.playerFetch('/blueprint/master/dismantle-materials')
  const data = res?.ok ? await res.json().catch(() => null) : null
  if (!data?.success) return
  dismantleMaterials.value = data.data || []
  loadTranslations('mining_resource', dismantleMaterials.value)
  loadTranslations('item', dismantleMaterials.value)
}
// 「只看需任務解鎖」預設勾選。預設可用的藍圖每個人本來就有，視同已登記：
// 我的藍圖、登記藍圖資料都不列（登記藍圖資料傳 hideAvailable，後端 available=0）
const bpHasMissionsOnly = ref(true)
// 「只顯示未登記」只作用在展開的「登記藍圖資料」，預設勾選（自己已登記的不用再看到）
const bpUnregisteredOnly = ref(true)
// 資料庫 › 藍圖：同一張搜尋卡，但是列全部藍圖（含預設可用的、已登記的）；
// 登入後多一個自己的「只顯示未登記」（預設不勾，跟登記視窗那個分開記）
const itemsBpUnregisteredOnly = ref(false)
const itemsBpUnregShown = computed(() => !isGuest.value && itemsBpActive.value && !bpDataOpen.value)
const itemsBpFilters = computed(() => ({ ...bpFilters.value, hideAvailable: false,
  unregistered: !isGuest.value && itemsBpUnregisteredOnly.value }))
// 藍圖、艦隊的共用搜尋卡要移到哪裡：登記視窗開著就進視窗，在「資料庫 › 藍圖／艦船」就進那裡
const bpCardTarget = computed(() => (bpDataOpen.value ? '#bp-modal-filters' : itemsBpActive.value ? '#items-bp-filters' : null))
const fleetCardTarget = computed(() => (fleetDataOpen.value ? '#fleet-modal-filters' : itemsVehActive.value ? '#items-veh-filters' : null))
const bpFilters = computed(() => ({
  q: bpFilterQuery.value.trim(), types: myBpTypes.value,
  hasMissions: bpHasMissionsOnly.value, hideAvailable: true, unregistered: bpUnregisteredOnly.value,
}))
// 手機「篩選」按鈕上的數字：收進面板的條件有幾個在作用
const bpSheetCount = computed(() => myBpTypes.value.length + (bpHasMissionsOnly.value ? 1 : 0)
  + (bpDataOpen.value && bpUnregisteredOnly.value ? 1 : 0)
  + (itemsBpUnregShown.value && itemsBpUnregisteredOnly.value ? 1 : 0))
const bpFilterActive = computed(() => !!(bpFilters.value.q || myBpTypes.value.length || bpHasMissionsOnly.value
  || (itemsBpUnregShown.value && itemsBpUnregisteredOnly.value)))
function clearBpFilter() {
  bpFilterQuery.value = ''
  myBpTypes.value = []
  bpHasMissionsOnly.value = false
  if (itemsBpUnregShown.value) itemsBpUnregisteredOnly.value = false
}
// ── 任務分頁：共用搜尋卡（條件直接傳給 MissionBrowser）；「只看有藍圖」預設勾選 ──
// 任務 › 勢力聲望（?tab=missions&sub=reputation 直接展開）
const factionRepOpen = ref(initPane === 'missions' && openOnMount === 'reputation')
const factionRepOnce = useMountOnce(() => factionRepOpen.value && 'open')
const repFaction = ref({ id: '', name: '' })
function openFactionRep(f) {
  repFaction.value = { id: f?.id || '', name: f?.name || '' }
  factionRepOpen.value = true
}
const MS_LEGALITY_OPTIONS = [{ value: 'legal', label: '合法' }, { value: 'illegal', label: '違法' }]
const msFilter = reactive({ q: '', scopes: [], systems: [], factions: [], legality: [], hasBlueprints: true, hasReward: false,
  repScopes: [], standings: [], rep: { min: '', max: '' } })
const msFacets = ref({ reward_scopes: [], star_systems: [], factions: [], rep_scopes: [], standings: [], standing_none: 0, rep_amount_max: 0 })
// 聲望篩選：種類、門檻（選了勢力時只列那幾個勢力有的）、得到的聲望範圍（utils/missionRepFilter.js，後台任務資料庫共用）
const MS_REP_PRESETS = REP_PRESETS
const msRepMax = computed(() => repMaxOf(msFacets.value))
const msRepFacet = computed(() => repFacetFor(msFacets.value, msFilter.factions))
const msRepScopeOptions = computed(() => repScopeOptions(msRepFacet.value))
const msStandingOptions = computed(() => standingOptions(msRepFacet.value))
// 換勢力時，已選但新勢力沒有的聲望種類／門檻拿掉（選項還沒載入時不動，分享連結帶進來的條件不會被清掉）
watch(() => [...msFilter.factions], () => {
  if (!msFacets.value.rep_by_faction) return
  const rs = keepIn(msFilter.repScopes, msRepScopeOptions.value)
  if (rs) msFilter.repScopes = rs
  const st = keepIn(msFilter.standings, msStandingOptions.value)
  if (st) msFilter.standings = st
})
const msFactionOptions = computed(() => msFacets.value.factions.map(f => ({
  value: f.uuid, label: f.name_zh ? `${f.name_zh}（${f.name}）` : f.name,
})))
// 類型、星系選項：中文（英文），中文從翻譯資料庫查（見 utils/translations.js）
const zhOption = (domain, en) => { const zh = translate(domain, en); return { value: en, label: zh ? `${zh}（${en}）` : en } }
const msScopeOptions = computed(() => msFacets.value.reward_scopes.map(s => zhOption('mission_type', s)))
const msSystemOptions = computed(() => msFacets.value.star_systems.map(s => zhOption('location', s)))
const msSheetCount = computed(() => msFilter.scopes.length + msFilter.systems.length + msFilter.factions.length
  + msFilter.legality.length + (msFilter.hasBlueprints ? 1 : 0) + (msFilter.hasReward ? 1 : 0)
  + msFilter.repScopes.length + msFilter.standings.length + (msFilter.rep.min !== '' || msFilter.rep.max !== '' ? 1 : 0))
const msFilterActive = computed(() => !!msFilter.q.trim() || msSheetCount.value > 0)
function clearMsFilter() {
  Object.assign(msFilter, { q: '', scopes: [], systems: [], factions: [], legality: [], hasBlueprints: false, hasReward: false,
    repScopes: [], standings: [], rep: { min: '', max: '' } })
}
let msFacetsLoaded = false
watch(activePane, async (tab) => {
  if (tab !== 'missions' || msFacetsLoaded) return
  msFacetsLoaded = true
  const res = await playerAuth.playerFetch('/mission/facets')
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (body?.success) {
    msFacets.value = { reward_scopes: [], star_systems: [], factions: [], rep_scopes: [], standings: [], standing_none: 0,
      rep_amount_max: 0, ...body.data }
    loadTranslations('mission_type', [...msFacets.value.reward_scopes, ...msFacets.value.rep_scopes.map(r => r.scope)])
    loadTranslations('rep_rank', msFacets.value.standings.map(r => r.name))
    loadTranslations('location', msFacets.value.star_systems)
  } else msFacetsLoaded = false
}, { immediate: true })
// 我的藍圖：預設可用的不列
const visibleBlueprints = computed(() => blueprints.value.filter(bp => !bp.master?.is_available_by_default))
// 藍圖名稱的候選用「查詢持有資訊」同一支 searchBlueprintNames（主檔，中英文都比對）；候選右邊顯示英文名與類型
function blueprintNameMeta(bp) {
  const parts = [bp.name_zh && bp.name !== bp.name_zh ? bp.name : '', bp.output_type ? blueprintTypeLabel(bp.output_type) : '']
  return parts.filter(Boolean).join(' · ')
}
const filteredBlueprints = computed(() => {
  const { q: rawQ, types, hasMissions } = bpFilters.value
  const q = rawQ.toLowerCase()
  if (!q && !types.length && !hasMissions) return visibleBlueprints.value
  return visibleBlueprints.value.filter(bp => {
    if (types.length && !types.includes(bp.master?.output_type)) return false
    if (hasMissions && !bp.master?.mission_count) return false
    if (!q) return true
    return [bp.name, bp.master?.name, bp.master?.name_zh]
      .some(t => (t || '').toLowerCase().includes(q))
  })
})
const myBpSort = useTableSort(filteredBlueprints, { accessors: {
  name: bp => bp.master?.name_zh || bp.name,
  type: bp => (bp.master?.output_type ? blueprintTypeLabel(bp.master.output_type) : bp.master?.output_type_label),
  craft_time: bp => bp.master?.craft_time_seconds,
  ingredients: bp => bp.master?.ingredient_count,
} })
// 刪除藍圖的結果訊息（登記一律走「登記藍圖資料」，原本這裡的單張登記表單已拿掉）
const blueprintError       = ref('')

async function loadBlueprints() {
  loadingBlueprints.value = true
  const res = await playerAuth.playerFetch('/player/blueprints')
  loadingBlueprints.value = false
  if (!res) return
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) {
    blueprints.value = data.data || []
    setMyBlueprints(blueprints.value)   // 全站共用的「已登記」狀態（utils/myBlueprints.js）
  }
}
// 在別的地方（任務、解鎖任務視窗、藍圖詳細、配裝…）按了「登記」：重新載入我的藍圖
const offBlueprintsChanged = onBlueprintsChanged(() => { if (!isGuest.value) onBulkRegistered() })
onBeforeUnmount(offBlueprintsChanged)

// ── 展開某張藍圖的完整配方（點「N 種」材料時才抓，不預載）──────────
const recipeFor     = ref(null)
// 品質試算：跳出視窗（components/BlueprintQualityModal.vue）
const bpQualityRef  = ref(null)

function showRecipe(bp) {
  // 再點一次收起來；配方與試算由 BlueprintCalculator 自己載入
  recipeFor.value = recipeFor.value === bp._id ? null : bp._id
}

async function removeBlueprint(bp) {
  const key = `bp:${bp._id}`
  if (deletingKey.value) return
  deletingKey.value = key
  blueprintError.value = ''
  const res = await playerAuth.playerFetch(`/player/blueprints/${bp._id}`, { method: 'DELETE' })
  const data = res ? await res.json().catch(() => null) : null
  deletingKey.value = ''
  if (res?.ok && data?.success) {
    if (confirmDeleteKey.value === key) confirmDeleteKey.value = ''
    await loadBlueprints()
  } else {
    blueprintError.value = data?.message || '刪除失敗，請稍後再試'
  }
}

// sticky 元素的 top 偏移必須等於上方固定元素的實際高度：
//   主分頁列 top = 工具列高度
//   下層分頁 top = 工具列 + 主分頁列高度
//   其他黏在頂端的東西（超寬螢幕左欄的搜尋卡、配裝模擬側欄、商品細節…）top = 三者加總（--sf-sticky-top，見 scifi-theme.css）
// 三者在窄螢幕都會變（工具列會折行），下層分頁列還會隨分頁出現／消失，所以不能寫死 —— 用 ResizeObserver 量，
// 換分頁時再量一次下層分頁列（它是 v-if，每次換分頁都是新的元素）。
let stickyObserver = null
let observedSubtabs = null
let syncSticky = () => {}

function trackStickyHeights() {
  if (typeof ResizeObserver === 'undefined') return
  const bar = document.querySelector('.scifi-topbar')
  const tabsEl = document.querySelector('.scifi-tabs')
  if (!bar) return

  syncSticky = () => {
    const root = document.documentElement
    root.style.setProperty(
      '--sf-topbar-h', `${Math.round(bar.getBoundingClientRect().height)}px`)
    if (tabsEl) {
      root.style.setProperty(
        '--sf-tabs-h', `${Math.round(tabsEl.getBoundingClientRect().height)}px`)
    }
    const sub = document.querySelector('.scifi-subtabs')
    root.style.setProperty('--sf-subtabs-h', `${sub ? Math.round(sub.getBoundingClientRect().height) : 0}px`)
    if (sub !== observedSubtabs) {
      if (observedSubtabs) stickyObserver?.unobserve(observedSubtabs)
      if (sub) stickyObserver?.observe(sub)
      observedSubtabs = sub
    }
  }
  stickyObserver = new ResizeObserver(() => syncSticky())
  stickyObserver.observe(bar)
  if (tabsEl) stickyObserver.observe(tabsEl)
  syncSticky()
}
watch([activeTab, activeSub], () => nextTick(() => syncSticky()))

// ── 查詢持有資訊、艦隊、資料庫共用的選項（藍圖類型、船艦類型／尺寸／廠商／角色）──
const blueprintTypeOptions = computed(() => blueprintTypeOptionsOf(blueprintOutputTypes.value))

const vehicleFacets       = ref({ size_classes: [], types: [], manufacturers: [], roles: [] })
let vehicleFacetsLoaded = false

const vehicleSizeOptions = computed(() =>
  vehicleFacets.value.size_classes.map(n => ({ value: String(n), label: vehicleSizeLabel(n) })))
const manufacturerOptions = computed(() =>
  vehicleFacets.value.manufacturers.map(m => ({ value: m.value, label: manufacturerLabel(m.label, m.value) })))

async function loadVehicleFacets() {
  vehicleFacetsLoaded = true
  const res = await playerAuth.playerFetch('/item/vehicles/facets')
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) vehicleFacets.value = { ...vehicleFacets.value, ...(data.data || {}) }
  else vehicleFacetsLoaded = false   // 下次進來再試
}

// 畫面上會出現的地點都查一次翻譯（地點清單、個人庫存、異動紀錄；查詢持有資訊的結果在 PlayerHoldersSearch 自己查）；
// 查過的有快取，不會重複打 API
watch([locations, myInventory, history], () => {
  loadTranslations('location', [
    ...locations.value,
    ...myInventory.value.map(r => r.location),
    ...history.value.map(r => r.location),
  ])
})

// ── 艦隊 › 我的艦隊 ──────────────────────────────────────────
const fleet            = ref([])
const loadingFleet     = ref(false)
const fleetLoaded      = ref(false)
const fleetMaxQuantity = ref(99)
const savingFleetId    = ref('')
// 已經在我的艦隊裡的載具（登記船艦資料標「已登記」、不能再勾）
const fleetVehicleUuids = computed(() => fleet.value.map(r => r.vehicle_uuid).filter(Boolean))
const fleetShipCount   = computed(() => fleet.value.reduce((n, r) => n + (r.quantity || 0), 0))

// 「艦隊」分頁頂端的共用搜尋（同一欄位取聯集、欄位之間 AND）：
// 「我的艦隊」整份已載入，直接在前端篩；「批量登記」把同一組條件帶去後端查載具主檔。
// 選項＝載具主檔的 facets（批量登記查得到的）再補上自己艦隊裡有、但主檔已下架的值。
// 尺寸統一用字串比對（facets 跟後端 size_class 參數都是字串）。
const myFleetQuery = ref('')
// 取得方式：只看可用遊戲幣購買／可租船（UEX 價格 vehicle.uex_price，多選取聯集）
const myFleetAcquire = ref([])
// 只顯示概念船（資料庫 › 艦船才有這個開關）
const myFleetConceptOnly = ref(false)
const myFleetTypes = ref([])
const myFleetSizes = ref([])
const myFleetMfrs  = ref([])
const myFleetRoles = ref([])
// 價格（美金或遊戲幣）、貨物量（SCU）範圍；空字串＝不限
const myFleetRange = reactive(emptyVehicleRange())
const PRICE_CURRENCY_OPTIONS = PRICE_CURRENCIES.map(c => ({ value: c.key, label: c.label }))
const fleetRangeCount = computed(() => vehicleRangeCount(myFleetRange))
const fleetSheetCount = computed(() => myFleetAcquire.value.length + myFleetTypes.value.length
  + myFleetSizes.value.length + myFleetMfrs.value.length + myFleetRoles.value.length + fleetRangeCount.value
  + (itemsVehActive.value && myFleetConceptOnly.value ? 1 : 0))
const myFleetHasFilter = computed(() => !!(myFleetQuery.value.trim() || myFleetAcquire.value.length
  || myFleetTypes.value.length
  || myFleetSizes.value.length || myFleetMfrs.value.length || myFleetRoles.value.length || fleetRangeCount.value
  || (itemsVehActive.value && myFleetConceptOnly.value)))
const fleetFilters = computed(() => ({
  q: myFleetQuery.value.trim(), types: myFleetTypes.value, sizes: myFleetSizes.value,
  manufacturers: myFleetMfrs.value, roles: myFleetRoles.value, acquire: myFleetAcquire.value,
  conceptOnly: itemsVehActive.value && myFleetConceptOnly.value,
  // 範圍條件整份複製（讀到每一層，拉條改了才會重新查）
  priceOn: [...myFleetRange.priceOn],
  price: Object.fromEntries(Object.entries(myFleetRange.price).map(([k, r]) => [k, { ...r }])),
  scu: { ...myFleetRange.scu },
}))

function fleetOptions(pick, label, sortKey = o => o.label, base = []) {
  const seen = new Map(base.map(o => [o.value, o]))
  for (const row of fleet.value) {
    const v = row.vehicle
    if (!v) continue
    const value = pick(v)
    if (value === null || value === undefined || value === '' || seen.has(value)) continue
    seen.set(value, { value, label: label(v) })
  }
  return [...seen.values()].sort((a, b) => {
    const x = sortKey(a), y = sortKey(b)
    return typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'zh-Hant')
  })
}
const TYPE_ORDER = ['ship', 'ground', 'gravlev']
const myFleetTypeOptions = computed(() => fleetOptions(
  v => v.vehicle_type, v => vehicleTypeLabel(v.vehicle_type), o => TYPE_ORDER.indexOf(o.value),
  vehicleFacets.value.types))
const myFleetSizeOptions = computed(() => fleetOptions(
  v => (v.size_class === null || v.size_class === undefined ? '' : String(v.size_class)),
  v => vehicleSizeLabel(v.size_class), o => Number(o.value), vehicleSizeOptions.value))
const myFleetMfrOptions = computed(() => fleetOptions(
  v => v.manufacturer_code, v => manufacturerLabel(v.manufacturer_name, v.manufacturer_code),
  undefined, manufacturerOptions.value))
const myFleetRoleOptions = computed(() => groupRoleOptions(fleetOptions(
  v => v.role, v => vehicleRoleLabel(v.role, v.role_zh), undefined, vehicleFacets.value.roles)))

const filteredFleet = computed(() => {
  if (!myFleetHasFilter.value) return fleet.value
  const match = (selected, value) => !selected.length || selected.includes(value)
  const q = myFleetQuery.value.trim().toLowerCase()
  return fleet.value.filter(row => {
    const v = row.vehicle || {}
    if (q && ![row.name, v.name, v.name_zh, ...(row.unit_names || [])]
      .some(t => (t || '').toLowerCase().includes(q))) return false
    if (myFleetAcquire.value.length && !myFleetAcquire.value.some(a =>
      (a === 'buy' && v.uex_price?.buy_min) || (a === 'rent' && v.uex_price?.rent_min))) return false
    if (!vehicleInRanges(v, myFleetRange)) return false
    return match(myFleetTypes.value, v.vehicle_type)
      && match(myFleetSizes.value, v.size_class === null || v.size_class === undefined ? '' : String(v.size_class))
      && match(myFleetMfrs.value, v.manufacturer_code)
      && match(myFleetRoles.value, v.role)
  })
})
const myFleetSort = useTableSort(filteredFleet, { accessors: {
  name: r => r.vehicle?.name_zh || r.name,
  type: r => vehicleTypeLabel(r.vehicle?.vehicle_type) || null, size: r => r.vehicle?.size_class,
  manufacturer: r => manufacturerLabel(r.vehicle?.manufacturer_name, r.vehicle?.manufacturer_code) || null,
  role: r => vehicleRoleLabel(r.vehicle?.role, r.vehicle?.role_zh) || null,
  loadouts: r => r.loadout_links?.length || 0,
  cargo: r => r.vehicle?.cargo_capacity_scu || 0,
  usd: r => r.vehicle?.msrp || null,
  auec: r => r.vehicle?.uex_price?.buy_min || null,
  rent: r => r.vehicle?.uex_price?.rent_min || null,
  ratio: r => auecPerUsd(r.vehicle),
} })
const filteredFleetShipCount = computed(() =>
  filteredFleet.value.reduce((n, r) => n + (r.quantity || 0), 0))
// 載貨量合計（每款的貨艙 × 艘數）
const fleetScuOf = rows => rows.reduce((n, r) => n + (r.vehicle?.cargo_capacity_scu || 0) * (r.quantity || 0), 0)

function clearMyFleetFilters() {
  myFleetQuery.value = ''
  myFleetAcquire.value = []
  myFleetConceptOnly.value = false
  myFleetTypes.value = []
  myFleetSizes.value = []
  myFleetMfrs.value = []
  myFleetRoles.value = []
  Object.assign(myFleetRange, emptyVehicleRange())
}

// 艦隊操作失敗：一律走 toast（CLAUDE.md「結果訊息走 toast」）
const showFleetError = text => toast(text, 'danger')

async function loadFleet() {
  loadingFleet.value = true
  const res = await playerAuth.playerFetch('/player/fleet')
  loadingFleet.value = false
  if (!res) return
  const data = await res.json().catch(() => null)
  if (res.ok && data?.success) {
    fleet.value = data.data || []
    fleetMaxQuantity.value = data.max_quantity || 99
    fleetLoaded.value = true
  } else {
    showFleetError(data?.message || '讀取艦隊失敗，請稍後再試')
  }
}

async function updateFleetQuantity(row, event) {
  const input = event.target
  const qty = Math.trunc(Number(input.value))
  if (!Number.isFinite(qty) || qty < 1 || qty > fleetMaxQuantity.value) {
    input.value = row.quantity   // 不合法就還原，不送出
    showFleetError(`數量要介於 1 到 ${fleetMaxQuantity.value} 之間。`)
    return
  }
  await setFleetQuantity(row, qty, input)
}

/** 改數量（－／＋ 按鈕或輸入框）；改少時多出來那幾艘的區別名稱／配件網址後端會一起截掉 */
async function setFleetQuantity(row, qty, input = null) {
  if (qty < 1 || qty > fleetMaxQuantity.value || qty === row.quantity) return
  savingFleetId.value = row._id
  const res = await playerAuth.playerFetch(`/player/fleet/${row._id}`, {
    method: 'PUT', body: JSON.stringify({ quantity: qty }),
  })
  savingFleetId.value = ''
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) {
    row.quantity = qty
    if (row.unit_names?.length > qty) row.unit_names = row.unit_names.slice(0, qty)   // 後端也一起截掉
    if (row.unit_loadouts?.length > qty) await loadFleet()   // 配件網址合併要重算，直接重抓
  } else {
    if (input) input.value = row.quantity
    showFleetError(data?.message || '更新數量失敗，請稍後再試')
  }
}

/** 好幾艘時刪掉其中一艘（後面的往前補） */
async function removeFleetUnit(row, n) {
  const key = `unit:${row._id}:${n}`
  if (deletingKey.value) return
  deletingKey.value = key
  savingFleetId.value = row._id
  const res = await playerAuth.playerFetch(`/player/fleet/${row._id}/units/${n}`, { method: 'DELETE' })
  savingFleetId.value = ''
  deletingKey.value = ''
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) {
    loadoutEditId.value = ''
    if (confirmDeleteKey.value === key) confirmDeleteKey.value = ''
    await loadFleet()
  } else {
    showFleetError(data?.message || '刪除失敗，請稍後再試')
  }
}

/** 展開後的船艦資訊格子 */

function fleetInfoFields(v) {
  if (!v) return []
  const p = v.uex_price || {}
  return [
    { label: '類型', value: vehicleTypeLabel(v.vehicle_type) || '—' },
    { label: '尺寸', value: vehicleSizeLabel(v.size_class) || '—' },
    { label: '廠商', value: manufacturerLabel(v.manufacturer_name, v.manufacturer_code) || '—' },
    { label: '角色', value: vehicleRoleLabel(v.role, v.role_zh) || '—' },
    { label: '載貨', value: scuLabel(v.cargo_capacity_scu) },
    { label: '官網售價', value: fmtUsd(v.msrp) },
    { label: '遊戲內購買', value: p.buy_min ? `${fmtAuec(p.buy_min)} 起` : '—' },
    { label: 'aUEC／美金', value: fmtAuecPerUsd(auecPerUsd(v)) },
    { label: '租船', value: p.rent_min ? `${fmtAuec(p.rent_min)} 起` : '—' },
  ]
}

// ── 我的艦隊：列上直接顯示每一艘的配件網址；「編輯」跳出視窗設數量、每艘識別名稱與配件網址 ──
/** 列上要顯示的配件網址：每艘一組，好幾艘時按鈕前面標「識別名稱」或「第 n 艘」（舊資料只有 loadout_links 的算第 1 艘） */
function fleetUnitLoadouts(row) {
  const units = row.unit_loadouts?.length ? row.unit_loadouts : (row.loadout_links?.length ? [row.loadout_links] : [])
  return units.map((links, i) => ({
    n: i + 1, links: links || [],
    prefix: row.quantity > 1 ? (row.unit_names?.[i] || `第 ${i + 1} 艘`) : '',
  })).filter(u => u.links.length)
}
const fleetEditId = ref('')
const fleetEditRow = computed(() => fleet.value.find(r => r._id === fleetEditId.value) || null)
const fleetEditOpen = computed({
  get: () => !!fleetEditRow.value,
  set: (v) => { if (!v) { fleetEditId.value = ''; loadoutEditId.value = '' } },
})
function openFleetEdit(row) {
  loadoutEditId.value = ''
  confirmDeleteKey.value = ''
  fleetEditId.value = row._id
}

// 「詳細」展開的列（船艦資訊）
const openMyFleet = reactive(new Set())
function toggleMyFleet(id) {
  if (openMyFleet.has(id)) openMyFleet.delete(id)
  else openMyFleet.add(id)
}

function saveUnitNameFromInput(row, n) {
  const input = document.getElementById(`unit-name-${row._id}-${n}`)
  if (input) saveUnitName(row, n - 1, { target: input })
}

async function saveUnitName(row, index, event) {
  const input = event.target
  const value = input.value.trim()
  const names = Array.from({ length: row.quantity }, (_, i) => row.unit_names?.[i] || '')
  if (names[index] === value) { input.value = value; return }
  names[index] = value
  savingFleetId.value = row._id
  const res = await playerAuth.playerFetch(`/player/fleet/${row._id}`, {
    method: 'PUT', body: JSON.stringify({ unit_names: names }),
  })
  savingFleetId.value = ''
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) {
    while (names.length && !names[names.length - 1]) names.pop()
    row.unit_names = names
  } else {
    input.value = row.unit_names?.[index] || ''
    showFleetError(data?.message || '儲存區別名稱失敗，請稍後再試')
  }
}

// ── 我的艦隊：配件網址（設在每一艘上，公開給其他玩家，見 src/models/fleet.py 的 unit_loadouts）──
// loadoutEditId＝「登記 id:第幾艘」
const loadoutEditId = ref('')
const loadoutDraft = ref([])

function toggleLoadoutEdit(row, n) {
  const key = `${row._id}:${n}`
  if (loadoutEditId.value === key) {
    loadoutEditId.value = ''
    return
  }
  loadoutEditId.value = key
  loadoutDraft.value = (row.unit_loadouts?.[n - 1] || []).map(l => ({ label: l.label || '', url: l.url, public: !l.private }))
  if (!loadoutDraft.value.length) loadoutDraft.value.push({ label: '', url: '', public: true })
}

async function saveLoadouts(row, n) {
  // 整列都空白的直接略過
  const links = loadoutDraft.value
    .map(l => ({ label: (l.label || '').trim(), url: (l.url || '').trim(), private: l.public === false }))
    .filter(l => l.url || l.label)
  savingFleetId.value = row._id
  const res = await playerAuth.playerFetch(`/player/fleet/${row._id}`, {
    method: 'PUT', body: JSON.stringify({ unit_loadout: { unit: n, links } }),
  })
  savingFleetId.value = ''
  const data = res ? await res.json().catch(() => null) : null
  if (res?.ok && data?.success) {
    loadoutEditId.value = ''
    await loadFleet()
  } else {
    showFleetError(data?.message || '儲存配件網址失敗，請稍後再試')
  }
}

async function onFleetImported() {
  await loadFleet()   // 登記船艦資料的「已登記」標記跟著 fleetVehicleUuids 更新
}

async function removeFleet(row) {
  const key = `fleet:${row._id}`
  if (deletingKey.value) return
  deletingKey.value = key
  const res = await playerAuth.playerFetch(`/player/fleet/${row._id}`, { method: 'DELETE' })
  const data = res ? await res.json().catch(() => null) : null
  deletingKey.value = ''
  if (res?.ok && data?.success) {
    if (confirmDeleteKey.value === key) confirmDeleteKey.value = ''
    await loadFleet()   // 登記船艦資料的「已登記」標記跟著解除
  } else {
    showFleetError(data?.message || '刪除失敗，請稍後再試')
  }
}

// ── 工具列的展開區塊：同一個分頁一次只開一個，開了一個就收起其他的 ──
function exclusiveDrawers(refs) {
  refs.forEach((r, i) => watch(r, on => {
    if (on) refs.forEach((o, j) => { if (j !== i && o.value) o.value = false })
  }))
}
const warehouseDrawers = [historyOpen]
exclusiveDrawers(warehouseDrawers)
exclusiveDrawers([fleetDataOpen, fleetImportOpen])
const warehouseDrawerOpen = computed(() => warehouseDrawers.some(r => r.value))

onMounted(() => {
  scifiTheme.apply()      // 套用這位玩家自己存的配色（localStorage）
  trackStickyHeights()
  if (isGuest.value) {
    loadTabConfig()
  } else {
    loadPlayer()
    loadLocations()
    loadMyInventory()
    loadBlueprints()
  }
  // 直接以 ?tab=blueprints / ?tab=search&sub=blueprints 開場時補載
  loadForTab(activeTab.value, activeSub.value)
  if (legacyRewrite) syncUrl()   // 舊網址改寫成新的分頁
  if (openStockOnMount && !isGuest.value) stockWizardRef.value?.openNew()
})

onBeforeUnmount(() => {
  stickyObserver?.disconnect()
})

// 站內「到資料庫找這個」（例如維克洛的獎勵、需要的物品）：?find=名稱 帶進那個下層分頁的名稱搜尋，套用後從網址拿掉
// 帶進子元件的「找這個」：每次都是新物件（同一個名稱再點一次也會重新套用）
const mineralFind = ref(null)
const wikeloFind = ref(null)
watch(() => route.query.find, (f) => {
  if (!f) return
  const name = String(f)
  const sub = route.query.sub
  if (sub === 'data') itemDataFilter.q = name
  else if (sub === 'vehicles') myFleetQuery.value = name
  else if (sub === 'bpdata') bpFilterQuery.value = name
  else if (sub === 'minerals') mineralFind.value = { q: name, at: Date.now() }
  else if (sub === 'wikelo') wikeloFind.value = { q: name, at: Date.now() }
  const query = { ...route.query }
  delete query.find
  router.replace({ query })
}, { immediate: true })

// ── 資料庫的分享連結（composables/useUrlSync.js）：各分頁的搜尋條件記在網址上（前綴見 DB_URL_PREFIX），
// 列表自己的排序、頁碼、展開的那一筆由各列表元件記（url-prefix）。藍圖、艦船的搜尋卡跟艦長室共用，
// 只在資料庫那一頁顯示時才寫網址。預設值不寫（網址短一點）；預設開著的開關關掉時寫 0。
const dbPaneActive = computed(() => activeTab.value === 'items' && activePane.value in DB_URL_PREFIX)
async function copyDbLink() {
  await flushUrlNow()
  copyText(window.location.href, { okText: '已複製連結' })
}
useUrlSync('di_', {
  active: () => activeTab.value === 'items' && activeSub.value === 'data',
  read(q) {
    itemDataFilter.q = urlStr(q.q)
    itemDataFilter.types = urlArr(q.t)
    itemDataFilter.buyable = urlBool(q.buy)
    itemDataFilter.dismantlable = urlBool(q.dl)
    itemDataFilter.dismantle = urlArr(q.dm)
  },
  write: () => ({ q: itemDataFilter.q.trim(), t: itemDataFilter.types, buy: itemDataFilter.buyable,
    dl: itemDataFilter.dismantlable, dm: itemDataFilter.dismantle }),
})
useUrlSync('db_', {
  active: () => itemsBpActive.value,
  read(q) {
    bpFilterQuery.value = urlStr(q.q)
    myBpTypes.value = urlArr(q.t)
    bpHasMissionsOnly.value = urlBool(q.mis, true)
    itemsBpUnregisteredOnly.value = urlBool(q.unreg)
  },
  write: () => ({ q: bpFilterQuery.value.trim(), t: myBpTypes.value, mis: boolOff(bpHasMissionsOnly.value, true),
    unreg: itemsBpUnregisteredOnly.value }),
})
useUrlSync('dv_', {
  active: () => itemsVehActive.value,
  read(q) {
    myFleetQuery.value = urlStr(q.q)
    myFleetTypes.value = urlArr(q.t)
    myFleetSizes.value = urlArr(q.sz)
    myFleetMfrs.value = urlArr(q.mf)
    myFleetRoles.value = urlArr(q.rl)
    myFleetAcquire.value = urlArr(q.acq)
    myFleetConceptOnly.value = urlBool(q.concept)
    myFleetRange.priceOn = urlArr(q.cur).filter(k => k in myFleetRange.price)
    for (const k of Object.keys(myFleetRange.price)) if (q[`p_${k}`]) myFleetRange.price[k] = rangeIn(q[`p_${k}`])
    if (q.scu) myFleetRange.scu = rangeIn(q.scu)
  },
  write: () => ({
    q: myFleetQuery.value.trim(), t: myFleetTypes.value, sz: myFleetSizes.value, mf: myFleetMfrs.value,
    rl: myFleetRoles.value, acq: myFleetAcquire.value, concept: myFleetConceptOnly.value, cur: myFleetRange.priceOn,
    ...Object.fromEntries(myFleetRange.priceOn.map(k => [`p_${k}`, rangeOut(myFleetRange.price[k])])),
    scu: rangeOut(myFleetRange.scu),
  }),
})
useUrlSync('dm_', {
  active: () => activeTab.value === 'items' && activePane.value === 'missions',
  read(q) {
    Object.assign(msFilter, {
      q: urlStr(q.q), scopes: urlArr(q.t), systems: urlArr(q.sys), factions: urlArr(q.fac), legality: urlArr(q.legal),
      hasBlueprints: urlBool(q.bp, true), hasReward: urlBool(q.reward), repScopes: urlArr(q.rs), standings: urlArr(q.st),
      rep: q.rep ? rangeIn(q.rep) : { min: '', max: '' },
    })
  },
  write: () => ({
    q: msFilter.q.trim(), t: msFilter.scopes, sys: msFilter.systems, fac: msFilter.factions, legal: msFilter.legality,
    bp: boolOff(msFilter.hasBlueprints, true), reward: msFilter.hasReward, rs: msFilter.repScopes, st: msFilter.standings,
    rep: rangeOut(msFilter.rep),
  }),
})
</script>

<style scoped>
/* 沒登入點到會員功能分頁的登入提示 */
.stock-paste-raw { font-size: 1rem; color: var(--sf-text-muted); }
/* 工具網站分組（列的樣式在 scifi-theme.css 的 .sf-tree-*） */
.holder-ship { margin-bottom: .4rem; }
.myfleet-info {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr));
  gap: .3rem 1rem; margin-bottom: .6rem;
}
.myfleet-title { display: flex; align-items: center; gap: .75rem; min-width: 0; }
.myfleet-title__text { min-width: 0; }
.myfleet-img { max-width: 26rem; margin-bottom: .6rem; }
@media (max-width: 767.98px) {
  .myfleet-thumb { width: 5rem; }
}
.myfleet-info__item { display: flex; gap: .5rem; font-size: 1rem; min-width: 0; }
.myfleet-info__label { color: var(--sf-text-muted); white-space: nowrap; }
.myfleet-info__value { color: var(--sf-text-strong); font-weight: 600; }
.myfleet-qty { width: 9.5rem; }
.myfleet-detail { background: var(--sf-panel-2); }

/* 後台手寫的艦船說明（換行照原樣顯示） */
.vehicle-note { white-space: pre-line; }

.min-w-0 { min-width: 0; }
/* 配件網址編輯列：窄螢幕折行，網址欄可以縮（不撐破 390px） */
.loadout-label-input { flex: 1 1 8rem; max-width: 10rem; min-width: 0; width: auto; }
.loadout-url-input { flex: 1 1 12rem; min-width: 0; width: auto; }
/* 庫存紀錄在手機卡片裡：物品名稱當標題排最前面 */
.history-stack :deep(td.sf-stack__title) { order: -1; }
.my-bp-filter { min-width: 14rem; }
.alert-slide-enter-active { transition: all .2s ease; }
.alert-slide-enter-from   { opacity: 0; transform: translateY(-4px); }
.nav-tabs .nav-link { cursor: pointer; }
/* 艦隊搜尋卡：價格、貨物量各一個框（淡底、圓角），標題列左邊名稱、右邊貨幣選項 */
.fleet-box { display: flex; flex-direction: column; gap: .6rem; padding: .7rem .85rem;
  border: 1px solid var(--sf-border); border-radius: .6rem; background: rgba(var(--sf-accent-rgb), .04); }
.fleet-box__head { display: flex; align-items: center; justify-content: space-between; gap: .75rem; flex-wrap: wrap; }
.fleet-box__head > .msf-chips, .fleet-box__head > .multi-select-filter { flex: 0 1 auto; }
.fleet-box__title { font-size: var(--sf-fs-sm); font-weight: 800; color: var(--sf-text-strong); }
.fleet-range { display: flex; gap: .6rem; align-items: flex-start; }
.fleet-range + .fleet-range { padding-top: .6rem; border-top: 1px dashed var(--sf-border); }
.fleet-range__label { flex: 0 0 3.2rem; padding-top: .1rem; font-size: var(--sf-fs-sm); font-weight: 700; color: var(--sf-text-strong); }
.fleet-range > .srf { flex: 1 1 auto; min-width: 0; }
.tab-prefs { display: grid; grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr)); gap: .5rem 1rem; }
</style>
