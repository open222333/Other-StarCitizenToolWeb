<!--
  玩家頁「艦隊 › 登記船艦資料」：瀏覽載具主檔＋登記到「我的艦隊」（原本的「批量登記」併進來）。

  篩選用「艦隊」分頁頂端的共用搜尋卡（MyPlayerView 傳進 filters：{ q, types, sizes, manufacturers, roles,
  acquire（取得方式：buy 遊戲幣可買／rent 可租／wikelo 維克洛可換／store 官網商店販售中）、
  buyArea（購買地點，購買價只算那裡的）、features（其他資料：loaner／cargo_grid／loadout）、owned（'1' 已擁有／'0' 未擁有，要登入）、conceptOnly（只顯示概念船）}），
  跟「我的艦隊」同一組條件。資料是 GET /item/vehicles?with_prices=1（後端分頁），每筆帶 uex_price
  （遊戲內最低購買價／租船價與地點數）；官網現金價是 msrp（美金）。

  每一列：勾選框（批量登記）＋船名、類型、尺寸、廠商、角色、價格＋「登記」按鈕（登記 1 艘）。
  點船名展開：載員、貨艙、質量、價格＋解包船體數值（components/VehicleStatsPanel.vue）＋購買／租船地點（components/VehiclePriceDetail.vue）。
  已經在我的艦隊裡的標「已登記」且不能再勾／再登記——要多登記幾艘請到我的艦隊改數量；
  後端也會再擋一次（Fleet.bulk_create_for_player）。已登記清單由父層傳進來（registeredUuids，
  就是我的艦隊的 vehicle_uuid），登記完 emit('registered') 讓父層重抓艦隊。
  列表上方「登記時加上標籤」（tagOptions 有給才出現）：選的標籤在「登記」與批量登記時每一艘都加上（/player/fleet/bulk 的 tags）。
  列表外觀跟「我的艦隊」一致：卡片＋hover 表格＋表頭排序，「詳細」展開船艦資訊與價格（手機是底部面板）。
  概念船（is_concept，RSI 商店有、遊戲裡還沒有，後端接在列表最後，見 src/models/ccu.py 的 concept_ships）：
  標「概念船」／「製作中」，只有美金價與「船價」（上架紀錄），沒有遊戲內數值、不能勾選登記；
  名稱下面列 RSI 官方借用船清單對到的借用船（loaner，同步項目「借用船」）。
  船圖（待辦 Y4、Y6）：每筆帶 image（排程「艦船圖片」，src/ship_images.py），資料列在船名左邊放縮圖；
  右上「資料列／卡片」切換（ViewModeToggle，全站共用一個設定，composables/useShipView.js），
  卡片模式是大一點的船圖＋船名、廠商、角色、尺寸、貨艙、價格，「詳細」開跳出視窗（VehicleDetailBody 共用）。
  排序、篩選、分頁、勾選登記兩種顯示共用。
  加入比較：每艘的「比較」按鈕加入／移除（最多 4 艘，composables/useShipCompare.js，記在這台瀏覽器），
  上方「比較（N）」打開 ShipCompareModal 並排看規格、價格與解包船體數值。
