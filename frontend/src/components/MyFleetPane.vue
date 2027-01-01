<!--
  艦長室 › 艦隊：工具列、共用搜尋卡（開登記視窗或在資料庫 › 艦船時 Teleport 過去）、我的艦隊列表。
  從 views/MyPlayerView.vue 拆出來（優化檢查 C5）：狀態與操作在 MyPlayerView／composables（useMyInventory、useMyBlueprintList、useMyFleet），
  這裡用 inject（myInventory／myBlueprints／myFleet＝各 composable 整包、myPlayerPage＝頁面共用值）拿同一份，範本照原樣。多根節點（不包外層 div）：搜尋卡維持是 .scifi-body（.sf-split）的直接子層。
-->
<template>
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
      <!-- 勾選：列表每款前面出現勾選框，上方出現設定標籤的操作列（components/FleetTagBatchBar.vue），
           下方操作列顯示勾選的總價 -->
      <button v-if="fleet.length" type="button" class="btn btn-sm btn-info" aria-label="勾選（設定標籤、看勾選的總價）"
        :aria-pressed="fleetPicking ? 'true' : 'false'" @click="fleetPicking ? stopFleetPicking() : startFleetPicking()">
        <i class="bi bi-check2-square me-1"></i><span class="sf-btn-text">{{ fleetPicking ? '結束勾選' : '勾選' }}</span>
      </button>
      <!-- 顯示方式：資料列／卡片（Y6；全站艦船列表共用一個設定，composables/useShipView.js） -->
      <ViewModeToggle v-model="shipView" class="ms-auto" />
    </div>

    <!-- 共用搜尋：同一組條件同時篩「我的艦隊」跟「登記船艦資料」（開視窗時用 Teleport 移進視窗） -->
    <Teleport defer :to="fleetCardTarget || '#fleet-modal-filters'" :disabled="!fleetCardTarget">
    <div class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <!-- 排版：第一列名稱＋類型＋取得方式，第二列尺寸／廠商／角色，第三列其他資料＋標籤（我的艦隊）或持有＋概念船（資料庫），
             第四列價格、貨物量兩個框並排 -->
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
            <!-- 取得方式：遊戲幣可買、可租、維克洛可換、官網商店販售中（多選取聯集；我的艦隊、資料庫都能用） -->
            <div class="col-12 col-md-6 col-lg-4">
              <label class="form-label small mb-1" for="myfleet-acquire">取得方式</label>
              <MultiSelectFilter id="myfleet-acquire" v-model="myFleetAcquire" :options="VEHICLE_ACQUIRE_OPTIONS"
                label="取得方式" placeholder="全部" block />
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
            <div class="col-12 col-md-4">
              <label class="form-label small mb-1" for="myfleet-feature">其他資料</label>
              <MultiSelectFilter id="myfleet-feature" v-model="myFleetFeatures" :options="VEHICLE_FEATURE_OPTIONS"
                label="其他資料" placeholder="全部" block />
            </div>
            <!-- 我的艦隊：每艘的標籤（遊戲幣、現金、自訂），有任一艘符合就列（登記船艦資料視窗裡不適用，不顯示） -->
            <div v-if="!itemsVehActive && !fleetDataOpen" class="col-12 col-md-8">
              <label class="form-label small mb-1" for="myfleet-tags">標籤</label>
              <MultiSelectFilter id="myfleet-tags" v-model="myFleetTags" :options="fleetTagOptions"
                label="標籤" placeholder="全部" block searchable />
            </div>
            <template v-else>
              <!-- 資料庫 › 艦船、登記船艦資料：跟自己的艦隊比對（要登入；各記各的，預設「未擁有」） -->
              <div v-if="!isGuest" class="col-12 col-md-4">
                <span class="form-label small mb-1 d-block">持有</span>
                <SfChoice id="myfleet-owned" v-model="fleetOwnedModel" :options="VEHICLE_OWNED_OPTIONS" label="持有" />
              </div>
              <!-- 只列 RSI 商店的概念／製作中船（遊戲內數值的條件對它們不套） -->
              <div class="col-12 col-md-4">
                <span class="form-label small mb-1 d-none d-md-block" aria-hidden="true">&nbsp;</span>
                <div class="sf-pills sf-pills--field">
                  <SfToggle v-model="myFleetConceptOnly">只顯示概念船</SfToggle>
                </div>
              </div>
              <!-- 購買地點：遊戲幣在選的星系／行星／地點買得到的 -->
              <BuyAreaFilter v-model="myFleetBuy" :areas="vehicleBuyAreas" />
              <!-- 換列：「只有這裡買得到」出現時，下面的價格、貨物量照樣並排 -->
              <div class="w-100 m-0 p-0"></div>
            </template>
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
        <!-- 標籤快速篩選（我的艦隊）：有用到的標籤直接列成彩色開關（跟下面的「標籤」多選是同一個條件，任一艘有就列） -->
        <div v-if="!itemsVehActive && !fleetDataOpen && usedTags.length" class="sf-pills mt-2" role="group" aria-label="標籤篩選">
          <span class="form-label small mb-0 me-1">標籤</span>
          <SfToggle v-for="t in usedTags" :key="t.tag" class="sf-tag" :style="tagStyle(t.tag)" :model-value="myFleetTags.includes(t.tag)"
            @update:model-value="v => toggleTagFilter(t.tag, v)">{{ t.tag }}<span class="sf-pill__count">{{ t.n }}</span></SfToggle>
        </div>
        <div v-if="fleet.length || myFleetHasFilter" class="d-flex flex-wrap align-items-center gap-2 mt-2">
          <span v-if="fleet.length && !itemsVehActive" class="small text-muted">
            <template v-if="myFleetHasFilter">符合 {{ filteredFleet.length }} 款、{{ filteredFleetShipCount }} 艘、{{ scuLabel(fleetScuOf(filteredFleet)) }}、{{ fleetUsdLabel(filteredFleet) }} · </template>
            共 {{ fleet.length }} 款、{{ fleetShipCount }} 艘、載貨 {{ scuLabel(fleetScuOf(fleet)) }}、{{ fleetUsdLabel(fleet) }}
          </span>
          <button v-if="myFleetHasFilter && !isPhone" type="button" class="btn btn-sm btn-warning ms-auto" @click="clearMyFleetFilters">清除篩選</button>
        </div>
        <!-- 依標籤分開的總價（現金＝官網價、遊戲幣＝目前最低買價）；有篩選時算符合的 -->
        <div v-if="fleet.length && !itemsVehActive && fleetTotals.length" class="small mt-2">
          <span class="text-muted me-2">{{ myFleetHasFilter ? '符合的總價' : '總價' }}</span>
          <FleetPriceTotals :items="fleetTotals" />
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
    <FleetTagBatchBar v-if="fleetPicking" v-model="batchTag" :options="fleetTagOptions" :picked-count="fleetPickedRows.length"
      :filtered-count="filteredFleet.length" :all-picked="filteredFleet.every(r => fleetPicked.has(r._id))"
      :has-filter="myFleetHasFilter" :max-len="fleetTagMaxLen" @enter="applyBatchTag('add')"
      @select-all="setFleetPicked([...fleetPicked, ...filteredFleet.map(r => r._id)])" @clear="setFleetPicked([])" />
    <SortSelect v-if="isPhone || shipView === 'cards'" class="mb-2" :sort="myFleetSort" :options="MY_FLEET_SORT_OPTIONS" />
    <!-- 卡片模式：VehicleCard（船圖＋重點欄位），「詳細」開跳出視窗 -->
    <VehicleCardGrid v-if="shipView === 'cards'">
      <VehicleCard v-for="row in myFleetSort.sorted.value" :key="row._id" :vehicle="cardVehicle(row)">
        <template #badges>
          <span class="sf-chip sf-chip--accent ms-1">× {{ row.quantity }}</span>
          <span v-for="t in fleetTagSummary(row)" :key="t.tag" class="sf-chip sf-tag ms-1" :style="tagStyle(t.tag)">{{ t.tag }}<template v-if="row.quantity > 1"> ×{{ t.n }}</template></span>
          <span v-if="row.superseded_by" class="sf-chip sf-chip--warn ms-1" :title="supersededTitle(row)">舊版資料</span>
          <span v-else-if="row.vehicle && row.vehicle.is_current === false" class="sf-tree-chip ms-1" title="目前遊戲版本的資料裡已經沒有這款">已下架</span>
        </template>
        <template #extra>
          <VehicleLoadoutLinks v-for="u in fleetUnitLoadouts(row)" :key="u.n" :links="u.links" :prefix="u.prefix"
            button-class="btn-loadout" hide-label />
        </template>
        <template #actions>
          <label v-if="fleetPicking" class="myfleet-pick myfleet-pick--card">
            <input class="form-check-input" type="checkbox" :checked="fleetPicked.has(row._id)"
              :aria-label="`勾選 ${row.vehicle?.name_zh || row.name}`" @change="toggleFleetPick(row._id)">
            <span>勾選</span>
          </label>
          <template v-if="confirmDeleteKey === `fleet:${row._id}`">
            <span class="small">確定刪除全部 {{ row.quantity }} 艘？</span>
            <button type="button" class="btn btn-sm btn-danger" :disabled="deletingKey === `fleet:${row._id}`" @click="removeFleet(row)">刪除</button>
            <button type="button" class="btn btn-sm btn-secondary" @click="confirmDeleteKey = ''">取消</button>
          </template>
          <template v-else>
            <button type="button" class="btn btn-sm btn-info" :aria-label="`編輯 ${row.vehicle?.name_zh || row.name}`" @click="openFleetEdit(row)">
              <i class="bi bi-pencil-square me-1"></i>編輯</button>
            <button type="button" class="btn btn-sm btn-info" aria-haspopup="dialog" @click="cardDetail = row">
              <i class="bi bi-info-circle me-1"></i>詳細</button>
            <CargoGridButton :fetcher="playerAuth.playerFetch" :vehicle-uuid="row.vehicle_uuid" :name="row.vehicle?.name_zh || row.name" />
            <button type="button" class="btn btn-sm btn-danger" :aria-label="`刪除 ${row.vehicle?.name_zh || row.name}（全部 ${row.quantity} 艘）`"
              @click="confirmDeleteKey = `fleet:${row._id}`"><i class="bi bi-trash me-1"></i>刪除</button>
          </template>
        </template>
      </VehicleCard>
    </VehicleCardGrid>
    <div v-else class="card scifi-card">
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
        <tr :class="{ 'myfleet-row--picked': fleetPicking && fleetPicked.has(row._id) }">
          <td class="ps-3 sf-stack__title">
            <div class="myfleet-title">
            <label v-if="fleetPicking" class="myfleet-pick">
              <input class="form-check-input" type="checkbox" :checked="fleetPicked.has(row._id)"
                :aria-label="`勾選 ${row.vehicle?.name_zh || row.name}`" @change="toggleFleetPick(row._id)">
            </label>
            <ShipImage :image="row.vehicle?.image" size="thumb" :alt="row.vehicle?.name_zh || row.name" class="myfleet-thumb" />
            <div class="myfleet-title__text">
            <span class="fw-semibold">{{ row.vehicle?.name_zh || row.name }}</span>
            <span v-if="row.vehicle?.system_note" class="sf-tree-chip ms-1" title="系統說明：同名變體的區別">{{ row.vehicle.system_note }}</span>
            <span v-if="row.superseded_by" class="sf-chip sf-chip--warn ms-1" :title="supersededTitle(row)">舊版資料</span>
            <span v-else-if="row.vehicle && row.vehicle.is_current === false"
              class="sf-tree-chip ms-1" title="目前遊戲版本的資料裡已經沒有這款">已下架</span>
            <span v-if="row.vehicle?.name_zh" class="sf-name__en">{{ row.name }}</span>
            <!-- 每艘的標籤：好幾艘時標幾艘（只有自己看得到） -->
            <div v-if="fleetTagSummary(row).length" class="myfleet-tags">
              <span v-for="t in fleetTagSummary(row)" :key="t.tag" class="sf-chip sf-tag" :style="tagStyle(t.tag)">{{ t.tag }}<template v-if="row.quantity > 1"> ×{{ t.n }}</template></span>
            </div>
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
          <td class="text-end text-nowrap" data-label="遊戲幣">{{ fmtAuec(fleetAuecPrice(row)) }}<i v-if="row.auec_price"
            class="bi bi-pin-angle ms-1 small" title="用編輯裡選的購買地點價格" aria-label="用選的購買地點價格"></i><BuyPlace :at="fleetAuecAt(row)" :cheaper="fleetAuecCheaper(row)" /></td>
          <td class="text-end text-nowrap d-none d-xl-table-cell" data-label="租用">{{ fmtAuec(row.vehicle?.uex_price?.rent_min) }}</td>
          <td class="text-end text-nowrap d-none d-xxl-table-cell" data-label="aUEC／美金">{{ fmtAuecPerUsd(auecPerUsd(row.vehicle)) }}</td>
          <td class="text-end" data-label="數量">{{ row.quantity }}</td>
          <!-- 常用的「編輯」「詳細」直接放，貨艙網格、刪除收進「更多」（手機卡片全部列出，見 components/RowActions.vue）；
               按了刪除後確認按鈕換到前面 -->
          <td class="text-end pe-3 sf-stack__actions">
            <RowActions :label="row.vehicle?.name_zh || row.name">
              <template v-if="confirmDeleteKey === `fleet:${row._id}`">
                <span>確定刪除全部 {{ row.quantity }} 艘？</span>
                <button type="button" class="btn btn-sm btn-danger" :disabled="deletingKey === `fleet:${row._id}`"
                  :aria-label="`確定刪除 ${row.vehicle?.name_zh || row.name}（全部 ${row.quantity} 艘）`" @click="removeFleet(row)">
                  <span v-if="deletingKey === `fleet:${row._id}`" class="spinner-border spinner-border-sm me-1"></span>刪除
                </button>
                <button type="button" class="btn btn-sm btn-secondary" :disabled="deletingKey === `fleet:${row._id}`"
                  @click="confirmDeleteKey = ''">取消</button>
              </template>
              <template v-else>
                <button type="button" class="btn btn-sm btn-info"
                  :aria-label="`編輯 ${row.vehicle?.name_zh || row.name}`" @click="openFleetEdit(row)">
                  <i class="bi bi-pencil-square me-1"></i>編輯
                </button>
                <button type="button" class="btn btn-sm btn-info"
                  :aria-expanded="openMyFleet.has(row._id) ? 'true' : 'false'" @click="toggleMyFleet(row._id)">
                  <i class="bi me-1" :class="openMyFleet.has(row._id) ? 'bi-chevron-up' : 'bi-chevron-down'"></i>詳細
                </button>
              </template>
              <template #more>
                <!-- 有貨物網格資料的船：跳出視窗看 3D 貨艙網格 -->
                <CargoGridButton :fetcher="playerAuth.playerFetch" :vehicle-uuid="row.vehicle_uuid"
                  :name="row.vehicle?.name_zh || row.name" />
                <button v-if="confirmDeleteKey !== `fleet:${row._id}`" type="button" class="btn btn-sm btn-danger"
                  :aria-label="`刪除 ${row.vehicle?.name_zh || row.name}（全部 ${row.quantity} 艘）`"
                  @click="confirmDeleteKey = `fleet:${row._id}`"><i class="bi bi-trash me-1"></i>刪除</button>
              </template>
            </RowActions>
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
    <!-- 勾選：已勾選幾款、勾選的總價＋加上／移除標籤＋完成（sf-sticky-bar：手機固定在底部；桌機黏在列表下緣） -->
    <div v-if="fleetPicking" class="card scifi-card sf-search mt-3 myfleet-tagbar sf-sticky-bar">
      <div class="card-body">
        <div class="d-flex flex-wrap align-items-center gap-2">
          <span class="fw-semibold">已勾選 {{ fleetPickedRows.length }} 款、{{ fleetPickedShips }} 艘</span>
          <FleetPriceTotals v-if="pickedTotals.length" :items="pickedTotals" class="small" />
          <span v-else-if="fleetPickedRows.length" class="small">{{ fleetUsdLabel(fleetPickedRows) }}</span>
          <span v-if="batchTag" class="sf-chip mb-0">{{ batchTag }}</span>
          <span class="flex-grow-1"></span>
          <button type="button" class="btn btn-sm btn-success" :disabled="!batchReady" @click="applyBatchTag('add')">
            <span v-if="fleetTagBusy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
            <i v-else class="bi bi-plus-lg me-1"></i>加上標籤</button>
          <button type="button" class="btn btn-sm btn-danger" :disabled="!batchReady" @click="applyBatchTag('remove')">
            <i class="bi bi-dash-lg me-1"></i>移除標籤</button>
          <button type="button" class="btn btn-sm btn-primary" @click="stopFleetPicking"><i class="bi bi-check-lg me-1"></i>完成</button>
        </div>
      </div>
    </div>
    </template>
    <!-- 卡片模式的「詳細」：跟資料列展開的內容一樣 -->
    <Teleport to="body">
      <div class="scifi-page myfleet-host">
        <SfModal id="myfleet-card-detail" :open="!!cardDetail" :title="cardDetail ? (cardDetail.vehicle?.name_zh || cardDetail.name) : ''"
          icon="bi bi-rocket-takeoff" width="1000px" @update:open="v => { if (!v) cardDetail = null }">
          <template v-if="cardDetail">
            <ShipImage v-if="cardDetail.vehicle?.image" :image="cardDetail.vehicle.image" size="medium"
              :alt="cardDetail.vehicle?.name_zh || cardDetail.name" credit class="myfleet-img" />
            <div class="myfleet-info">
              <div v-for="f in fleetInfoFields(cardDetail.vehicle)" :key="f.label" class="myfleet-info__item">
                <span class="myfleet-info__label">{{ f.label }}</span>
                <span class="myfleet-info__value">{{ f.value }}</span>
              </div>
            </div>
            <div v-if="cardDetail.vehicle?.note" class="sf-tree-info vehicle-note">{{ cardDetail.vehicle.note }}</div>
            <VehicleStatsPanel v-if="cardDetail.vehicle_uuid" :vehicle-uuid="cardDetail.vehicle_uuid" :fetcher="playerAuth.playerFetch" />
          </template>
        </SfModal>
      </div>
    </Teleport>
    </div>
  </div>
