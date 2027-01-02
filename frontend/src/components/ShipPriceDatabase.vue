<!--
  資料庫 › 船價：每艘船的 RSI 商店美金價（真錢贊助價，不是遊戲內 aUEC）與上架狀況，一艘一列。
  資料：GET /item/ship-prices（src/models/ccu.py，RSI 官方商店＋Open Hangar 歷史合併；utils/shipPrices.js 整站共用一份）。
  「上架紀錄」按鈕開跳出視窗看每段上架期間的時間軸（components/ShipPriceButton.vue）。
  Open Hangar 的資料是 CC BY 4.0，列表底下要標註來源（priceAttribution）。
  條件記在網址（前綴見 composables/useUrlSync.js 的 DB_URL_PREFIX.shipprices）。
-->
<template>
  <div class="sf-split">
    <div class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <div class="row g-2 align-items-end">
          <div class="col col-md-4">
            <label class="form-label small fw-semibold mb-1" for="spd-q">名稱</label>
            <input id="spd-q" v-model="query" type="search" class="form-control" placeholder="中英文船名、廠商" autocomplete="off">
          </div>
          <SfFilterSheet :count="sheetCount" title="船價篩選" @clear="clearSheet">
            <div class="col-12 col-md-4">
              <span id="spd-state-l" class="form-label small mb-1 d-block">販售狀態</span>
              <SfChoice id="spd-state" v-model="state" label="販售狀態" :options="stateOptions" />
            </div>
            <div class="col-12 col-md-4">
              <label class="form-label small mb-1" for="spd-avail">出現頻率</label>
              <MultiSelectFilter id="spd-avail" v-model="avails" :options="availOptions" label="出現頻率" placeholder="全部" block />
            </div>
            <div class="col-12 col-lg-6">
              <label class="form-label small mb-1" for="spd-msrp">標準價</label>
              <SfRangeFilter id="spd-msrp" v-model="msrp" label="標準價" unit="USD" :max="3000" :presets="MSRP_PRESETS" />
            </div>
            <SavedOnlyFilter v-model:wish="wishOnly" class="col-12 col-lg-6" />
          </SfFilterSheet>
        </div>
      </div>
    </div>

    <SfState :skeleton="8" :loading="loading && !rows.length" :error="error" :empty="!shown.length"
      :empty-text="rows.length ? '沒有符合條件的船。' : '目前沒有船價資料。'" @retry="load">
      <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
        <SortSelect v-if="isPhone || shipView === 'cards'" :sort="sort" :options="SORT_OPTIONS" />
        <!-- 顯示方式：資料列／卡片（Y6；全站艦船列表共用一個設定） -->
        <ViewModeToggle v-model="shipView" class="ms-auto" />
      </div>
      <VehicleCardGrid v-if="shipView === 'cards'">
        <VehicleCard v-for="r in sort.sorted.value" :key="r.key" :vehicle="r" :prices="cardPrices(r)">
          <template #badges>
            <span v-if="r.warbond_now" class="sf-chip sf-chip--accent ms-1">Warbond</span>
            <span v-else-if="r.on_sale" class="sf-chip sf-chip--ok ms-1">販售中</span>
          </template>
          <template #actions>
            <ShipPriceButton :fetcher="fetcher" :price-key="r.key" :name="r.name_zh || r.name" />
            <WishlistButton v-if="r.vehicle_uuid" kind="vehicle" :ref-id="r.vehicle_uuid" :name="r.name_zh || r.name" />
          </template>
        </VehicleCard>
      </VehicleCardGrid>
      <div v-else class="card scifi-card">
        <div class="card-body p-0">
          <div style="overflow-x: auto">
            <table class="table table-hover align-middle mb-0 sf-stack">
              <thead class="table-light">
                <tr>
                  <SortTh :sort="sort" field="name" class="ps-3">名稱</SortTh>
                  <SortTh v-if="cols.show('manufacturer')" :sort="sort" field="manufacturer" class="d-none d-md-table-cell">廠商</SortTh>
                  <SortTh v-if="cols.show('msrp')" :sort="sort" field="msrp" class="text-end">標準價</SortTh>
                  <SortTh v-if="cols.show('state')" :sort="sort" field="state">販售狀態</SortTh>
                  <SortTh v-if="cols.show('last_warbond')" :sort="sort" field="last_warbond" class="text-end">上次 Warbond</SortTh>
                  <SortTh v-if="cols.show('avail')" :sort="sort" field="avail" class="d-none d-lg-table-cell">出現頻率</SortTh>
                  <SortTh v-if="cols.show('period_count')" :sort="sort" field="period_count" class="text-end d-none d-lg-table-cell">上架次數</SortTh>
                  <th class="pe-3"><span class="visually-hidden">操作</span></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="r in sort.sorted.value" :key="r.key">
                  <td class="ps-3 sf-stack__title" data-label="名稱">
                    <span class="sf-name">
                      <span class="fw-semibold">{{ r.name_zh || r.name }}</span>
                      <span v-if="r.name_zh && r.name_zh !== r.name" class="sf-name__en">{{ r.name }}</span>
                    </span>
                  </td>
                  <td v-if="cols.show('manufacturer')" class="d-none d-md-table-cell" data-label="廠商">
                    <MfrTag v-if="r.manufacturer" :name="r.manufacturer" /></td>
                  <td v-if="cols.show('msrp')" class="text-end text-nowrap" data-label="標準價">{{ usd(r.msrp) }}</td>
                  <td v-if="cols.show('state')" class="spd-state" data-label="販售狀態">
                    <span v-if="r.warbond_now" class="sf-chip sf-chip--accent mb-0"><i class="bi bi-lightning-charge me-1" aria-hidden="true"></i>Warbond {{ usd(r.price_now) }}</span>
                    <span v-else-if="r.on_sale" class="sf-chip sf-chip--ok mb-0"><i class="bi bi-check-lg me-1" aria-hidden="true"></i>販售中</span>
                    <span v-else class="sf-chip mb-0">未販售</span>
                  </td>
                  <td v-if="cols.show('last_warbond')" class="text-end text-nowrap" data-label="上次 Warbond">
                    <template v-if="r.last_warbond">{{ usd(r.last_warbond.price) }}
                      <span class="spd-sub">{{ r.last_warbond.end ? day(r.last_warbond.end) : '進行中' }}</span></template>
                    <template v-else>—</template>
                  </td>
                  <td v-if="cols.show('avail')" class="d-none d-lg-table-cell" data-label="出現頻率">{{ AVAIL[r.avail] || '—' }}</td>
                  <td v-if="cols.show('period_count')" class="text-end d-none d-lg-table-cell" data-label="上架次數">{{ r.period_count || 0 }}</td>
                  <td class="pe-3 text-end sf-stack__actions">
                    <RowActions :label="r.name_zh || r.name">
                      <ShipPriceButton :fetcher="fetcher" :price-key="r.key" :name="r.name_zh || r.name" />
                      <!-- 對到載具主檔的船才能加願望清單（概念船沒有遊戲內資料） -->
                      <WishlistButton v-if="r.vehicle_uuid" kind="vehicle" :ref-id="r.vehicle_uuid" :name="r.name_zh || r.name" />
                    </RowActions>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
      <div v-if="priceAttribution" class="spd-attr">資料來源：RSI 官方商店、{{ priceAttribution }}</div>
    </SfState>
  </div>