-->
<template>
  <!-- 換頁載入中保留舊的列（只變淡），不讓頁面瞬間變短；變短會讓瀏覽器把畫面捲到下面去 -->
  <div ref="rootEl" class="sf-scroll-anchor" :class="{ 'sf-list-loading': loading }">

    <SfState :skeleton="8" :loading="loading && !rows.length" :error="loadFailed ? '讀取船艦資料失敗。' : ''" :empty="!rows.length"
      empty-text="沒有符合條件的船艦。" @retry="reload(offset)">
      <!-- 列表外觀跟「我的艦隊」一致：卡片＋hover 表格＋表頭排序（後端排序）；第一欄勾選（批量登記），最後一欄「詳細」「登記」 -->
      <div class="vdb-bar">
        <SortSelect v-if="isPhone || viewMode === 'cards'" :sort="sort" :options="SORT_OPTIONS" />
        <label v-if="canRegister && viewMode === 'cards' && selectableRows.length" class="vdb-pick-all">
          <input class="form-check-input" type="checkbox" :checked="allSelectableChecked"
            :indeterminate.prop="someSelectableChecked && !allSelectableChecked" @change="togglePage($event.target.checked)">
          全選本頁</label>
        <button type="button" class="btn btn-sm btn-primary ms-auto vdb-compare-btn" :disabled="!compare.ships.value.length"
          @click="compareOpen = true">
          <i class="bi bi-distribute-horizontal me-1"></i>比較（{{ compare.ships.value.length }}）</button>
        <ViewModeToggle v-model="viewMode" />
      </div>
      <!-- 登記時加上的標籤（「登記」按鈕與批量登記都套用；每一艘都加，見 /player/fleet/bulk 的 tags） -->
      <div v-if="canRegister && regTagOptions.length" class="sf-pills vdb-regtags" role="group" aria-label="登記時加上的標籤">
        <span class="form-label small mb-0 me-1">登記時加上標籤</span>
        <SfToggle v-for="o in regTagOptions" :key="o.value" class="sf-tag" :style="tagStyle(o.value)"
          :model-value="regTags.includes(o.value)" @update:model-value="v => toggleRegTag(o.value, v)">{{ o.label }}</SfToggle>
        <input v-model="regTagDraft" type="text" class="form-control form-control-sm vdb-regtag-input" :maxlength="tagMaxLen"
          placeholder="自訂標籤" aria-label="登記時加上的自訂標籤" @keydown.enter.prevent="addRegTag">
        <button type="button" class="btn btn-sm btn-success text-nowrap" :disabled="!regTagDraft.trim()" @click="addRegTag">
          <i class="bi bi-plus-lg me-1"></i>加入</button>
      </div>
      <p v-if="looseMatch" class="small text-muted mb-2 sf-loose-note"><i class="bi bi-info-circle me-1"></i>沒有以這些字開頭的名稱，以下是名稱中間含有這串字的結果。</p>
      <div v-if="viewMode === 'rows'" class="card scifi-card">
      <div class="card-body p-0">
      <div style="overflow-x: auto">
      <table class="table table-hover align-middle mb-0 sf-stack">
        <thead class="table-light">
          <tr>
            <th v-if="canRegister" class="ps-3 vdb-check-col">
              <input class="form-check-input" type="checkbox" aria-label="全選本頁"
                :checked="allSelectableChecked" :indeterminate.prop="someSelectableChecked && !allSelectableChecked"
                :disabled="!selectableRows.length" @change="togglePage($event.target.checked)">
            </th>
            <SortTh :sort="sort" field="name" :class="{ 'ps-3': !canRegister }">船艦</SortTh>
            <th v-if="cols.show('type')" class="d-none d-md-table-cell">類型</th>
            <SortTh v-if="cols.show('size')" :sort="sort" field="size_class" class="d-none d-lg-table-cell">尺寸</SortTh>
            <th v-if="cols.show('manufacturer')" class="d-none d-lg-table-cell">廠商</th>
            <th v-if="cols.show('role')" class="d-none d-xl-table-cell">角色</th>
            <SortTh v-if="cols.show('cargo')" :sort="sort" field="cargo_capacity_scu" class="text-end">載貨</SortTh>
            <SortTh v-if="cols.show('msrp')" :sort="sort" field="msrp" class="text-end">美金</SortTh>
            <SortTh v-if="cols.show('auec')" :sort="sort" field="auec" class="text-end">遊戲幣</SortTh>
            <SortTh v-if="cols.show('rent')" :sort="sort" field="rent" class="text-end d-none d-xl-table-cell">租用</SortTh>
            <SortTh v-if="cols.show('auec_per_usd')" :sort="sort" field="auec_per_usd" class="text-end d-none d-xxl-table-cell">aUEC／美金</SortTh>
            <th class="pe-3"></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="v in rows" :key="v._id">
          <tr :class="{ 'is-registered': isRegistered(v) }">
            <td v-if="canRegister" class="ps-3 sf-stack__check vdb-check-col">
              <input v-if="!v.is_concept" class="form-check-input" type="checkbox" :checked="selected.has(v._id)"
                :disabled="isRegistered(v)" :aria-label="`勾選 ${v.name_zh || v.name}`"
                @change="toggleOne(v._id, $event.target.checked)">
            </td>
            <td class="sf-stack__title" :class="{ 'ps-3': !canRegister }">
              <div class="vdb-title">
              <ShipImage :image="v.image" size="thumb" :alt="v.name_zh || v.name" class="vdb-thumb" />
              <div class="vdb-title__text">
              <span class="sf-name">
                <span class="fw-semibold">{{ v.name_zh || v.name }}</span>
                <span v-if="v.system_note" class="sf-tree-chip ms-1" title="系統說明：同名變體的區別">{{ v.system_note }}</span>
                <span v-if="isRegistered(v)" class="sf-chip sf-chip--ok ms-1">已登記</span>
                <span v-if="v.is_concept" class="sf-chip sf-chip--accent ms-1"
                  :title="v.concept_status === 'production' ? 'RSI 商店標示製作中，遊戲裡還沒有' : 'RSI 商店標示概念階段，遊戲裡還沒有'">
                  {{ v.concept_status === 'production' ? '製作中' : '概念船' }}</span>
                <span v-if="v.production_status === 'in-concept' && !v.is_concept" class="sf-chip sf-chip--accent ms-1"
                  title="Wiki 標示概念階段，遊戲裡可能還開不了">概念階段</span>
                <span v-if="v.name_zh" class="sf-name__en">{{ v.name }}</span>
              </span>
              <!-- 概念船：RSI 官方借用船清單（買了先借這些船飛，src/models/ship_loaner.py） -->
              <div v-if="v.loaner?.loaners?.length" class="vdb-loaner">
                <i class="bi bi-arrow-left-right me-1" aria-hidden="true"></i>借用船：{{ v.loaner.loaners.map(l => l.name_zh || l.name).join('、') }}
              </div>
              </div>
              </div>
            </td>
            <!-- 手機／平板藏次要欄位（「詳細」裡都看得到；手機卡片照樣顯示） -->
            <td v-if="cols.show('type')" class="d-none d-md-table-cell text-nowrap" data-label="類型">{{ vehicleTypeLabel(v.vehicle_type) || '—' }}</td>
            <td v-if="cols.show('size')" class="d-none d-lg-table-cell" data-label="尺寸">{{ vehicleSizeLabel(v.size_class) || '—' }}</td>
            <td v-if="cols.show('manufacturer')" class="d-none d-lg-table-cell" data-label="廠商"><MfrTag :name="v.manufacturer_name" :code="v.manufacturer_code" /></td>
            <td v-if="cols.show('role')" class="d-none d-xl-table-cell" data-label="角色">{{ vehicleRoleLabel(v.role, v.role_zh) || '—' }}</td>
            <td v-if="cols.show('cargo')" class="text-end text-nowrap" data-label="載貨">{{ v.cargo_capacity_scu ? `${fmtNum(v.cargo_capacity_scu)} SCU` : '—' }}</td>
            <td v-if="cols.show('msrp')" class="text-end text-nowrap" data-label="美金">{{ fmtUsd(v.msrp) }}</td>
            <td v-if="cols.show('auec')" class="text-end text-nowrap" data-label="遊戲幣">{{ fmtAuec(v.uex_price?.buy_min) }}<BuyPlace :at="v.uex_price?.buy_at" :cheaper="v.uex_price?.cheaper" /></td>
            <td v-if="cols.show('rent')" class="text-end text-nowrap d-none d-xl-table-cell" data-label="租用">{{ fmtAuec(v.uex_price?.rent_min) }}</td>
            <td v-if="cols.show('auec_per_usd')" class="text-end text-nowrap d-none d-xxl-table-cell" data-label="aUEC／美金">{{ fmtAuecPerUsd(auecPerUsd(v)) }}</td>
            <td v-if="v.is_concept" class="text-end text-nowrap pe-3 sf-stack__actions">
              <ShipPriceButton :fetcher="fetcher" :price-key="v.price_key" :name="v.name_zh || v.name" />
            </td>
            <!-- 常用的「詳細」「登記」直接放，其他收進「更多」（手機卡片全部列出，見 components/RowActions.vue） -->
            <td v-else class="text-end pe-3 sf-stack__actions">
              <RowActions :label="v.name_zh || v.name">
                <button type="button" class="btn btn-sm btn-info" :aria-expanded="openId === v._id ? 'true' : 'false'"
                  @click="openId = openId === v._id ? '' : v._id">
                  <i class="bi me-1" :class="openId === v._id ? 'bi-chevron-up' : 'bi-chevron-down'"></i>詳細
                </button>
                <button v-if="canRegister && !isRegistered(v)" type="button" class="btn btn-sm btn-success"
                  :disabled="submitting" :aria-label="`登記 ${v.name_zh || v.name} 到我的艦隊`" @click="register([v._id], 1)">
                  <i class="bi bi-plus-lg me-1"></i>登記
                </button>
                <template #more>
                  <WishlistButton kind="vehicle" :ref-id="v._id" :name="v.name_zh || v.name" />
                  <button type="button" class="btn btn-sm" :class="compare.has(v._id) ? 'btn-primary' : 'btn-info'"
                    :aria-pressed="compare.has(v._id) ? 'true' : 'false'" @click="toggleCompare(v)">
                    <i class="bi me-1" :class="compare.has(v._id) ? 'bi-check-lg' : 'bi-distribute-horizontal'"></i>{{ compare.has(v._id) ? '已加入比較' : '加入比較' }}
                  </button>
                  <ShipPriceButton :fetcher="fetcher" :vehicle-uuid="v._id" :name="v.name_zh || v.name" />
                  <DefaultLoadoutButton :fetcher="fetcher" :vehicle-uuid="v._id" :name="v.name_zh || v.name" />
                  <CargoGridButton :fetcher="fetcher" :vehicle-uuid="v._id" :name="v.name_zh || v.name" />
                  <WikeloButton :uuids="[v._id]" :names="wikeloNames(v)" :name="v.name_zh || v.name" />
                  <SourceDataButton v-if="v.has_alt" kind="vehicle" :doc-id="v._id" :name="v.name_zh || v.name" :fetcher="fetcher" />
                </template>
              </RowActions>
            </td>
          </tr>
          <tr v-if="openId === v._id" class="sf-stack__detail">
            <!-- colspan 跟 thead 欄數一致（12）；手機上這一列變成底部面板 -->
            <td colspan="12" class="vdb-detail">
              <div class="sf-sheet__head sf-stack__sheet-head">
                <h3 class="sf-sheet__title">{{ v.name_zh || v.name }}</h3>
                <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="openId = ''"><i class="bi bi-x-lg"></i></button>
              </div>
              <!-- 大圖＋欄位＋解包船體數值（VehicleStatsPanel）＋購買／租船地點（VehiclePriceDetail），見 VehicleDetailBody -->
              <VehicleDetailBody :vehicle="v" :fields="infoFields(v)" :fetcher="fetcher" />
            </td>
          </tr>
          </template>
        </tbody>
      </table>
      </div>
      </div>
      </div>

      <!-- 卡片模式：一艘一張卡（船圖＋重點欄位＋按鈕），寬螢幕自動多欄、手機一列 1～2 張 -->
      <VehicleCardGrid v-else>
        <VehicleCard v-for="v in rows" :key="v._id" :vehicle="v" :dim="isRegistered(v)">
          <template #overlay>
            <label v-if="canRegister && !v.is_concept" class="vdb-card__check">
              <input class="form-check-input" type="checkbox" :checked="selected.has(v._id)" :disabled="isRegistered(v)"
                :aria-label="`勾選 ${v.name_zh || v.name}`" @change="toggleOne(v._id, $event.target.checked)">
            </label>
          </template>
          <template #badges>
            <span v-if="isRegistered(v)" class="sf-chip sf-chip--ok ms-1">已登記</span>
            <span v-if="v.is_concept" class="sf-chip sf-chip--accent ms-1">{{ v.concept_status === 'production' ? '製作中' : '概念船' }}</span>
            <span v-if="v.production_status === 'in-concept' && !v.is_concept" class="sf-chip sf-chip--accent ms-1"
              title="Wiki 標示概念階段，遊戲裡可能還開不了">概念階段</span>
          </template>
          <template #extra>
            <div v-if="v.loaner?.loaners?.length" class="vdb-loaner">
              <i class="bi bi-arrow-left-right me-1" aria-hidden="true"></i>借用船：{{ v.loaner.loaners.map(l => l.name_zh || l.name).join('、') }}
            </div>
          </template>
          <template #actions>
            <ShipPriceButton v-if="v.is_concept" :fetcher="fetcher" :price-key="v.price_key" :name="v.name_zh || v.name" />
            <template v-else>
              <WikeloButton :uuids="[v._id]" :names="wikeloNames(v)" :name="v.name_zh || v.name" />
              <DefaultLoadoutButton :fetcher="fetcher" :vehicle-uuid="v._id" :name="v.name_zh || v.name" />
              <CargoGridButton :fetcher="fetcher" :vehicle-uuid="v._id" :name="v.name_zh || v.name" />
              <ShipPriceButton :fetcher="fetcher" :vehicle-uuid="v._id" :name="v.name_zh || v.name" />
              <WishlistButton kind="vehicle" :ref-id="v._id" :name="v.name_zh || v.name" />
              <button type="button" class="btn btn-sm" :class="compare.has(v._id) ? 'btn-primary' : 'btn-info'"
                :aria-pressed="compare.has(v._id) ? 'true' : 'false'" @click="toggleCompare(v)">
                <i class="bi me-1" :class="compare.has(v._id) ? 'bi-check-lg' : 'bi-distribute-horizontal'"></i>{{ compare.has(v._id) ? '已加入比較' : '加入比較' }}</button>
              <button type="button" class="btn btn-sm btn-info" @click="cardDetail = v">
                <i class="bi bi-info-circle me-1"></i>詳細</button>
              <button v-if="canRegister && !isRegistered(v)" type="button" class="btn btn-sm btn-success"
                :disabled="submitting" :aria-label="`登記 ${v.name_zh || v.name} 到我的艦隊`" @click="register([v._id], 1)">
                <i class="bi bi-plus-lg me-1"></i>登記</button>
            </template>
          </template>
        </VehicleCard>
      </VehicleCardGrid>
      <!-- 總數未知（只打關鍵字時）：SfPager 用 count／has-more 判斷下一頁 -->
      <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading"
        :count="rows.length" :has-more="hasNext" @page="goPage" />
    </SfState>

    <!-- 卡片模式的「詳細」：跳出視窗（移到 body，避免被外層「登記船艦資料」視窗裁掉） -->
    <Teleport to="body">
      <SfModal :id="`${uid}-detail`" :open="!!cardDetail" :title="cardDetail ? (cardDetail.name_zh || cardDetail.name) : ''"
        icon="bi bi-rocket-takeoff" width="1100px" @update:open="v => { if (!v) cardDetail = null }">
        <VehicleDetailBody v-if="cardDetail" :vehicle="cardDetail" :fields="infoFields(cardDetail)" :fetcher="fetcher" />
      </SfModal>
    </Teleport>

    <ShipCompareModal v-model:open="compareOpen" :fetcher="fetcher" />

    <!-- ── 批量登記列（有勾選才出現；勾選跨頁保留）──────────────── -->
    <!-- sf-sticky-bar：手機上固定在畫面底部 -->
    <div v-if="canRegister && selected.size" class="card scifi-card sf-search mt-3 vdb-submit sf-sticky-bar">
      <div class="card-body">
        <div class="d-flex flex-wrap align-items-center gap-2">
          <span class="fw-semibold">已選 {{ selected.size }} 款</span>
          <button type="button" class="btn btn-sm btn-warning" @click="selected.clear()">清除勾選</button>
          <span class="flex-grow-1"></span>
          <label class="small mb-0" :for="`${uid}-qty`">每款</label>
          <input :id="`${uid}-qty`" v-model.number="quantity" type="number" min="1" :max="maxQuantity"
            class="form-control form-control-sm" style="width: 5rem">
          <span class="small">艘</span>
          <button type="button" class="btn btn-sm btn-success" :disabled="submitting || selected.size > maxBulk"
            @click="register([...selected], quantity)">
            <span v-if="submitting" class="spinner-border spinner-border-sm me-1"></span>
            登記這 {{ selected.size }} 款
          </button>
        </div>
        <div v-if="selected.size > maxBulk" class="small text-danger mt-1">
          一次最多 {{ maxBulk }} 款，請先取消一些。
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { useSavedReload } from '@/composables/useSavedOnly'
import { wishlist } from '@/utils/myWishlist'
import BuyPlace from '@/components/BuyPlace.vue'
import { buyAreaParams } from '@/utils/buyArea'
import MfrTag from '@/components/MfrTag.vue'
import SfToggle from '@/components/SfToggle.vue'
import { normTag, tagStyle, toggleTagLimited } from '@/utils/tagColor'
import { toast } from '@/utils/toast'
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useColumns } from '@/composables/useColumns'
import { scrollToListTop } from '@/utils/scrollAnchor'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import SfPager from '@/components/SfPager.vue'
import SfState from '@/components/SfState.vue'
import ShipImage from '@/components/ShipImage.vue'
import SfModal from '@/components/SfModal.vue'
import VehicleDetailBody from '@/components/VehicleDetailBody.vue'
import ViewModeToggle from '@/components/ViewModeToggle.vue'
import VehicleCard from '@/components/VehicleCard.vue'
import VehicleCardGrid from '@/components/VehicleCardGrid.vue'
import { useShipView } from '@/composables/useShipView'
import { useListUrl } from '@/composables/useUrlSync'
import ShipCompareModal from '@/components/ShipCompareModal.vue'
import { COMPARE_MAX, useShipCompare } from '@/composables/useShipCompare'
import CargoGridButton from '@/components/CargoGridButton.vue'
import DefaultLoadoutButton from '@/components/DefaultLoadoutButton.vue'
import WikeloButton from '@/components/WikeloButton.vue'
import WishlistButton from '@/components/WishlistButton.vue'
import RowActions from '@/components/RowActions.vue'
import SourceDataButton from '@/components/SourceDataButton.vue'
import ShipPriceButton from '@/components/ShipPriceButton.vue'
import { useTableSort } from '@/composables/useTableSort'
import { auecWithPlace, fmtAuec, fmtUsd, auecPerUsd, fmtAuecPerUsd, vehicleRangeParams } from '@/utils/uexCommodity'
import { vehicleRoleLabel, vehicleSizeLabel, vehicleTypeLabel } from '@/utils/vehicle'