</template>

<script setup>
import BuyPlace from '@/components/BuyPlace.vue'
import FleetPriceTotals from '@/components/FleetPriceTotals.vue'
import { computed, inject, ref } from 'vue'
import BuyAreaFilter from '@/components/BuyAreaFilter.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfToggle from '@/components/SfToggle.vue'
import SfChoice from '@/components/SfChoice.vue'
import { VEHICLE_FEATURE_OPTIONS, VEHICLE_OWNED_OPTIONS } from '@/utils/uexCommodity'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import ShipImage from '@/components/ShipImage.vue'
import VehicleLoadoutLinks from '@/components/VehicleLoadoutLinks.vue'
import MfrTag from '@/components/MfrTag.vue'
import CargoGridButton from '@/components/CargoGridButton.vue'
import RowActions from '@/components/RowActions.vue'
import VehicleStatsPanel from '@/components/VehicleStatsPanel.vue'
import VehicleCard from '@/components/VehicleCard.vue'
import VehicleCardGrid from '@/components/VehicleCardGrid.vue'
import ViewModeToggle from '@/components/ViewModeToggle.vue'
import SfModal from '@/components/SfModal.vue'
import FleetTagBatchBar from '@/components/FleetTagBatchBar.vue'
import { tagStyle, toggleIn } from '@/utils/tagColor'
import { useShipView } from '@/composables/useShipView'

