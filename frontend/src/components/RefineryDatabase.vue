<!--
  玩家頁「資料庫 › 精煉站」（唯讀，不用登入）。三種看法：
    依精煉站：一站一列——地點、最高／最低的產量加成、平均、估算容量；選了礦物就改成每種礦物一欄（選兩種以上多一欄合計），
              展開看全部礦物的加成與那個地點的設施。
    依礦物：一種礦物一列——加成最高、最低的精煉站，展開是全部精煉站的排名。
    精煉方式：九種方式的產率／成本／速度等級。
  資料：GET /mining/refineries（src/models/uex_refinery_yield.py 的 list_stations）、GET /mining/refinery-methods，
  同步項目「UEX 精煉」；篩選、排序都在前端。加成沒列到的礦物是 UEX 沒有資料，不是 0%。
-->
<template>
  <div class="sf-split">
    <div :class="[cardClass, 'sf-search', 'mb-3']">
      <div class="card-body py-3">
        <div class="d-flex align-items-center justify-content-between mb-2">
          <span class="form-label small fw-semibold mb-0">搜尋條件</span>
          <button v-if="mode !== 'methods'" type="button" class="btn btn-sm btn-warning" :disabled="!hasFilter" @click="clearFilters">清除全部</button>
        </div>
        <SfChoice id="rdb-mode" v-model="mode" :options="MODE_OPTIONS" label="查詢方式" required />
        <div v-if="mode !== 'methods'" class="row g-2 align-items-start mt-1">
          <div class="col col-md-4">
            <label class="form-label small fw-semibold mb-1" for="rdb-q">{{ mode === 'stations' ? '精煉站名稱' : '礦物名稱' }}</label>
            <input id="rdb-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="中英文皆可" autocomplete="off">
          </div>
          <SfFilterSheet :count="sheetCount" @clear="clearSheet">
            <div v-if="mode === 'stations'" class="col-12 col-md-4">
              <label class="form-label small fw-semibold mb-1" for="rdb-mineral">礦物</label>
              <MultiSelectFilter id="rdb-mineral" :model-value="minerals" :options="mineralOptions" label="礦物" placeholder="全部" block searchable
                @update:model-value="pickMinerals" />
            </div>
            <div v-if="mode === 'stations'" class="col-12 col-md-4">
              <label class="form-label small fw-semibold mb-1" for="rdb-fac">設施</label>
              <MultiSelectFilter id="rdb-fac" v-model="facilities" :options="facilityOptions" label="設施" placeholder="全部" block searchable />
            </div>
            <LocationAreaFilter v-model:systems="systems" v-model:planets="planets" v-model:locations="places" :areas="areas" />
            <div v-if="mode === 'stations' && minerals.length" class="col-12">
              <span class="form-label small fw-semibold mb-1 d-block">產量加成</span>
              <div class="sf-pills sf-pills--field"><SfToggle v-model="positiveOnly">只看正加成</SfToggle></div>
            </div>
          </SfFilterSheet>
        </div>
      </div>
    </div>

    <SfState :loading="loading" :error="error" :empty="loaded && !shownCount" :empty-text="stations.length ? '沒有符合條件的資料。' : '尚無精煉站資料。'" @retry="load">
      <!-- ── 依精煉站 ── -->
      <template v-if="mode === 'stations'">
        <SortSelect v-if="isPhone" class="mb-2" :sort="stationSort" :options="stationSortOptions" />
        <div :class="cardClass"><div class="card-body p-0"><div style="overflow-x: auto">
          <table class="table table-hover align-middle mb-0 sf-stack">
            <thead class="table-light">
              <tr>
                <SortTh :sort="stationSort" field="label" class="ps-3">精煉站</SortTh>
                <SortTh :sort="stationSort" field="areaLabel">星系 › 行星</SortTh>
                <template v-if="picked.length">
                  <SortTh v-for="m in picked" :key="m.value" :sort="stationSort" :field="`m_${m.value}`" class="text-end">{{ m.short }}</SortTh>
                  <SortTh v-if="picked.length > 1" :sort="stationSort" field="picked" class="text-end">合計</SortTh>
                </template>
                <template v-else>
                  <SortTh :sort="stationSort" field="best">最高加成</SortTh>
                  <SortTh :sort="stationSort" field="worst">最低加成</SortTh>
                  <SortTh :sort="stationSort" field="avg" class="text-end">平均</SortTh>
                </template>
                <SortTh :sort="stationSort" field="capacity_pct" class="text-end">估算容量</SortTh>
                <th class="pe-3"></th>
              </tr>
            </thead>
            <tbody>
              <template v-for="s in stationSort.sorted.value" :key="s.id">
                <tr>
                  <td class="ps-3 sf-stack__title">
                    <span class="sf-name"><span class="fw-semibold">{{ locationZh(s.place) }}</span>
                      <span v-if="locationZh(s.place) !== s.place" class="sf-name__en">{{ s.place }}</span></span>
                  </td>
                  <td data-label="位置">{{ s.areaLabel || '—' }}</td>
                  <template v-if="picked.length">
                    <td v-for="m in picked" :key="m.value" class="text-end" :data-label="m.short"><b :class="bonusClass(s[`m_${m.value}`])">{{ fmtBonus(s[`m_${m.value}`]) }}</b></td>
                    <td v-if="picked.length > 1" class="text-end" data-label="合計"><b :class="bonusClass(s.picked)">{{ fmtBonus(s.picked) }}</b></td>
                  </template>
                  <template v-else>
                    <td data-label="最高加成"><span v-for="y in s.top" :key="y.base" class="sf-chip me-1 mb-1">{{ shortName(y.commodity) }} <b :class="bonusClass(y.value)">{{ fmtBonus(y.value) }}</b></span><span v-if="!s.top.length" class="text-muted">—</span></td>
                    <td data-label="最低加成"><span v-for="y in s.low" :key="y.base" class="sf-chip me-1 mb-1">{{ shortName(y.commodity) }} <b :class="bonusClass(y.value)">{{ fmtBonus(y.value) }}</b></span><span v-if="!s.low.length" class="text-muted">—</span></td>
                    <td class="text-end" data-label="平均"><b :class="bonusClass(s.avg)">{{ fmtBonus(s.avg) }}</b></td>
                  </template>
                  <td class="text-end" data-label="估算容量">{{ fmtCapacity(s.capacity_pct) }}</td>
                  <td class="text-end pe-3 sf-stack__actions"><DetailButton :open="openId === s.id" @toggle="toggle(s.id)" /></td>
                </tr>
                <tr v-if="openId === s.id" class="sf-stack__detail">
                  <td :colspan="stationColspan" class="rdb-detail">
                    <DetailHead :title="locationLabel(s.place)" @close="openId = ''" />
                    <div class="fw-semibold mb-1">產量加成<span class="text-muted fw-normal ms-1">{{ s.yields.length }} 種</span></div>
                    <div v-if="!s.yields.length" class="text-muted">—</div>
                    <div class="rdb-grid">
                      <div v-for="y in s.yields" :key="y.base" class="rdb-line" :class="{ 'is-hit': minerals.includes(y.base) }">
                        <span>{{ commodityLabel({ name: y.commodity }) }}</span>
                        <span class="text-nowrap"><b :class="bonusClass(y.value)">{{ fmtBonus(y.value) }}</b><span v-if="trendText(y)" class="small text-muted ms-2">{{ trendText(y) }}</span></span>
                      </div>
                    </div>
                    <div class="fw-semibold mt-3 mb-1">設施</div>
                    <div v-if="!s.facilities.length" class="text-muted">—</div>
                    <span v-for="f in s.facilities" :key="f.key" class="sf-chip me-1 mb-1">{{ facilityLabel(f) }}</span>
                    <div class="small text-muted mt-2">
                      {{ [locationPathFull(s.location), s.faction, s.updated_at ? `更新 ${fmtUexTime(s.updated_at)}` : ''].filter(Boolean).join(' · ') }}
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div></div></div>
      </template>

      <!-- ── 依礦物 ── -->
      <template v-else-if="mode === 'minerals'">
        <SortSelect v-if="isPhone" class="mb-2" :sort="mineralSort" :options="MINERAL_SORTS" />
        <div :class="cardClass"><div class="card-body p-0"><div style="overflow-x: auto">
          <table class="table table-hover align-middle mb-0 sf-stack">
            <thead class="table-light">
              <tr>
                <SortTh :sort="mineralSort" field="label" class="ps-3">礦物</SortTh>
                <SortTh :sort="mineralSort" field="best">加成最高的精煉站</SortTh>
                <SortTh :sort="mineralSort" field="worst">加成最低的精煉站</SortTh>
                <SortTh :sort="mineralSort" field="avg" class="text-end">平均</SortTh>
                <SortTh :sort="mineralSort" field="count" class="text-end">精煉站數</SortTh>
                <th class="pe-3"></th>
              </tr>
            </thead>
            <tbody>
              <template v-for="m in mineralSort.sorted.value" :key="m.base">
                <tr>
                  <td class="ps-3 sf-stack__title">
                    <span class="sf-name"><span class="fw-semibold">{{ shortName(m.commodity) }}</span>
                      <span v-if="shortName(m.commodity) !== m.commodity" class="sf-name__en">{{ m.commodity }}</span></span>
                  </td>
                  <td data-label="最高"><b class="me-1" :class="bonusClass(m.best)">{{ fmtBonus(m.best) }}</b>{{ stationsText(m, m.best) }}</td>
                  <td data-label="最低"><b class="me-1" :class="bonusClass(m.worst)">{{ fmtBonus(m.worst) }}</b>{{ stationsText(m, m.worst) }}</td>
                  <td class="text-end" data-label="平均"><b :class="bonusClass(m.avg)">{{ fmtBonus(m.avg) }}</b></td>
                  <td class="text-end" data-label="精煉站數">{{ m.count }}</td>
                  <td class="text-end pe-3 sf-stack__actions"><DetailButton :open="openId === m.base" @toggle="toggle(m.base)" /></td>
                </tr>
                <tr v-if="openId === m.base" class="sf-stack__detail">
                  <td colspan="6" class="rdb-detail">
                    <DetailHead :title="commodityLabel({ name: m.commodity })" @close="openId = ''" />
                    <div class="rdb-grid">
                      <div v-for="r in m.rows" :key="r.station.id" class="rdb-line">
                        <span>{{ locationLabel(r.station.place) }}<span class="small text-muted ms-2">{{ locationZh(r.station.system) }}</span></span>
                        <b class="text-nowrap" :class="bonusClass(r.value)">{{ fmtBonus(r.value) }}</b>
                      </div>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div></div></div>
      </template>

      <!-- ── 精煉方式 ── -->
      <template v-else>
        <SortSelect v-if="isPhone" class="mb-2" :sort="methodSort" :options="METHOD_SORTS" />
        <div :class="cardClass"><div class="card-body p-0"><div style="overflow-x: auto">
          <table class="table table-hover align-middle mb-0 sf-stack">
            <thead class="table-light">
              <tr>
                <SortTh :sort="methodSort" field="name" class="ps-3">精煉方式</SortTh>
                <SortTh v-for="k in LEVEL_KINDS" :key="k.key" :sort="methodSort" :field="k.key" class="text-end pe-3">{{ k.label }}</SortTh>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in methodSort.sorted.value" :key="m.name">
                <td class="ps-3 sf-stack__title"><span class="fw-semibold">{{ m.name }}</span><span v-if="m.code" class="sf-chip ms-2 mb-0">{{ m.code }}</span></td>
                <td v-for="k in LEVEL_KINDS" :key="k.key" class="text-end pe-3" :data-label="k.label"><b :class="levelClass(m[k.key], k.key)">{{ fmtRefineLevel(m[k.key], k.key) }}</b></td>
              </tr>
            </tbody>
          </table>
        </div></div></div>
      </template>
    </SfState>
  </div>