const props = defineProps({
  /** 帶身分的 fetch（玩家頁傳 playerFetch），回傳 Response 或 null */
  fetcher: { type: Function, required: true },
  /** 「艦隊」分頁頂端共用搜尋卡的條件 */
  filters: { type: Object, default: () => ({}) },
  /** 已經在我的艦隊裡的載具 uuid（標「已登記」、不能再勾） */
  registeredUuids: { type: Array, default: () => [] },
  /** 點開才載入（玩家頁用 v-show 一直掛著） */
  active: { type: Boolean, default: true },
  /** 能不能登記到我的艦隊（沒登入＝false：沒有勾選欄與「登記」按鈕，只能瀏覽） */
  canRegister: { type: Boolean, default: true },
  /** 排序、頁碼、展開的那一筆記在網址上的前綴（資料庫的分享連結，composables/useUrlSync.js）；空＝不記 */
  urlPrefix: { type: String, default: '' },
  /** 登記時可以加的標籤選項 [{ value, label }]（我的艦隊的內建＋用過的，useMyFleet 的 fleetTagOptions）；空＝不顯示標籤列 */
  tagOptions: { type: Array, default: () => [] },
  /** 每艘最多幾個標籤、每個標籤最長幾字（後端 /player/fleet 回的 tags_per_unit／tag_max_len） */
  tagLimit: { type: Number, default: 8 },
  tagMaxLen: { type: Number, default: 20 },
})
const emit = defineEmits(['registered'])