// 顯示方式（資料列／卡片，全站艦船列表共用）與卡片模式的「詳細」視窗
const shipView = useShipView()
const cardDetail = ref(null)
// 卡片用的載具資料：主檔對不到時用登記的名稱；遊戲幣價格跟列表一樣，選了購買地點就用那裡的
const cardVehicle = row => ({ ...(row.vehicle || {}), name: row.vehicle?.name || row.name,
  uex_price: { ...row.vehicle?.uex_price, buy_min: fleetAuecPrice(row), buy_at: fleetAuecAt(row), cheaper: fleetAuecCheaper(row) } })


const {
  fleetCardTarget,
} = inject('myBlueprints')
const {
  loadFleet, myFleetQuery, fleetSheetCount, clearMyFleetFilters, myFleetTypes, myFleetTypeOptions,
  myFleetAcquire, myFleetFeatures, myFleetBuy, fleetOwnedModel, myFleetTags, fleetTagOptions, fleetTagSummary, myFleetConceptOnly, myFleetSizes, myFleetSizeOptions, myFleetMfrs, myFleetMfrOptions,
  myFleetRoles, myFleetRoleOptions, myFleetRange, PRICE_CURRENCY_OPTIONS, fleet, myFleetHasFilter,
  filteredFleet, filteredFleetShipCount, fleetScuOf, fleetUsdLabel, fleetShipCount, loadingFleet,
  fleetLoaded, myFleetSort, fleetUnitLoadouts, openFleetEdit, openMyFleet, toggleMyFleet, removeFleet,
  fleetInfoFields, fleetPicking, fleetPicked, fleetPickedRows, fleetPickedShips, fleetTagBusy, fleetTagMaxLen,
  setFleetPicked, toggleFleetPick, startFleetPicking, stopFleetPicking, batchFleetTag, fleetPriceTotals, fleetAuecPrice, fleetAuecAt, fleetAuecCheaper,
} = inject('myFleet')
const {
  fleetDataOpen, fleetImportOpen, itemsVehActive, VEHICLE_ACQUIRE_OPTIONS, PRICE_CURRENCIES, SCU_RANGE,
  scuLabel, isPhone, MY_FLEET_SORT_OPTIONS, vehicleTypeLabel, vehicleSizeLabel, vehicleRoleLabel, fmtUsd,
  fmtAuec, fmtAuecPerUsd, auecPerUsd, playerAuth, confirmDeleteKey, deletingKey, isGuest, activePane, vehicleBuyAreas,
} = inject('myPlayerPage')