</template>

<script setup>
import { computed, h, ref, watch } from 'vue'
import LocationAreaFilter from '@/components/LocationAreaFilter.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SfState from '@/components/SfState.vue'
import SfToggle from '@/components/SfToggle.vue'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { useTableSort } from '@/composables/useTableSort'
import { sortFromUrl, sortToUrl, urlArr, urlBool, urlStr, useUrlSync } from '@/composables/useUrlSync'
import { getJson } from '@/utils/getJson'
import { bonusClass, fmtBonus, fmtCapacity, fmtRefineLevel, levelClass } from '@/utils/refinery'
import {
  commodityLabel, commodityZh, fmtUexTime, loadCommodityZh, loadLocationZh, locationLabel, locationPathFull, locationZh,
} from '@/utils/uexCommodity'

const props = defineProps({
  fetcher: { type: Function, required: true },
  /** 分頁第一次變成可見才載入 */
  active: { type: Boolean, default: true },
  cardClass: { type: String, default: 'card' },
  /** 搜尋條件、排序、展開的那一筆記在網址上的前綴（composables/useUrlSync.js）；空＝不記 */
  urlPrefix: { type: String, default: '' },
})

const MODE_OPTIONS = [{ value: 'stations', label: '依精煉站' }, { value: 'minerals', label: '依礦物' }, { value: 'methods', label: '精煉方式' }]
const LEVEL_KINDS = [{ key: 'yield', label: '產率' }, { key: 'cost', label: '成本' }, { key: 'speed', label: '速度' }]
const MINERAL_SORTS = [{ field: 'label', label: '礦物' }, { field: 'best', label: '最高加成' }, { field: 'worst', label: '最低加成' },
  { field: 'avg', label: '平均' }]