// ── 登記時加上的標籤（每一艘都加；登記完保留，方便連續登記同一類的船）──
const regTags = ref([])
const regTagDraft = ref('')
// 選項＝傳進來的標籤＋這次自己打的
const regTagOptions = computed(() => [...props.tagOptions,
  ...regTags.value.filter(t => !props.tagOptions.some(o => o.value === t)).map(t => ({ value: t, label: t }))])
function toggleRegTag(tag, on) {
  const next = toggleTagLimited(regTags.value, tag, on, props.tagLimit)
  if (!next) return flash(`每艘最多 ${props.tagLimit} 個標籤`, 'warning')
  regTags.value = next
  return true
}
function addRegTag() {
  const tag = normTag(regTagDraft.value)
  if (!tag) return
  if (toggleRegTag(tag, true)) regTagDraft.value = ''
}

// 跟後端的 MAX_BULK_VEHICLES／MAX_QUANTITY 一致
// 維克洛按鈕：獎勵的艦船 uuid 不一定是載具主檔的，也用名稱對（「Anvil Asgard Wikelo War Special」＝廠商第一個字＋船名）
const wikeloNames = v => [v.name, v.manufacturer_name ? `${v.manufacturer_name.split(' ')[0]} ${v.name}` : ''].filter(Boolean)
const maxBulk = 200
const maxQuantity = 99
const uid = `vdb-${Math.random().toString(36).slice(2, 8)}`