// 依標籤分開的總價：整個艦隊（有篩選時算符合的）、勾選的
const fleetTotals = computed(() => fleetPriceTotals(myFleetHasFilter.value ? filteredFleet.value : fleet.value))
const pickedTotals = computed(() => fleetPriceTotals(fleetPickedRows.value))

// 標籤快速篩選：有用到的標籤＋幾艘有（照標籤選項的順序：內建在前、用得多的在前）
const usedTags = computed(() => fleetTagOptions.value.filter(o => o.count).map(o => ({ tag: o.value, n: o.count })))
function toggleTagFilter(tag, on) {
  myFleetTags.value = toggleIn(myFleetTags.value, tag, on)
}
// 舊版資料（補充船被 Wiki 用另一筆收錄，兩筆都有登記）：提示新的那筆叫什麼
function supersededTitle(row) {
  const next = fleet.value.find(r => r.vehicle_uuid === row.superseded_by)
  const name = next ? (next.vehicle?.name_zh || next.name) : ''
  return `這筆是舊的補充資料${name ? `，新的資料是「${name}」` : ''}`
}

// 勾選設定標籤：上方卡片選的標籤（FleetTagBatchBar v-model），下方 sf-sticky-bar 按加上／移除
const batchTag = ref('')
const batchReady = computed(() => !!batchTag.value && fleetPickedRows.value.length > 0 && !fleetTagBusy.value)
async function applyBatchTag(action) {
  if (!batchReady.value) return
  // 自訂（輸入）的標籤套用後清掉輸入；選現有的維持選取，方便接著移除或換別批船
  const typed = !fleetTagOptions.value.some(o => o.value === batchTag.value)
  if (await batchFleetTag(batchTag.value, action) && typed) batchTag.value = ''
}
</script>