const METHOD_SORTS = [{ field: 'name', label: '精煉方式' }, ...LEVEL_KINDS.map(k => ({ field: k.key, label: k.label }))]
/** 列表上「最高／最低加成」各列幾種 */
const TOP_N = 3

// 兩張表共用的小元件：展開按鈕、手機底部面板的標題列
const DetailButton = (p, { emit }) => h('button', {
  type: 'button', class: 'btn btn-sm btn-info text-nowrap', 'aria-expanded': p.open ? 'true' : 'false', onClick: () => emit('toggle'),
}, [h('i', { class: ['bi me-1', p.open ? 'bi-chevron-up' : 'bi-chevron-down'] }), '詳細'])
DetailButton.props = ['open']
DetailButton.emits = ['toggle']
const DetailHead = (p, { emit }) => h('div', { class: 'sf-sheet__head sf-stack__sheet-head' }, [
  h('h3', { class: 'sf-sheet__title' }, p.title),
  h('button', { type: 'button', class: 'btn btn-sm btn-secondary', 'aria-label': '關閉', onClick: () => emit('close') }, [h('i', { class: 'bi bi-x-lg' })]),
])
DetailHead.props = ['title']
DetailHead.emits = ['close']

const { isPhone } = useBreakpoint()
const shortName = name => commodityZh(name) || name
const facilityLabel = f => (f.label_zh && f.label_zh !== f.label ? `${f.label_zh}（${f.label}）` : f.label)
const mean = list => (list.length ? list.reduce((a, b) => a + b, 0) / list.length : null)

