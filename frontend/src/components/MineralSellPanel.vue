<!--
  礦物的售價（UEX）：原礦與精煉品各自能賣的終端，賣價高的在前、先列 5 筆（點表頭排序）。
  工具箱「礦物回波」的礦物卡片、資料庫「礦物」的「售價」視窗共用；資料與狀態在 composables/useMineralMarket.js
  （呼叫端建一份 market 傳進來，掛上時自動查這種礦物的售價）。
-->
<template>
  <div class="mm-root">
    <p v-if="showEmpty && !c.sell.length" class="mining-echo__hint mb-0">這種礦物還沒對應到 UEX 商品，沒有售價資料。</p>
    <!-- 售價（UEX）：原礦與精煉品各自能賣的終端，賣價高的在前、先列 5 筆 -->
    <div v-for="s in c.sell" :key="s.id" class="mt-2">
      <div class="d-flex align-items-center gap-2 mb-1">
        <span class="mining-echo__hint">售價 · {{ s.label }}<span v-if="s.code" class="sf-chip sf-chip--accent ms-1">{{ s.code }}</span>（{{ s.loading ? '載入中' : `${s.rows.length} 個終端` }}）：</span>
        <button v-if="s.rows.length > SELL_PREVIEW" type="button" class="btn btn-sm btn-info ms-auto"
          @click="sellOpen[s.id] = !sellOpen[s.id]">{{ sellOpen[s.id] ? '收起' : '顯示全部' }}</button>
      </div>
      <div v-if="!s.loading && !s.rows.length" class="mining-echo__hint">—</div>
      <div v-else-if="s.rows.length" style="overflow-x:auto">
        <table class="table align-middle mb-0 mining-echo__table">
          <thead>
            <tr>
              <SortTh :sort="sellSort" field="name" class="ps-2">終端</SortTh>
              <SortTh :sort="sellSort" field="system">星系</SortTh>
              <SortTh :sort="sellSort" field="price" class="text-end">賣價／SCU</SortTh>
              <SortTh :sort="sellSort" field="date" class="pe-2 text-end">更新</SortTh>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in sellRows(s)" :key="r.key">
              <td class="ps-2">{{ locationLabel(r.name) }}<span v-if="r.place && r.place !== r.name" class="mining-echo__hint ms-1">{{ locationLabel(r.place) }}</span></td>
              <td>{{ r.system ? locationLabel(r.system) : '—' }}</td>
              <td class="text-end fw-bold">{{ fmtPrice(r.price) }} <small class="mining-echo__hint">aUEC</small></td>
              <td class="pe-2 text-end text-nowrap mining-echo__hint">{{ fmtDate(r.date) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import SortTh from '@/components/SortTh.vue'
import { locationLabel } from '@/utils/uexCommodity'

const props = defineProps({
  /** composables/useMineralMarket.js 的回傳 */
  market: { type: Object, required: true },
  /** 礦物：{ resource_key, resource_name, uex } */
  group: { type: Object, required: true },
  /** 沒有資料時顯示說明（獨立視窗用；礦物回波卡片沒有就整塊不顯示） */
  showEmpty: { type: Boolean, default: false },
})
const { card, loadSellFor, sellOpen, sellSort, sellRows, SELL_PREVIEW, fmtPrice, fmtDate } = props.market
const c = computed(() => card(props.group))
onMounted(() => loadSellFor([props.group]))
</script>

<style scoped>
/* 顏色跟網站主題（--sf-*），跟「礦物回波」卡片同一套變數 */
.mm-root {
  --me-border: rgba(var(--sf-accent-rgb), .35);
  --me-border-hi: rgba(var(--sf-accent-rgb), .7);
  --me-accent: var(--sf-accent);
  --me-text: var(--sf-text);
  --me-text-dim: var(--sf-text-muted);
  font-variant-numeric: tabular-nums;
}
.mining-echo__hint { color: var(--me-text-dim); font-size: var(--sf-fs-sm); }
.mining-echo__table thead th {
  color: var(--me-text-dim); font-size: var(--sf-fs-sm); letter-spacing: .05em;
  border-bottom-color: var(--me-border); background: transparent;
}
.mining-echo__table tbody td { border-color: var(--me-border); }
.mining-echo__table tbody tr:hover { background: rgba(var(--sf-accent-rgb), .06); }
</style>