</template>

<script setup>
import SavedOnlyFilter from '@/components/SavedOnlyFilter.vue'
import { useSavedOnly } from '@/composables/useSavedOnly'
import { wishlist } from '@/utils/myWishlist'
import VehicleCard from '@/components/VehicleCard.vue'
import VehicleCardGrid from '@/components/VehicleCardGrid.vue'
import ViewModeToggle from '@/components/ViewModeToggle.vue'
import { useShipView } from '@/composables/useShipView'
import RowActions from '@/components/RowActions.vue'
import WishlistButton from '@/components/WishlistButton.vue'
import { computed, ref, watch } from 'vue'
import MfrTag from '@/components/MfrTag.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import SfState from '@/components/SfState.vue'
import ShipPriceButton from '@/components/ShipPriceButton.vue'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { useTableSort } from '@/composables/useTableSort'
import { useColumns } from '@/composables/useColumns'
import { urlArr, urlBool, urlStr, useUrlSync } from '@/composables/useUrlSync'
import { AVAIL, AVAIL_ORDER, loadShipPrices, priceAttribution, priceByKey, usd } from '@/utils/shipPrices'
import { ymd } from '@/utils/format'

const props = defineProps({
  fetcher: { type: Function, required: true },
  active: { type: Boolean, default: false },
  urlPrefix: { type: String, default: '' },
})

const { isPhone } = useBreakpoint()
const shipView = useShipView()
// 卡片上的三格：標準價、上次 Warbond、出現頻率（船價資料沒有船圖，卡片顯示預設船形圖示）
const cardPrices = r => [
  { label: '標準價', text: usd(r.msrp) },
  { label: '上次 Warbond', text: r.last_warbond ? usd(r.last_warbond.price) : '—' },
  { label: '出現頻率', text: AVAIL[r.avail] || '—' },
]

/** 出現頻率對照（AVAIL／AVAIL_ORDER）在 utils/shipPrices.js */
const MSRP_PRESETS = [
  { label: '100 以下', min: '', max: 100 }, { label: '100–300', min: 100, max: 300 },
  { label: '300–1000', min: 300, max: 1000 }, { label: '1000 以上', min: 1000, max: '' },
]
const SORT_OPTIONS = [{ field: 'name', label: '名稱' }, { field: 'msrp', label: '標準價' }, { field: 'last_warbond', label: '上次 Warbond' },
  { field: 'period_count', label: '上架次數' }]