// ── 資料 ──
const stations = ref([])
const methods = ref([])
const loading = ref(false)
const loaded = ref(false)
const error = ref('')
async function load() {
  loading.value = true
  error.value = ''
  const [s, m] = await Promise.all([getJson(props.fetcher, '/mining/refineries'), getJson(props.fetcher, '/mining/refinery-methods')])
  loading.value = false
  if (!s.ok || !m.ok) { error.value = '讀取失敗。'; return }
  stations.value = s.data || []
  methods.value = (m.data?.methods || []).map(x => ({ name: x.name, code: x.code, ...x.ratings }))
  loaded.value = true
  loadLocationZh(stations.value.flatMap(x => [x.place, ...(x.location || [])]))
  loadCommodityZh([...new Set(stations.value.flatMap(x => x.yields.map(y => y.commodity)))])
}
watch(() => props.active, on => { if (on && !loaded.value && !loading.value) load() }, { immediate: true })

// ── 條件 ──
const mode = ref('stations')
const query = ref('')
const minerals = ref([])
const facilities = ref([])
const systems = ref([])
const planets = ref([])
const places = ref([])
const positiveOnly = ref(false)
const openId = ref('')
const toggle = (id) => { openId.value = openId.value === id ? '' : id }

const areas = computed(() => stations.value.map(s => ({ system: s.system, planet: s.planet, place: s.place })))
const mineralOptions = computed(() => [...new Map(stations.value.flatMap(s => s.yields.map(y => [y.base, y.commodity])))]
  .map(([value, name]) => ({ value, label: commodityLabel({ name }), short: shortName(name) }))
  .sort((a, b) => a.label.localeCompare(b.label, 'zh-Hant')))
