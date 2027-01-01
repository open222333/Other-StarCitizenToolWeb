<!--
  船艦的「價格」「貨物量」兩個框（艦隊／資料庫 › 艦船搜尋卡、小工具選船、查詢持有資訊共用）：
  價格選哪幾種貨幣就出現哪幾條範圍（拉條＋輸入框＋級距，SfRangeFilter.vue），條件之間 AND。
  range：utils/uexCommodity.js 的 emptyVehicleRange()（reactive，直接改）；colClass：每個框的欄寬。
-->
<template>
  <div :class="colClass">
    <div class="vrf-box">
      <div class="vrf-box__head">
        <span class="vrf-box__title">價格</span>
        <MultiSelectFilter :id="`${id}-price`" v-model="f.priceOn" :options="PRICE_OPTIONS" label="價格貨幣" block />
      </div>
      <div v-for="c in PRICE_CURRENCIES.filter(x => f.priceOn.includes(x.key))" :key="c.key" class="vrf-range">
        <span class="vrf-range__label">{{ c.label }}</span>
        <SfRangeFilter v-model="f.price[c.key]" :max="c.max" :presets="c.presets" :unit="c.unit" :label="`${c.label}價格`" />
      </div>
    </div>
  </div>
  <div :class="colClass">
    <div class="vrf-box">
      <div class="vrf-box__head">
        <label class="vrf-box__title mb-0" :for="`${id}-scu`">貨物量</label>
      </div>
      <SfRangeFilter :id="`${id}-scu`" v-model="f.scu" :max="SCU_RANGE.max" :presets="SCU_RANGE.presets" unit="SCU" label="貨物量" />
    </div>
  </div>
</template>

<script setup>
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import { PRICE_CURRENCIES, SCU_RANGE } from '@/utils/uexCommodity'

const props = defineProps({
  id: { type: String, required: true },
  range: { type: Object, required: true },
  colClass: { type: String, default: 'col-12 col-md-6 align-self-start' },
})
// 條件物件是父層的 reactive，這裡直接改它的欄位
const f = props.range
const PRICE_OPTIONS = PRICE_CURRENCIES.map(c => ({ value: c.key, label: c.label }))
</script>

<style scoped>
.vrf-box { display: flex; flex-direction: column; gap: .6rem; padding: .7rem .85rem;
  border: 1px solid var(--sf-border); border-radius: .6rem; background: rgba(var(--sf-accent-rgb), .04); }
.vrf-box__head { display: flex; align-items: center; justify-content: space-between; gap: .75rem; flex-wrap: wrap; }
.vrf-box__head > :deep(.msf-chips), .vrf-box__head > :deep(.multi-select-filter) { flex: 0 1 auto; }
.vrf-box__title { font-size: var(--sf-fs-sm); font-weight: 800; color: var(--sf-text-strong); }
.vrf-range { display: flex; gap: .6rem; align-items: flex-start; }
.vrf-range + .vrf-range { padding-top: .6rem; border-top: 1px dashed var(--sf-border); }
.vrf-range__label { flex: 0 0 3.2rem; padding-top: .1rem; font-size: var(--sf-fs-sm); font-weight: 700; color: var(--sf-text-strong); }
.vrf-range > :deep(.srf) { flex: 1 1 auto; min-width: 0; }
</style>