<style scoped>
.myfleet-info {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr));
  gap: .3rem 1rem; margin-bottom: .6rem;
}
.myfleet-title { display: flex; align-items: center; gap: .75rem; min-width: 0; }
/* 勾選框：整塊 44px 可點 */
.myfleet-pick { display: inline-flex; align-items: center; justify-content: center; gap: .35rem; min-width: 44px; min-height: 44px;
  margin: 0; cursor: pointer; flex: none; }
.myfleet-pick .form-check-input { width: 1.25rem; height: 1.25rem; margin: 0; cursor: pointer; }
.myfleet-pick--card { margin-right: auto; font-size: var(--sf-fs-sm); }
.myfleet-row--picked > td { background: rgba(var(--bs-info-rgb), .12); }
/* 手機上 .sf-sticky-bar 由 scifi-theme.css 固定在底部，這裡只管桌機／平板 */
@media (min-width: 768px) {
  .myfleet-tagbar { position: sticky; bottom: .5rem; z-index: 10; }
}
.myfleet-title__text { min-width: 0; }
.myfleet-img { max-width: 26rem; margin-bottom: .6rem; }
@media (max-width: 767.98px) {
  .myfleet-thumb { width: 5rem; }
}
.myfleet-info__item { display: flex; gap: .5rem; font-size: var(--sf-fs-base); min-width: 0; }
.myfleet-info__label { color: var(--sf-text-muted); white-space: nowrap; }
.myfleet-info__value { color: var(--sf-text-strong); font-weight: 600; }
.myfleet-detail { background: var(--sf-panel-2); }
.myfleet-tags { display: flex; flex-wrap: wrap; gap: .25rem; margin-top: .15rem; }

/* 後台手寫的艦船說明（換行照原樣顯示） */
.vehicle-note { white-space: pre-line; }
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
</style>
