<!--
  礦物的精煉資料（UEX）：精煉產量加成（各精煉站 %）、精煉方式（等級＋玩家回報的產出率／成本／時間）、精煉試算
  （選站點、方式、原礦量 → 產出、成本、時間、收入／利潤 vs 直接賣原礦）。
  工具箱「礦物回波」的礦物卡片、資料庫「礦物」的「精煉」視窗共用；資料與狀態在 composables/useMineralMarket.js
  （掛上時自動載入精煉資料與售價，試算的收入要用最高賣價）。
-->
<template>
  <div class="mm-root">
    <template v-if="showEmpty">
      <div v-if="refineryLoading" class="mining-echo__hint"><span class="spinner-border spinner-border-sm me-1"></span>載入中…</div>
      <p v-else-if="!c.refinery.length && !c.methodTable.length" class="mining-echo__hint mb-0">這種礦物沒有精煉資料。</p>
    </template>
    <!-- 精煉產量加成（UEX）：每個精煉站對這種礦物的 %，預設加成高的在前、先列 5 筆 -->
    <div v-if="c.refinery.length" class="mt-2">
      <div class="d-flex align-items-center gap-2 mb-1">
        <span class="mining-echo__hint">精煉產量加成（{{ c.refinery.length }} 個精煉站）：</span>
        <button v-if="c.refinery.length > REFINERY_PREVIEW" type="button" class="btn btn-sm btn-info ms-auto"
          @click="toggleRefinery(group)">{{ refineryOpen[group.resource_key] ? '收起' : '顯示全部' }}</button>
      </div>
      <div style="overflow-x:auto">
        <table class="table align-middle mb-0 mining-echo__table">
          <thead>
            <tr>
              <SortTh :sort="refinerySort" field="terminal" class="ps-2">精煉站</SortTh>
              <SortTh :sort="refinerySort" field="system">星系</SortTh>
              <SortTh :sort="refinerySort" field="value" class="text-end" :class="{ 'pe-2': !refineryHasTrend && !refineryHasCapacity }">產量加成</SortTh>
              <template v-if="refineryHasTrend">
                <SortTh :sort="refinerySort" field="week" class="text-end">近 7 天</SortTh>
                <SortTh :sort="refinerySort" field="month" class="text-end" :class="{ 'pe-2': !refineryHasCapacity }">近 30 天</SortTh>
              </template>
              <SortTh v-if="refineryHasCapacity" :sort="refinerySort" field="capacity" class="pe-2 text-end">估算容量</SortTh>
            </tr>
          </thead>
          <tbody>
            <tr v-for="y in c.refineryRows" :key="y.terminal + y.commodity">
              <td class="ps-2">{{ locationLabel(y.terminal) }}<span v-if="y.place && y.place !== y.terminal" class="mining-echo__hint ms-1">{{ locationLabel(y.place) }}</span></td>
              <td>{{ y.system ? locationLabel(y.system) : '—' }}</td>
              <td class="text-end fw-bold" :class="[y.value > 0 ? 'sf-good' : y.value < 0 ? 'sf-bad' : '', { 'pe-2': !refineryHasTrend && !refineryHasCapacity }]">{{ fmtBonus(y.value) }}</td>
              <template v-if="refineryHasTrend">
                <td class="text-end" :class="y.week > 0 ? 'sf-good' : y.week < 0 ? 'sf-bad' : ''">{{ fmtBonus(y.week) }}</td>
                <td class="text-end" :class="[y.month > 0 ? 'sf-good' : y.month < 0 ? 'sf-bad' : '', { 'pe-2': !refineryHasCapacity }]">{{ fmtBonus(y.month) }}</td>
              </template>
              <td v-if="refineryHasCapacity" class="pe-2 text-end">{{ y.capacity !== null ? `${Number(y.capacity.toFixed(1)).toLocaleString('en-US')}%` : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <!-- 精煉方式：UEX 方式清單的等級（產率／成本／速度）＋玩家回報的精煉紀錄（refineries_audits，最新遊戲版本）依方式彙整 -->
    <div v-if="c.methodTable.length" class="mt-2">
      <div class="mining-echo__hint mb-1">
        精煉方式（{{ c.methodTable.length }}<template v-if="refineryVersion && c.methods.length">，玩家回報 {{ refineryVersion }}</template>）：
      </div>
      <div style="overflow-x:auto">
        <table class="table align-middle mb-0 mining-echo__table">
          <thead>
            <tr>
              <SortTh :sort="methodSort" field="method" class="ps-2">方式</SortTh>
              <SortTh :sort="methodSort" field="r_yield" class="text-end">產率等級</SortTh>
              <SortTh :sort="methodSort" field="r_cost" class="text-end">成本等級</SortTh>
              <SortTh :sort="methodSort" field="r_speed" class="text-end">速度等級</SortTh>
              <SortTh :sort="methodSort" field="yield_pct" class="text-end">產出率</SortTh>
              <SortTh :sort="methodSort" field="cost_per_scu" class="text-end">成本／SCU</SortTh>
              <SortTh :sort="methodSort" field="minutes_per_scu" class="text-end">時間／SCU</SortTh>
              <SortTh :sort="methodSort" field="samples" class="pe-2 text-end">紀錄數</SortTh>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in c.methodRows" :key="m.method">
              <td class="ps-2">{{ m.method }}</td>
              <td class="text-end text-nowrap mining-echo__level">{{ fmtRefineLevel(m.r_yield, 'yield') }}</td>
              <td class="text-end text-nowrap mining-echo__level">{{ fmtRefineLevel(m.r_cost, 'cost') }}</td>
              <td class="text-end text-nowrap mining-echo__level">{{ fmtRefineLevel(m.r_speed, 'speed') }}</td>
              <td class="text-end fw-bold">{{ m.yield_pct !== null ? `${m.yield_pct}%` : '—' }}</td>
              <td class="text-end">{{ m.cost_per_scu !== null ? `${Number(m.cost_per_scu.toFixed(1)).toLocaleString('en-US')} aUEC` : '—' }}</td>
              <td class="text-end">{{ fmtMinutes(m.minutes_per_scu) }}</td>
              <td class="pe-2 text-end">{{ m.samples ? m.samples.toLocaleString('en-US') : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <!-- 精煉試算（這張卡片的礦物）：
         有玩家紀錄的產出率 → 數字試算：原礦量 × 方式產出率 ×（1＋站點加成）；成本／時間用每 SCU 的平均；收入／利潤用最高賣價
         沒有 → 只列「推薦組合」：站點加成高→方式產率等級高→成本等級低→速度等級高，不算 SCU -->
    <div v-for="rv in [c.refine]" v-show="rv.mode" :key="rv.base" class="mining-echo__refine mt-3">
      <div class="mining-echo__hint fw-semibold mb-2">精煉試算</div>
      <template v-if="rv.mode === 'numeric'">
      <div class="row g-2 align-items-end">
        <div class="col-12 col-sm-6">
          <label class="mining-echo__hint mb-1 d-block" :for="`${uid}-${rv.base}-rf-station`">精煉站</label>
          <select :id="`${uid}-${rv.base}-rf-station`" :value="rv.station" class="form-select form-select-sm"
            @change="setRefine(rv.base, { station: $event.target.value })">
            <option value="">不指定（加成 0%）</option>
            <option v-for="y in rv.stations" :key="y.terminal" :value="y.terminal">{{ locationLabel(y.terminal) }}（{{ fmtBonus(y.value) }}）</option>
          </select>
        </div>
        <div class="col-12 col-sm-6">
          <label class="mining-echo__hint mb-1 d-block" :for="`${uid}-${rv.base}-rf-method`">精煉方式</label>
          <select :id="`${uid}-${rv.base}-rf-method`" :value="rv.method" class="form-select form-select-sm"
            @change="setRefine(rv.base, { method: $event.target.value })">
            <option v-for="m in rv.methods" :key="m.method" :value="m.method">{{ m.method }}（{{ m.yield_pct }}%）</option>
          </select>
        </div>
        <div class="col-12">
          <label class="mining-echo__hint mb-1 d-block" :for="`${uid}-${rv.base}-rf-qty`">原礦量</label>
          <div class="d-flex align-items-center gap-2">
            <input :value="rv.qty" type="range" class="flex-grow-1 mining-echo__range" min="1" :max="REFINE_SLIDER_MAX" step="1"
              :style="{ '--me-fill': `${Math.min(rv.qty, REFINE_SLIDER_MAX) / REFINE_SLIDER_MAX * 100}%` }"
              aria-label="原礦量（拉條）" @input="setRefine(rv.base, { qty: Number($event.target.value) })">
            <input :id="`${uid}-${rv.base}-rf-qty`" :value="rv.qty" type="number" class="form-control form-control-sm mining-echo__qty"
              min="0" :max="REFINE_QTY_MAX" step="any"
              @change="setRefine(rv.base, { qty: clampRefineQty($event.target.value) }); $event.target.value = c.refine.qty">
            <span class="mining-echo__hint">SCU</span>
          </div>
        </div>
      </div>

      <div v-if="rv.result" class="mining-echo__stats mt-3">
        <div class="mining-echo__stat mining-echo__stat--accent">
          <div class="mining-echo__stat-label">預估產出</div>
          <div class="mining-echo__stat-value">{{ fmtScu(rv.result.output) }} <small>SCU</small></div>
        </div>
        <div class="mining-echo__stat">
          <div class="mining-echo__stat-label">預估成本</div>
          <div class="mining-echo__stat-value">{{ rv.result.cost !== null ? fmtInt(rv.result.cost) : '—' }} <small v-if="rv.result.cost !== null">aUEC</small></div>
        </div>
        <div class="mining-echo__stat">
          <div class="mining-echo__stat-label">預估時間</div>
          <div class="mining-echo__stat-value">{{ fmtDuration(rv.result.minutes) }}</div>
        </div>
        <template v-for="pf in [rv.profit]" :key="'pf'">
          <div class="mining-echo__stat" :class="{ 'mining-echo__stat--accent': pf.better === 'refine' }">
            <div class="mining-echo__stat-label">預估收入</div>
            <div class="mining-echo__stat-value" :class="{ 'mining-echo__stat-value--ok': pf.better === 'refine' }">{{ pf.income !== null ? fmtInt(pf.income) : '—' }} <small v-if="pf.income !== null">aUEC</small></div>
          </div>
          <div class="mining-echo__stat" :class="{ 'mining-echo__stat--accent': pf.better === 'refine' }">
            <div class="mining-echo__stat-label">預估利潤</div>
            <div class="mining-echo__stat-value" :class="pf.better === 'refine' ? 'mining-echo__stat-value--ok' : pf.profit !== null && pf.profit < 0 ? 'sf-bad' : ''">{{ pf.profit !== null ? fmtInt(pf.profit) : '—' }} <small v-if="pf.profit !== null">aUEC</small></div>
          </div>
          <div class="mining-echo__stat" :class="{ 'mining-echo__stat--accent': pf.better === 'raw' }">
            <div class="mining-echo__stat-label">直接賣原礦</div>
            <div class="mining-echo__stat-value" :class="{ 'mining-echo__stat-value--ok': pf.better === 'raw' }">{{ pf.raw !== null ? fmtInt(pf.raw) : '—' }} <small v-if="pf.raw !== null">aUEC</small></div>
          </div>
        </template>
      </div>

      <!-- 所有「站點 × 方式」組合，預設產出多的在前（點欄位名稱排序），先列 10 筆；點一列就套用 -->
      <div v-if="rv.combos.length" class="mt-3">
        <div class="d-flex align-items-center gap-2 mb-1">
          <span class="mining-echo__hint">站點 × 方式組合（{{ rv.combos.length }}）：</span>
          <button v-if="rv.combos.length > COMBO_PREVIEW" type="button" class="btn btn-sm btn-info ms-auto"
            @click="setRefine(rv.base, { open: !rv.open })">{{ rv.open ? '收起' : '顯示全部' }}</button>
        </div>
        <div style="overflow-x:auto">
          <table class="table align-middle mb-0 mining-echo__table">
            <thead>
              <tr>
                <SortTh :sort="comboSort" field="station" class="ps-2">精煉站</SortTh>
                <SortTh :sort="comboSort" field="method">方式</SortTh>
                <SortTh :sort="comboSort" field="output" class="text-end">產出</SortTh>
                <SortTh :sort="comboSort" field="cost" class="text-end">成本</SortTh>
                <SortTh :sort="comboSort" field="minutes" class="pe-2 text-end">時間</SortTh>
              </tr>
            </thead>
            <tbody>
              <tr v-for="c in rv.comboRows" :key="c.station + '|' + c.method"
                :class="{ 'mining-echo__row--picked': c.station === rv.station && c.method === rv.method }"
                role="button" tabindex="0" :aria-pressed="c.station === rv.station && c.method === rv.method ? 'true' : 'false'"
                @click="setRefine(rv.base, { station: c.station, method: c.method })"
                @keydown.enter.self.prevent="setRefine(rv.base, { station: c.station, method: c.method })"
                @keydown.space.self.prevent="setRefine(rv.base, { station: c.station, method: c.method })">
                <td class="ps-2">{{ c.station || '不指定' }}<span v-if="c.bonus" class="ms-1" :class="c.bonus > 0 ? 'sf-good' : 'sf-bad'">{{ fmtBonus(c.bonus) }}</span></td>
                <td>{{ c.method }}</td>
                <td class="text-end fw-bold">{{ fmtScu(c.output) }} SCU</td>
                <td class="text-end">{{ c.cost !== null ? `${fmtInt(c.cost)} aUEC` : '—' }}</td>
                <td class="pe-2 text-end">{{ fmtDuration(c.minutes) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      </template>
      <div v-else>
        <div class="d-flex align-items-center gap-2 mb-1">
          <span class="mining-echo__hint">推薦組合（{{ rv.ranked.length }}）：</span>
          <button v-if="rv.ranked.length > COMBO_PREVIEW" type="button" class="btn btn-sm btn-info ms-auto"
            @click="setRefine(rv.base, { open: !rv.open })">{{ rv.open ? '收起' : '顯示全部' }}</button>
        </div>
        <div style="overflow-x:auto">
          <table class="table align-middle mb-0 mining-echo__table">
            <thead>
              <tr>
                <th class="ps-2 text-end">#</th>
                <th>精煉站</th>
                <th>方式</th>
                <th class="text-end">產率等級</th>
                <th class="text-end">成本等級</th>
                <th class="pe-2 text-end">速度等級</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(c, i) in rv.rankedRows" :key="c.station + '|' + c.method">
                <td class="ps-2 text-end mining-echo__hint">{{ i + 1 }}</td>
                <td>{{ c.station || '—' }}<span v-if="c.station" class="ms-1" :class="c.bonus > 0 ? 'sf-good' : c.bonus < 0 ? 'sf-bad' : ''">{{ fmtBonus(c.bonus) }}</span></td>
                <td>{{ c.method || '—' }}</td>
                <td class="text-end text-nowrap mining-echo__level">{{ fmtRefineLevel(c.r_yield, 'yield') }}</td>
                <td class="text-end text-nowrap mining-echo__level">{{ fmtRefineLevel(c.r_cost, 'cost') }}</td>
                <td class="pe-2 text-end text-nowrap mining-echo__level">{{ fmtRefineLevel(c.r_speed, 'speed') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import SortTh from '@/components/SortTh.vue'
import { fmtBonus, fmtRefineLevel } from '@/utils/refinery'
import { locationLabel } from '@/utils/uexCommodity'

const props = defineProps({
  /** composables/useMineralMarket.js 的回傳 */
  market: { type: Object, required: true },
  /** 礦物：{ resource_key, resource_name, uex } */
  group: { type: Object, required: true },
  /** 載入中、沒有資料時顯示說明（獨立視窗用；礦物回波卡片沒有就整塊不顯示） */
  showEmpty: { type: Boolean, default: false },
})
const {
  card, loadRefinery, loadSellFor, refineryLoading, refineryVersion, refineryHasTrend, refineryHasCapacity,
  refineryOpen, refinerySort, toggleRefinery, REFINERY_PREVIEW, methodSort,
  setRefine, comboSort, clampRefineQty, REFINE_SLIDER_MAX, REFINE_QTY_MAX, COMBO_PREVIEW,
  fmtScu, fmtInt, fmtDuration, fmtMinutes,
} = props.market
const c = computed(() => card(props.group))
const uid = `mm-refine-${Math.random().toString(36).slice(2, 8)}`
onMounted(() => { loadRefinery(); loadSellFor([props.group]) })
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
.mining-echo__level { color: var(--me-accent); letter-spacing: .05em; }
.mining-echo__refine { border-top: 1px dashed var(--me-border); padding-top: 0.75rem; }
.mining-echo__stats {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .6rem; margin-bottom: .75rem;
}
.mining-echo__stat {
  background: var(--sf-inset); border: 1px solid var(--me-border); border-radius: .4rem; padding: .6rem .5rem; text-align: center;
}
.mining-echo__stat--accent { border-color: var(--me-border-hi); }
.mining-echo__stat-label { font-size: var(--sf-fs-sm); letter-spacing: .08em; color: var(--me-text-dim); margin-bottom: .2rem; }
.mining-echo__stat-value { font-size: var(--sf-fs-lg); font-weight: 800; overflow-wrap: anywhere; }
.mining-echo__stat-value small { font-size: .7em; font-weight: 600; opacity: .75; }
.mining-echo__stat-value--ok { color: rgb(var(--bs-success-rgb)); }
.mining-echo__qty { width: 7rem; }
.mining-echo__row--picked td { background: rgba(var(--sf-accent-rgb), .12); }
.mining-echo__table tbody tr[role="button"] { cursor: pointer; }
.mining-echo__range {
  -webkit-appearance: none; appearance: none; height: .45rem; border-radius: 999px; cursor: pointer;
  background: linear-gradient(to right, var(--me-accent) var(--me-fill, 10%), var(--me-border) var(--me-fill, 10%));
}
.mining-echo__range::-webkit-slider-thumb {
  -webkit-appearance: none; width: 1.1rem; height: 1.1rem; border-radius: 50%;
  background: var(--me-accent); border: 2px solid var(--sf-text-strong);
}
.mining-echo__range::-moz-range-thumb {
  width: 1.1rem; height: 1.1rem; border-radius: 50%; background: var(--me-accent); border: 2px solid var(--sf-text-strong);
}
</style>
