<!--
  小工具的選船篩選（航線規劃、合約分配、貨艙網格、配裝模擬共用）：條件跟「資料庫 › 艦船」一樣——
  類型、尺寸、廠商、角色、價格（勾貨幣出現範圍）、貨物量，可加「只看我的機庫」。邏輯在 utils/shipSearch.js。
  filter：useShipSearch() 回傳的 reactive 條件（直接改）；ships：這個工具的船（選項只列它們對得到的值）；
  defaults：預設值（例如 { minScu: 1 }），「清除條件」回到預設；compact：窄的側欄（每列兩格）。
  手機：條件收進「篩選」底部面板（SfFilterSheet）。
-->
<template>
  <div class="row g-2 ssf">
    <SfFilterSheet :count="count" button-col="col-12" @clear="clear">
      <div :class="colSmall">
        <label class="form-label small mb-1" :for="`${id}-type`">類型</label>
        <MultiSelectFilter :id="`${id}-type`" v-model="f.types" :options="options.types" label="類型" placeholder="全部" block />
      </div>
      <div :class="colSmall">
        <label class="form-label small mb-1" :for="`${id}-size`">尺寸</label>
        <MultiSelectFilter :id="`${id}-size`" v-model="f.sizes" :options="options.sizes" label="尺寸" placeholder="全部" block />
      </div>
      <div :class="colSmall">
        <label class="form-label small mb-1" :for="`${id}-mfr`">廠商</label>
        <MultiSelectFilter :id="`${id}-mfr`" v-model="f.mfrs" :options="options.mfrs" label="廠商" placeholder="全部" block searchable />
      </div>
      <div :class="colSmall">
        <label class="form-label small mb-1" :for="`${id}-role`">角色</label>
        <MultiSelectFilter :id="`${id}-role`" v-model="f.roles" :options="options.roles" label="角色" placeholder="全部" block searchable />
      </div>
      <div :class="colBox">
        <div class="ssf-box">
          <div class="ssf-box__head">
            <span class="ssf-box__title">價格</span>
            <MultiSelectFilter :id="`${id}-price`" v-model="f.priceOn" :options="SHIP_PRICE_OPTIONS" label="價格貨幣" block />
          </div>
          <div v-for="c in PRICE_CURRENCIES.filter(x => f.priceOn.includes(x.key))" :key="c.key" class="ssf-range">
            <span class="ssf-range__label">{{ c.label }}</span>
            <SfRangeFilter v-model="f.price[c.key]" :max="c.max" :presets="c.presets" :unit="c.unit" :label="`${c.label}價格`" />
          </div>
        </div>
      </div>
      <div :class="colBox">
        <div class="ssf-box">
          <div class="ssf-box__head">
            <label class="ssf-box__title mb-0" :for="`${id}-scu`">貨物量</label>
          </div>
          <SfRangeFilter :id="`${id}-scu`" v-model="f.scu" :max="SCU_RANGE.max" :presets="SCU_RANGE.presets" unit="SCU" label="貨物量" />
        </div>
      </div>
      <div v-if="showFleet" class="col-12">
        <div class="sf-pills">
          <SfToggle v-model="f.fleetOnly" :disabled="fleetCount === 0">{{ fleetLabel }}<span v-if="fleetCount !== null" class="ssf-muted">{{ fleetCount }}</span></SfToggle>
        </div>
      </div>
    </SfFilterSheet>
    <div v-if="matchCount !== null || count" class="col-12 d-flex align-items-center gap-2">
      <span v-if="matchCount !== null" class="sf-chip">符合 {{ matchCount }} 艘</span>
      <button v-if="count" type="button" class="btn btn-sm btn-secondary ms-auto" @click="clear">
        <i class="bi bi-x-lg me-1"></i>清除條件</button>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import SfToggle from '@/components/SfToggle.vue'
import { PRICE_CURRENCIES, SCU_RANGE } from '@/utils/uexCommodity'
import { SHIP_PRICE_OPTIONS, loadVehicleBrief, resetShipSearch, shipSearchCount, shipSearchOptions } from '@/utils/shipSearch'

const props = defineProps({
  id: { type: String, required: true },
  filter: { type: Object, required: true },
  ships: { type: Array, default: () => [] },
  fetcher: { type: Function, required: true },
  defaults: { type: Object, default: () => ({}) },
  // 對不到載具主檔時用工具自己的資料（見 utils/shipSearch.js 的 info）
  infoOf: { type: Function, default: null },
  compact: { type: Boolean, default: false },
  showFleet: { type: Boolean, default: false },
  fleetLabel: { type: String, default: '只看我的機庫' },
  // 機庫有幾艘（null＝不顯示數字；0＝開關停用）
  fleetCount: { type: Number, default: null },
  // 符合幾艘（null＝不顯示）
  matchCount: { type: Number, default: null },
})

onMounted(() => loadVehicleBrief(props.fetcher))

// 條件物件是父層的 reactive（useShipSearch），這裡直接改它的欄位
const f = props.filter
const options = computed(() => shipSearchOptions(props.ships, props.infoOf))
const count = computed(() => shipSearchCount(props.filter, props.defaults))
const colSmall = computed(() => (props.compact ? 'col-6' : 'col-6 col-md-3'))
const colBox = computed(() => (props.compact ? 'col-12' : 'col-12 col-md-6'))

function clear() {
  resetShipSearch(props.filter, props.defaults)
}
</script>

<style scoped>
/* 價格、貨物量各一個框（跟「艦隊」搜尋卡一樣） */
.ssf-box { display: flex; flex-direction: column; gap: .6rem; padding: .7rem .85rem;
  border: 1px solid var(--sf-border); border-radius: .6rem; background: rgba(var(--sf-accent-rgb), .04); }
.ssf-box__head { display: flex; align-items: center; justify-content: space-between; gap: .75rem; flex-wrap: wrap; }
.ssf-box__head > :deep(.msf-chips), .ssf-box__head > :deep(.multi-select-filter) { flex: 0 1 auto; }
.ssf-box__title { font-size: var(--sf-fs-sm); font-weight: 800; color: var(--sf-text-strong); }
.ssf-range { display: flex; gap: .6rem; align-items: flex-start; }
.ssf-range + .ssf-range { padding-top: .6rem; border-top: 1px dashed var(--sf-border); }
.ssf-range__label { flex: 0 0 3.2rem; padding-top: .1rem; font-size: var(--sf-fs-sm); font-weight: 700; color: var(--sf-text-strong); }
.ssf-range > :deep(.srf) { flex: 1 1 auto; min-width: 0; }
.ssf-muted { margin-left: .35rem; opacity: .7; }
</style>