const limit = 30
const rows = ref([])
const total = ref(0)   // null＝總數未知（只打關鍵字時，見 app/item/view.py 的 list_vehicles）
const offset = ref(0)
const loading = ref(false)
const loadFailed = ref(false)
const openId = ref('')
// 資料列／卡片（全站共用，記在這台瀏覽器）；卡片模式的「詳細」視窗
const viewMode = useShipView()
const cardDetail = ref(null)
// 加入比較（最多 COMPARE_MAX 艘，全站共用、記在這台瀏覽器）
const compare = useShipCompare()
const compareOpen = ref(false)
function toggleCompare(v) {
  if (!compare.toggle(v)) toast(`最多比較 ${COMPARE_MAX} 艘，請先移除一艘。`, 'warning')
}

const hasNext = computed(() => (total.value === null
  ? rows.value.length >= limit
  : offset.value + limit < total.value))

// ── 登記 ──────────────────────────────────────────────────────
const registeredSet = computed(() => new Set(props.registeredUuids))
const isRegistered = v => registeredSet.value.has(v._id)
/** 勾選中的 uuid，跨頁保留 */
const selected = reactive(new Set())
const quantity = ref(1)
const submitting = ref(false)

const selectableRows = computed(() => rows.value.filter(v => !isRegistered(v) && !v.is_concept))
const allSelectableChecked = computed(() =>
  selectableRows.value.length > 0 && selectableRows.value.every(v => selected.has(v._id)))
