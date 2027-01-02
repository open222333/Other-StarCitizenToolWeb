<!--
  「倉庫」分頁的共用搜尋卡（物品名稱／物品類型／星系／行星／地點）。倉庫分頁頂端只有這一張，
  同一組條件同時篩「物品庫存」、展開的「庫存紀錄」，名稱＋類型也帶給展開的「物品資料」
  （後端查物品主檔，見 ItemDataBrowser.vue）；「只看買得到」只給物品資料用，展開時才顯示。

  物品庫存、庫存紀錄是純前端篩選：兩份清單都整包載在記憶體裡（個人庫存最多幾百筆、
  紀錄上限 200 筆），改條件就即時反應。名稱比對英文＋中文（含即符合），類型比對 item_type。

  地點選項＝rows（兩份清單合起來）出現過的地點＋父層給的 knownLocations（地點資料庫裡可存放的地點），
  所以庫存還是空的時候星系／行星／地點也有選項；
  物品類型選項由父層給（物品主檔的全部類型，物品資料也要用）。
-->
<template>
  <div class="card scifi-card sf-search mb-2">
    <div class="card-body py-2">
      <div class="row g-2 g-md-3 align-items-start">
        <div class="col col-md-6 col-lg-3">
          <label class="form-label small fw-semibold mb-1" for="wh-q">物品名稱</label>
          <input id="wh-q" type="search" class="form-control form-control-sm" placeholder="輸入物品名稱…"
            autocomplete="off" :value="q" @input="$emit('update:q', $event.target.value)">
        </div>
        <!-- 手機：名稱以外的條件收進「篩選」底部面板（SfFilterSheet） -->
        <SfFilterSheet :count="sheetCount" @clear="clear">
          <div class="col-12 col-md-6 col-lg-3">
            <label class="form-label small fw-semibold mb-1" for="wh-type">物品類型</label>
            <MultiSelectFilter id="wh-type" :model-value="types" :options="typeOptions" label="物品類型"
              placeholder="全部" block searchable @update:model-value="$emit('update:types', $event)" />
          </div>

          <!-- 拆解材料：拆解後會回收所選材料的物品（拆解資訊記在做出這個物品的藍圖上） -->
          <div class="col-12 col-md-6 col-lg-3">
            <label class="form-label small fw-semibold mb-1" for="wh-dismantle">拆解材料</label>
            <MultiSelectFilter id="wh-dismantle" :model-value="dismantle" :options="dismantleOptions" label="拆解材料"
              placeholder="全部" block searchable @update:model-value="$emit('update:dismantle', $event)" />
          </div>

          <LocationAreaFilter v-if="showLocations" :names="locationNames" :loc-label="locLabel" col-class="col-12 col-sm-4 col-lg-3"
            :systems="systems" :planets="planets" :locations="locations"
            @update:systems="$emit('update:systems', $event)"
            @update:planets="$emit('update:planets', $event)"
            @update:locations="$emit('update:locations', $event)" />
          <!-- 條件：只看買得到、只看可拆解（有藍圖、藍圖有拆解回收）；只給物品資料用 -->
          <div v-if="showBuyable" class="col-12 col-md-6 col-lg-3">
            <span id="wh-more-l" class="form-label small fw-semibold mb-1 d-block">條件</span>
            <div class="sf-pills sf-pills--field" role="group" aria-labelledby="wh-more-l">
              <SfToggle :model-value="buyable" @update:model-value="$emit('update:buyable', $event)">只看買得到</SfToggle>
              <SfToggle :model-value="dismantlable" @update:model-value="$emit('update:dismantlable', $event)">只看可拆解</SfToggle>
              <SavedOnlyToggle :list="wishlist" :model-value="wishlisted" @update:model-value="$emit('update:wishlisted', $event)" />
            </div>
          </div>
          <!-- 購買地點（物品資料用）：在選的星系／行星／地點買得到的物品 -->
          <BuyAreaFilter v-if="buyAreas" :areas="buyAreas" col-class="col-12 col-sm-4 col-lg-3"
            :model-value="buyArea" @update:model-value="$emit('update:buyArea', $event)" />
        </SfFilterSheet>
      </div>

      <div class="d-flex flex-wrap align-items-center gap-2 mt-2">
        <span v-if="active" class="form-text py-0 my-0">
          <template v-for="(c, i) in counts" :key="c.label">
            <template v-if="i"> · </template>{{ c.label }} {{ c.matched }} / {{ c.total }} 筆
          </template>
        </span>
        <button v-if="!isPhone" class="btn btn-sm btn-warning ms-auto" :disabled="!active" @click="clear">清除</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import SavedOnlyToggle from '@/components/SavedOnlyToggle.vue'