const facilityOptions = computed(() => [...new Map(stations.value.flatMap(s => s.facilities.map(f => [f.key, facilityLabel(f)])))]
  .map(([value, label]) => ({ value, label })))
/** 選了的礦物（照選的順序） */
const picked = computed(() => minerals.value.map(b => mineralOptions.value.find(o => o.value === b)).filter(Boolean))

const sheetCount = computed(() => systems.value.length + planets.value.length + places.value.length
  + (mode.value === 'stations' ? minerals.value.length + facilities.value.length + (minerals.value.length && positiveOnly.value ? 1 : 0) : 0))
const hasFilter = computed(() => !!(query.value.trim() || sheetCount.value))
function clearSheet() {
  pickMinerals([])
  for (const r of [facilities, systems, planets, places]) r.value = []
  positiveOnly.value = false
}
function clearFilters() { query.value = ''; clearSheet() }
watch(mode, () => { query.value = ''; openId.value = '' }, { flush: 'sync' })

const inArea = s => (!systems.value.length || systems.value.includes(s.system)) && (!planets.value.length || planets.value.includes(s.planet))
  && (!places.value.length || places.value.includes(s.place))
const matches = (...names) => {
  const q = query.value.trim().toLowerCase()
  return !q || names.some(n => (n || '').toLowerCase().includes(q))
}

// ── 依精煉站 ──
const stationRows = computed(() => stations.value.filter(s => inArea(s) && matches(s.place, s.terminal, locationZh(s.place))
  && facilities.value.every(k => s.facilities.some(f => f.key === k))).map((s) => {
  const values = s.yields.map(y => y.value)
  const byBase = Object.fromEntries(s.yields.map(y => [y.base, y.value]))
  const chosen = minerals.value.map(b => byBase[b])
  return {
    ...s, label: locationZh(s.place), areaLabel: [s.system, s.planet].filter(Boolean).map(locationZh).join(' › '),
    top: s.yields.filter(y => y.value > 0).slice(0, TOP_N), low: s.yields.filter(y => y.value < 0).slice(-TOP_N).reverse(),
    best: values.length ? Math.max(...values) : null, worst: values.length ? Math.min(...values) : null, avg: mean(values),
    ...Object.fromEntries(minerals.value.map(b => [`m_${b}`, byBase[b] ?? null])),
    picked: chosen.some(v => v !== undefined) ? chosen.reduce((a, v) => a + (v || 0), 0) : null,
    allPositive: chosen.every(v => v > 0),
  }
}).filter(s => !minerals.value.length || !positiveOnly.value || s.allPositive))
const stationSort = useTableSort(stationRows, { key: 'areaLabel' })
const stationSortOptions = computed(() => [{ field: 'label', label: '精煉站' }, { field: 'areaLabel', label: '位置' },
  ...(picked.value.length
    ? [...picked.value.map(m => ({ field: `m_${m.value}`, label: m.short })), ...(picked.value.length > 1 ? [{ field: 'picked', label: '合計' }] : [])]
    : [{ field: 'best', label: '最高加成' }, { field: 'worst', label: '最低加成' }, { field: 'avg', label: '平均' }]),
  { field: 'capacity_pct', label: '估算容量' }])