const day = ymd

// ── 資料 ──
const loading = ref(false)
const error = ref('')
const rows = computed(() => [...priceByKey.value.values()])
async function load() {
  loading.value = true
  error.value = ''
  await loadShipPrices(props.fetcher)
  loading.value = false
  if (!priceByKey.value.size) error.value = '讀取船價失敗'
}
watch(() => props.active, on => { if (on && !priceByKey.value.size && !loading.value) load() }, { immediate: true })

// ── 條件 ──
const query = ref('')
const state = ref('')          // '' 全部｜wb Warbond 販售中｜on 販售中｜off 未販售
const avails = ref([])
const { on: wishOnly, active: wishActive, pass: inWish } = useSavedOnly(wishlist)
const msrp = ref({ min: '', max: '' })
const stateOf = r => (r.warbond_now ? 'wb' : r.on_sale ? 'on' : 'off')
const stateOptions = computed(() => [
  { value: 'wb', label: 'Warbond', count: rows.value.filter(r => stateOf(r) === 'wb').length },
  { value: 'on', label: '販售中', count: rows.value.filter(r => stateOf(r) !== 'off').length },
  { value: 'off', label: '未販售', count: rows.value.filter(r => stateOf(r) === 'off').length },
])
const availOptions = computed(() => AVAIL_ORDER.filter(k => rows.value.some(r => r.avail === k))
  .map(k => ({ value: k, label: AVAIL[k] })))
const sheetCount = computed(() => (state.value ? 1 : 0) + (avails.value.length ? 1 : 0) + (wishActive.value ? 1 : 0)
  + (msrp.value.min !== '' || msrp.value.max !== '' ? 1 : 0))
function clearSheet() {
  state.value = ''
  avails.value = []
  wishOnly.value = false
  msrp.value = { min: '', max: '' }
}

const norm = t => (t || '').toLowerCase()
const shown = computed(() => {
  const words = norm(query.value.trim()).split(/\s+/).filter(Boolean)
  const lo = msrp.value.min === '' ? null : Number(msrp.value.min)
  const hi = msrp.value.max === '' ? null : Number(msrp.value.max)
  return rows.value.filter(r => {
    if (!inWish('vehicle', r.vehicle_uuid)) return false
    if (words.length) {
      const hay = norm(`${r.name} ${r.name_zh || ''} ${r.manufacturer || ''}`)
      if (!words.every(w => hay.includes(w))) return false
    }
    // 「販售中」包含 Warbond 販售中
    if (state.value === 'wb' && stateOf(r) !== 'wb') return false
    if (state.value === 'on' && stateOf(r) === 'off') return false
    if (state.value === 'off' && stateOf(r) !== 'off') return false
    if (avails.value.length && !avails.value.includes(r.avail)) return false
    if (lo != null && !(r.msrp >= lo)) return false
    if (hi != null && !(r.msrp <= hi)) return false
    return true
  })
})

// 顯示哪些欄位（玩家頁工具列的「欄位」按鈕，composables/useColumns.js）
const cols = useColumns(props.urlPrefix, [
  { key: 'name', label: '名稱', locked: true }, { key: 'manufacturer', label: '廠商' }, { key: 'msrp', label: '標準價' },
  { key: 'state', label: '販售狀態' }, { key: 'last_warbond', label: '上次 Warbond' }, { key: 'avail', label: '出現頻率' },
  { key: 'period_count', label: '上架次數' },
])
const sort = useTableSort(shown, { accessors: {
  name: r => r.name_zh || r.name,
  state: r => ({ wb: 0, on: 1, off: 2 })[stateOf(r)],
  last_warbond: r => r.last_warbond?.price ?? null,
  avail: r => (r.avail ? AVAIL_ORDER.indexOf(r.avail) : null),
} })

useUrlSync(props.urlPrefix, {
  active: () => props.active,
  read(q) {
    query.value = urlStr(q.q)
    state.value = urlStr(q.st)
    avails.value = urlArr(q.av)
    wishOnly.value = urlBool(q.wl)
    msrp.value = { min: urlStr(q.min), max: urlStr(q.max) }
    if (q.s) { sort.sortKey.value = urlStr(q.s); sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc' }
  },
  write: () => ({
    q: query.value.trim(), st: state.value, av: avails.value, wl: wishOnly.value, min: msrp.value.min, max: msrp.value.max,
    s: sort.sortKey.value, d: sort.sortKey.value ? sort.sortDir.value : '',
  }),
})
</script>

<style scoped>
.spd-sub { display: block; font-size: var(--sf-fs-xs); color: var(--sf-text-muted); }
.spd-attr { margin-top: .5rem; text-align: end; font-size: var(--sf-fs-sm); color: var(--sf-text-muted); }
</style>