import { wishlist } from '@/utils/myWishlist'
import SfToggle from '@/components/SfToggle.vue'
import { computed } from 'vue'
import BuyAreaFilter from '@/components/BuyAreaFilter.vue'
import LocationAreaFilter from '@/components/LocationAreaFilter.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { buyAreaCount, emptyBuyArea } from '@/utils/buyArea'

const props = defineProps({
  // 用來產生地點選項的資料列（物品庫存＋庫存紀錄合起來）
  rows:      { type: Array,  required: true },
  // 其他已知地點（名稱字串陣列，地點資料庫的可存放地點），併進地點選項
  knownLocations: { type: Array, default: () => [] },
  q:         { type: String, default: '' },
  types:     { type: Array,  default: () => [] },
  // 物品類型的選項（字串或 {value, label} 陣列）
  typeOptions: { type: Array, default: () => [] },
  // 星系／行星／地點：多選，空陣列 = 全部（比對規則見 utils/locationArea.js 的 matchArea）
  systems:   { type: Array, default: () => [] },
  planets:   { type: Array, default: () => [] },
  locations: { type: Array, default: () => [] },
  // 各清單篩選後剩幾筆：[{ label, matched, total }]，由父層算好傳進來（父層才知道完整的篩選規則）
  counts:    { type: Array,  default: () => [] },
  // 地點的顯示文字（英文＋中文對照），由父層的 locLabel 提供
  locLabel:  { type: Function, default: (v) => v },
  // 「只看買得到」：只有物品資料用得到（UEX 有購買地點），物品資料展開時才顯示
  buyable:     { type: Boolean, default: false },
  // 「只看可拆解」：同樣只給物品資料用
  dismantlable: { type: Boolean, default: false },
  // 「只看願望清單」：同樣只給物品資料用
  wishlisted: { type: Boolean, default: false },
  // 拆解材料（多選，空陣列＝不限）與選項（{ value, label }），父層查「哪些物品拆解會回收這些材料」
  dismantle:        { type: Array, default: () => [] },
  dismantleOptions: { type: Array, default: () => [] },
  showBuyable: { type: Boolean, default: false },
  // 購買地點的選項 [{ system, planet, place }]（GET /item/buy-areas）；null＝沒有這三欄。條件是 buyArea（utils/buyArea.js）
  buyAreas: { type: Array, default: null },
  buyArea:  { type: Object, default: emptyBuyArea },
  // 物品資料分頁、新增／異動挑物品用：沒有庫存地點條件
  showLocations: { type: Boolean, default: true },
})

const emit = defineEmits(['update:q', 'update:types', 'update:systems', 'update:planets', 'update:locations',
  'update:buyable', 'update:dismantle', 'update:dismantlable', 'update:wishlisted', 'update:buyArea'])

const active = computed(() => !!(props.q.trim() || props.types.length || props.systems.length
  || props.planets.length || props.locations.length || props.dismantle.length || buyAreaCount(props.buyArea)
  || (props.showBuyable && (props.buyable || props.dismantlable || props.wishlisted))))

const { isPhone } = useBreakpoint()
// 手機「篩選」按鈕上的數字：收進面板的條件有幾個在作用
const sheetCount = computed(() => props.types.length + props.systems.length + props.planets.length
  + props.locations.length + props.dismantle.length + buyAreaCount(props.buyArea)
  + (props.showBuyable && props.buyable ? 1 : 0) + (props.showBuyable && props.dismantlable ? 1 : 0)
  + (props.showBuyable && props.wishlisted ? 1 : 0))

const locationNames = computed(() =>
  [...new Set([...props.rows.map(r => r.location), ...props.knownLocations].filter(Boolean))])

function clear() {
  emit('update:q', '')
  emit('update:types', [])
  emit('update:systems', [])
  emit('update:planets', [])
  emit('update:locations', [])
  emit('update:buyable', false)
  emit('update:dismantlable', false)
  emit('update:wishlisted', false)
  emit('update:dismantle', [])
  emit('update:buyArea', emptyBuyArea())
}
</script>