const someSelectableChecked = computed(() => selectableRows.value.some(v => selected.has(v._id)))

function toggleOne(id, checked) {
  if (checked) selected.add(id)
  else selected.delete(id)
}

function togglePage(checked) {
  for (const v of selectableRows.value) {
    if (checked) selected.add(v._id)
    else selected.delete(v._id)
  }
}

// 別處（JSON 匯入、我的艦隊刪除）改了艦隊，已登記的就不該還勾著
watch(registeredSet, (set) => { for (const id of [...selected]) if (set.has(id)) selected.delete(id) })

// 登記結果用全站的 toast（utils/toast.js）
const flash = (text, type = 'success') => toast(text, type)

async function register(uuids, qtyInput) {
  if (!uuids.length || submitting.value) return
  const qty = Math.max(1, Math.min(maxQuantity, Math.trunc(Number(qtyInput) || 1)))
  submitting.value = true
  try {
    const res = await props.fetcher('/player/fleet/bulk', {
      method: 'POST',
      body: JSON.stringify({ vehicle_uuids: uuids, quantity: qty, ...(regTags.value.length ? { tags: regTags.value } : {}) }),
    })
    if (!res) { flash('網路錯誤，請稍後再試', 'alert-warning'); return }
    const data = await res.json().catch(() => null)
    if (!res.ok || !data?.success) {
      flash(data?.message || '登記失敗，請稍後再試', 'alert-warning')
      return
    }
    // 誠實回報：跳過與查不到的也要講
    const parts = [`新增 ${data.added} 款${data.added && regTags.value.length ? `（標籤：${regTags.value.join('、')}）` : ''}`]
    if (data.skipped) parts.push(`跳過 ${data.skipped} 款（已登記過）`)
    if (data.not_found) parts.push(`${data.not_found} 款在主檔查不到`)
    flash(parts.join('，'), data.added ? 'alert-success' : 'alert-warning')
    uuids.forEach(id => selected.delete(id))
    quantity.value = 1
    emit('registered', data)
    // 「持有」條件（未擁有／已擁有）看的是艦隊：登記後重查這一頁，剛登記的船才會移出「未擁有」
    if (data.added && props.filters?.owned) reload(offset.value)
  } finally {
    submitting.value = false
  }
}