const stationColspan = computed(() => 4 + (picked.value.length ? picked.value.length + (picked.value.length > 1 ? 1 : 0) : 3))
/** 選了礦物就把加成高的精煉站排前面；清掉後回到依位置排 */
function pickMinerals(list) {
  minerals.value = list
  if (list.length) stationSort.set(list.length > 1 ? 'picked' : `m_${list[0]}`, 'desc')
  else stationSort.set('areaLabel')
}
/** 近 7／30 天跟現在不一樣才顯示 */
function trendText(y) {
  return [['7 天', y.week], ['30 天', y.month]].filter(([, v]) => v !== null && v !== y.value).map(([t, v]) => `${t} ${fmtBonus(v)}`).join('、')
}

// ── 依礦物 ──
const mineralRows = computed(() => {
  const map = new Map()
  for (const s of stations.value.filter(inArea)) {
    for (const y of s.yields) {
      if (!map.has(y.base)) map.set(y.base, { base: y.base, commodity: y.commodity, rows: [] })
      map.get(y.base).rows.push({ station: s, value: y.value })
    }
  }
  return [...map.values()].filter(m => matches(m.commodity, commodityZh(m.commodity)))
    .map((m) => {
      const rows = m.rows.sort((a, b) => b.value - a.value)
      return { ...m, label: shortName(m.commodity), rows, count: rows.length, best: rows[0].value, worst: rows.at(-1).value, avg: mean(rows.map(r => r.value)) }
    })
})
const mineralSort = useTableSort(mineralRows, { key: 'label' })
/** 同分的精煉站：列前兩個，其他寫「等 n 處」 */
function stationsText(m, value) {
  const names = m.rows.filter(r => r.value === value).map(r => locationZh(r.station.place))
  return names.slice(0, 2).join('、') + (names.length > 2 ? ` 等 ${names.length} 處` : '')
}

// ── 精煉方式 ──
const methodSort = useTableSort(methods, { key: 'yield', dir: 'desc' })
const shownCount = computed(() => ({ stations: stationRows, minerals: mineralRows, methods })[mode.value].value.length)

const sortOf = () => ({ stations: stationSort, minerals: mineralSort, methods: methodSort })[mode.value]
useUrlSync(props.urlPrefix, {
  active: () => props.active,
  read(q) {
    if (MODE_OPTIONS.some(m => m.value === urlStr(q.m))) mode.value = urlStr(q.m)
    query.value = urlStr(q.q)
    minerals.value = urlArr(q.mn)
    facilities.value = urlArr(q.fa)
    systems.value = urlArr(q.sys)
    planets.value = urlArr(q.pl)
    places.value = urlArr(q.pc)
    positiveOnly.value = urlBool(q.po)
    sortFromUrl(sortOf(), q)
    openId.value = urlStr(q.o)
  },
  write: () => ({
    m: mode.value === 'stations' ? '' : mode.value, q: query.value.trim(), mn: minerals.value, fa: facilities.value,
    sys: systems.value, pl: planets.value, pc: places.value, po: positiveOnly.value,
    ...sortToUrl(sortOf(), { stations: 'areaLabel', minerals: 'label', methods: '' }[mode.value]), o: openId.value,
  }),
})
</script>

<style scoped>
.rdb-detail { background: var(--sf-chip-bg); padding: .75rem 1rem !important; }
.rdb-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 23rem), 1fr)); gap: 0 1.5rem; }
.rdb-line { display: flex; justify-content: space-between; align-items: baseline; gap: .75rem; padding: .3rem .35rem; border-bottom: 1px solid var(--sf-border); }
.rdb-line.is-hit { background: rgba(var(--sf-accent-rgb), .15); }
</style>
