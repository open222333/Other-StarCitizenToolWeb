<!--
  航線規劃 › 購買地點比較（跳出視窗）：匯入的購買地點（站點的 offers，utils/buyPlaces.js）列成表，
  比價格與「從起點直接去」的時間、距離、燃料（POST /starmap/nav/compare）；最便宜、最快的標色。
  每列的開關＝這站要不要加入規劃（emit toggle）。
-->
<template>
  <SfModal id="rp-compare" :open="open" title="購買地點比較" icon="bi bi-cart3" width="1000px" @update:open="v => $emit('update:open', v)">
    <div v-if="names.length > 1" class="mb-3">
      <span class="form-label small fw-semibold mb-1 d-block">購買項目</span>
      <SfChoice id="bpc-name" v-model="picked" :options="nameOptions" label="購買項目" required />
    </div>
    <div v-if="!startId" class="sf-chip sf-chip--warn mb-2">還沒選起點，只能比價格</div>
    <div v-else-if="error" class="mb-2"><span class="text-warning me-2">{{ error }}</span>
      <button type="button" class="btn btn-sm btn-primary" @click="load">重試</button></div>
    <div style="overflow-x: auto">
      <table class="table table-hover align-middle mb-0 sf-stack">
        <thead class="table-light">
          <tr>
            <th class="ps-3">規劃</th>
            <SortTh :sort="sort" field="label">地點</SortTh>
            <SortTh :sort="sort" field="price" class="text-end">價格</SortTh>
            <SortTh :sort="sort" field="time" class="text-end">航程時間</SortTh>
            <SortTh :sort="sort" field="distance" class="text-end">距離</SortTh>
            <SortTh :sort="sort" field="fuel" class="text-end pe-3">燃料</SortTh>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in sort.sorted.value" :key="r.stop.key">
            <td class="ps-3" data-label="規劃">
              <div class="form-check form-switch mb-0">
                <input class="form-check-input" type="checkbox" role="switch" :checked="r.stop.on" :disabled="!r.stop.on && full"
                  :aria-label="`${r.label} 加入規劃`" @change="$emit('toggle', r.stop, $event.target.checked)">
              </div>
            </td>
            <td class="sf-stack__title"><span class="fw-semibold">{{ r.label }}</span>
              <span class="d-block small text-muted">{{ r.path }}</span></td>
            <td class="text-end text-nowrap" :class="{ 'bpc-best': isBest(r, 'price') }" data-label="價格">{{ fmtAuec(r.price) }}</td>
            <td class="text-end text-nowrap" :class="{ 'bpc-best': isBest(r, 'time') }" data-label="航程時間">
              <span v-if="loading" class="spinner-border spinner-border-sm" aria-label="計算中"></span>
              <template v-else>{{ r.time === null ? '—' : fmtTime(r.time) }}
                <span v-if="r.fuelShort" class="sf-chip sf-chip--warn mb-0">要補油</span></template>
            </td>
            <td class="text-end text-nowrap" data-label="距離">{{ r.distance === null ? '—' : fmtDist(r.distance) }}</td>
            <td class="text-end text-nowrap pe-3" data-label="燃料">{{ r.fuel === null ? '—' : fmtNum(r.fuel, 1) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </SfModal>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import SfChoice from '@/components/SfChoice.vue'
import SfModal from '@/components/SfModal.vue'
import SortTh from '@/components/SortTh.vue'
import { useTableSort } from '@/composables/useTableSort'
import { getJson } from '@/utils/getJson'
import { fmtDist, fmtNum, fmtTime, placeLabel, placePath } from '@/utils/navFormat'
import { fmtAuec } from '@/utils/uexCommodity'

const props = defineProps({
  open: { type: Boolean, default: false },
  fetcher: { type: Function, required: true },
  /** 有 offers 的站點（RoutePlanner 的 stops） */
  stops: { type: Array, required: true },
  /** 地點 id → 地點 */
  placeById: { type: Map, required: true },
  startId: { type: String, default: '' },
  /** 船、量子引擎、起始油量：{ ship, quantum_drive, start_fuel } */
  params: { type: Object, default: () => ({}) },
  /** 加入規劃的已經到上限 */
  full: { type: Boolean, default: false },
})
defineEmits(['update:open', 'toggle'])

// 後端一次最多 40 個（nav.MAX_WAYPOINTS）
const BATCH = 40
const names = computed(() => [...new Set(props.stops.flatMap(s => s.offers.map(o => o.name)))])
const nameOptions = computed(() => names.value.map(n => ({ value: n, label: n })))
const picked = ref('')
const name = computed(() => (names.value.includes(picked.value) ? picked.value : names.value[0] || ''))
watch(name, n => { picked.value = n }, { immediate: true })

const trips = ref(new Map())
const loading = ref(false)
const error = ref('')
let seq = 0
async function load() {
  const mine = ++seq
  trips.value = new Map()
  error.value = ''
  if (!props.startId) return
  loading.value = true
  const ids = [...new Set(props.stops.map(s => s.id))]
  const out = new Map()
  for (let i = 0; i < ids.length; i += BATCH) {
    const res = await getJson(props.fetcher, '/starmap/nav/compare', { method: 'POST',
      body: JSON.stringify({ start: props.startId, places: ids.slice(i, i + BATCH), ...props.params }) }, '計算航程失敗。')
    if (mine !== seq) return
    if (!res.ok) { error.value = res.message; break }
    res.data.forEach(r => out.set(r.id, r))
  }
  loading.value = false
  trips.value = out
}
watch(() => props.open, (o) => { if (o) load() })

const rows = computed(() => props.stops.filter(s => s.offers.some(o => o.name === name.value)).map((s) => {
  const place = props.placeById.get(s.id)
  const t = trips.value.get(s.id)
  return { stop: s, label: place ? placeLabel(place) : s.text, path: place ? placePath(place) : '',
    price: s.offers.find(o => o.name === name.value)?.price ?? null,
    time: t?.time ?? null, distance: t?.distance ?? null, fuel: t?.fuel ?? null, fuelShort: !!t?.fuel_short }
}))
const sort = useTableSort(rows, { key: 'price' })
const best = computed(() => Object.fromEntries(['price', 'time'].map((k) => {
  const vals = rows.value.map(r => r[k]).filter(v => v !== null)
  return [k, vals.length > 1 ? Math.min(...vals) : null]
})))
const isBest = (r, k) => best.value[k] !== null && r[k] === best.value[k]
</script>

<style scoped>
.bpc-best { color: var(--sf-accent-2-text, var(--sf-accent-2)) !important; font-weight: 700; }
</style>