// ── 列表 ──────────────────────────────────────────────────────
function fmtNum(v) {
  return v === null || v === undefined ? '—' : Math.round(v).toLocaleString('en-US')
}

function crewLabel(v) {
  if (!v.crew_max) return '—'
  return v.crew_min && v.crew_min !== v.crew_max ? `${v.crew_min}–${v.crew_max} 人` : `${v.crew_max} 人`
}

function infoFields(v) {
  const p = v.uex_price || {}
  return [
    { label: '載員', value: crewLabel(v) },
    { label: '載貨', value: v.cargo_capacity_scu ? `${fmtNum(v.cargo_capacity_scu)} SCU` : '—' },
    { label: '質量', value: v.mass_hull ? `${fmtNum(v.mass_hull)} kg` : '—' },
    { label: '官網售價', value: fmtUsd(v.msrp) },
    { label: '遊戲內購買', value: p.buy_min ? `${auecWithPlace(p)}（${p.buy_count} 處販售）${p.cheaper ? `，更低 ${auecWithPlace(p.cheaper)}` : ''}` : '—' },
    { label: 'aUEC／美金', value: fmtAuecPerUsd(auecPerUsd(v)) },
    { label: '租船', value: p.rent_min ? `${fmtAuec(p.rent_min)} 起（${p.rent_count} 處）` : '—' },
  ]
}

// 欄位名稱＋排序（後端 /item/vehicles 的 sort_by：船名、尺寸、貨艙、美金、遊戲幣、租用、aUEC／美金）
// 手機沒有表頭，另外給排序下拉（後端排序欄位）
const SORT_OPTIONS = [
  { field: 'name', label: '船艦' }, { field: 'size_class', label: '尺寸' }, { field: 'cargo_capacity_scu', label: '載貨' },
  { field: 'msrp', label: '美金' }, { field: 'auec', label: '遊戲幣' }, { field: 'rent', label: '租用' },
  { field: 'auec_per_usd', label: 'aUEC／美金' },
]
const { isPhone } = useBreakpoint()
const sort = useTableSort(null, { onChange: () => reload(0) })
// 顯示哪些欄位（玩家頁工具列的「欄位」按鈕，composables/useColumns.js；登記視窗沒有網址前綴就全部顯示）
const cols = useColumns(props.urlPrefix, [
  { key: 'name', label: '船艦', locked: true }, { key: 'type', label: '類型' }, { key: 'size', label: '尺寸' },
  { key: 'manufacturer', label: '廠商' }, { key: 'role', label: '角色' }, { key: 'cargo', label: '載貨' },
  { key: 'msrp', label: '美金' }, { key: 'auec', label: '遊戲幣' }, { key: 'rent', label: '租用' },
  { key: 'auec_per_usd', label: 'aUEC／美金' },
])
// 資料庫的分享連結：展開的那一筆＝資料列模式展開的、或卡片模式打開「詳細」的
const openedId = computed(() => cardDetail.value?._id || openId.value)
const listUrl = useListUrl(props.urlPrefix, { active: () => props.active, sort, offset, openId: openedId, limit })
// 名稱關鍵字照「字首」規則找不到、後端放寬成任意位置才找到（回應 match='loose'，見 src/models/name_search.py）
const looseMatch = ref(false)

let seq = 0
async function reload(nextOffset = 0) {
  offset.value = Math.max(0, nextOffset)
  loading.value = true
  loadFailed.value = false
  const mine = ++seq
  const f = props.filters || {}
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset.value), with_prices: '1' })
  if (f.q) params.set('q', f.q)
  ;(f.types || []).forEach(v => params.append('type', v))
  ;(f.sizes || []).forEach(v => params.append('size_class', v))
  ;(f.manufacturers || []).forEach(v => params.append('manufacturer_code', v))
  ;(f.roles || []).forEach(v => params.append('role', v))
  ;(f.acquire || []).forEach(v => params.append('acquire', v))
  ;(f.features || []).forEach(v => params.append('feature', v))
  for (const [k, vs] of Object.entries(buyAreaParams(f.buyArea))) vs.forEach(v => params.append(k, v))
  if (f.owned) params.set('owned', f.owned)
  if (f.wishlisted) params.set('wishlisted', '1')
  if (f.conceptOnly) params.set('concept', 'only')
  for (const [k, v] of Object.entries(vehicleRangeParams(f))) params.set(k, v)
  for (const [k, v] of Object.entries(sort.params.value)) params.set(k, v)
  const res = await props.fetcher(`/item/vehicles?${params.toString()}`)
  const data = res ? await res.json().catch(() => null) : null
  if (mine !== seq) return
  loading.value = false
  if (!data?.success) {
    rows.value = []
    total.value = 0
    loadFailed.value = true
    return
  }
  rows.value = data.data || []
  total.value = data.total ?? null
  looseMatch.value = data.match === 'loose'
  openId.value = ''
  cardDetail.value = null
  const want = listUrl.takeOpen(rows.value)
  if (want && viewMode.value === 'cards') cardDetail.value = rows.value.find(v => v._id === want) || null
  else if (want) openId.value = want
}

let loaded = false
let timer = null
watch(() => props.active, (v) => {
  if (!v || loaded) return
  loaded = true
  reload(listUrl.startOffset())
}, { immediate: true })
// 共用搜尋卡每打一個字就會換一次 filters，等停手 300ms 再查；還沒展開過就先不查
watch(() => props.filters, () => {
  if (!loaded) return
  clearTimeout(timer)
  timer = setTimeout(() => reload(0), 300)
}, { deep: true })
onBeforeUnmount(() => { clearTimeout(timer) })

useSavedReload(wishlist, () => loaded && !!props.filters?.wishlisted, { rows, offset, limit, reload })

defineExpose({ refresh: () => { if (loaded) reload(offset.value) } })

// 上一頁／下一頁：載入後把列表頂端捲回畫面（不然會停在最下方的分頁按鈕，見 utils/scrollAnchor.js）
const rootEl = ref(null)
async function goPage(newOffset) {
  await reload(newOffset)
  scrollToListTop(rootEl.value)
}
</script>

<style scoped>
.vdb-loaner { font-size: var(--sf-fs-sm); color: var(--sf-text-muted); margin-top: .15rem; }
.vdb-check-col { width: 2.5rem; }
.is-registered > td:not(.sf-stack__actions) { opacity: .7; }
.vdb-detail { background: var(--sf-panel-2); }
.vdb-bar { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; margin-bottom: .5rem; }
.vdb-pick-all { display: inline-flex; align-items: center; gap: .4rem; min-height: 44px; cursor: pointer; }
.vdb-title { display: flex; align-items: center; gap: .75rem; min-width: 0; }
.vdb-title__text { min-width: 7.5rem; }
@media (max-width: 767.98px) {
  .vdb-thumb { width: 5rem; }
}
/* 卡片模式：VehicleCard／VehicleCardGrid；這裡只剩圖上的勾選框 */
.vdb-card__check {
  position: absolute; top: .3rem; left: .3rem; display: flex; align-items: center; justify-content: center;
  width: 44px; height: 44px; border-radius: .4rem; background: var(--sf-panel); cursor: pointer;
}
/* 登記時加上的標籤列 */
.vdb-regtags { margin-bottom: .5rem; }
.vdb-regtag-input { width: 9rem; }
/* 手機上 .sf-sticky-bar 由 scifi-theme.css 固定在底部，這裡只管桌機／平板 */
@media (min-width: 768px) {
  .vdb-submit { position: sticky; bottom: .5rem; z-index: 10; }
}
</style>
