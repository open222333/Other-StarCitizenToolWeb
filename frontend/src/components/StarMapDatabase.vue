<!--
  資料庫 › 星圖（唯讀，不用登入）：3D 星圖（StarMap3D.vue）＋兩種看法：
    地點：全部可以量子航行的地點（GET /starmap/nav/places，跟航線規劃同一份），依名稱、類型、設施篩選；
          預設只標太空站與城市（地表前哨站很多，清掉類型就全部列出）。
    礦物產地：選礦物，標出挖得到的地點（MineralStarMap.vue）。
  點標記或天體：左下角顯示名稱、設施，以及那裡挖得到的礦物（按了切到那種礦物的產地）。
  條件、目前的星系記在網址。
-->
<template>
  <div>
    <div :class="[cardClass, 'sf-search', 'mb-3']">
      <div class="card-body py-3">
        <div class="d-flex align-items-center justify-content-between mb-2">
          <SfChoice id="smdb-view" v-model="view" :options="VIEWS" label="看法" required />
          <button v-if="view === 'places'" type="button" class="btn btn-sm btn-warning" :disabled="!hasFilter" @click="clearFilters">清除全部</button>
        </div>
        <div v-if="view === 'places'" class="row g-2 align-items-start">
          <div class="col-12 col-md-4">
            <label class="form-label small fw-semibold mb-1" for="smdb-q">地點名稱</label>
            <input id="smdb-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="中英文皆可" autocomplete="off">
          </div>
          <div class="col-6 col-md-4">
            <label class="form-label small fw-semibold mb-1" for="smdb-type">類型</label>
            <MultiSelectFilter id="smdb-type" v-model="types" :options="typeOptions" label="類型" placeholder="全部" block searchable />
          </div>
          <div class="col-6 col-md-4">
            <label class="form-label small fw-semibold mb-1" for="smdb-fac">設施</label>
            <MultiSelectFilter id="smdb-fac" v-model="facilities" :options="FACILITIES" label="設施" placeholder="全部" block />
          </div>
        </div>
        <div v-else class="row g-2 align-items-start">
          <div class="col-12 col-md-6">
            <label class="form-label small fw-semibold mb-1" for="smdb-mineral">礦物</label>
            <select id="smdb-mineral" v-model="mineralKey" class="form-select form-select-sm">
              <option value="">選擇礦物</option>
              <option v-for="m in mineralOptions" :key="m.key" :value="m.key">{{ m.label }}</option>
            </select>
          </div>
        </div>
      </div>
    </div>

    <SfState :loading="loading" :error="failed ? '讀取星圖失敗。' : ''" @retry="load">
      <MineralStarMap v-if="view === 'minerals' && mineral" v-model:system="system" :occurrences="mineral.all" :fetcher="fetcher" :focus="focusKey">
        <template #info="{ item }"><StarMapPlaceInfo :minerals="mineralsAt(item)" @pick="showMineral" /></template>
      </MineralStarMap>
      <template v-else>
        <StarMap3D ref="mapRef" v-model:system="system" :map="starMapBase" :markers="view === 'places' ? markers : []" :focus="focusKey">
          <template #info="{ item }">
            <StarMapPlaceInfo :facilities="facilitiesAt(item)" :minerals="mineralsAt(item)" @pick="showMineral" />
          </template>
        </StarMap3D>
        <template v-if="view === 'places'">
          <div class="small text-muted mt-2 mb-1">{{ hereMarkers.length }} 個地點</div>
          <div class="smdb-list">
            <button v-for="m in hereMarkers.slice(0, listMax)" :key="m.key" type="button" class="btn btn-sm btn-info" @click="mapRef?.flyToMarker(m.key)">{{ m.label }}</button>
            <button v-if="hereMarkers.length > listMax" type="button" class="btn btn-sm btn-secondary" @click="listMax = Infinity">顯示全部 {{ hereMarkers.length }} 個</button>
          </div>
        </template>
      </template>
    </SfState>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import MineralStarMap from '@/components/MineralStarMap.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfState from '@/components/SfState.vue'
import StarMap3D from '@/components/StarMap3D.vue'
import StarMapPlaceInfo from '@/components/StarMapPlaceInfo.vue'
import { urlArr, urlStr, useUrlSync } from '@/composables/useUrlSync'
import { buildMinerals, loadMining, miningDeposits, miningLocations, placeKey } from '@/utils/mineralPlaces'
import { filterByName } from '@/utils/nameSearch'
import { loadNavPlaces, navPlaces } from '@/utils/navBase'
import { loadStarMap, placeMarker, starMapBase } from '@/utils/starMap'

const props = defineProps({
  fetcher: { type: Function, required: true },
  active: { type: Boolean, default: true },
  cardClass: { type: String, default: 'card' },
  urlPrefix: { type: String, default: '' },
})

const VIEWS = [{ value: 'places', label: '地點' }, { value: 'minerals', label: '礦物產地' }]
/** 設施：地點資料的布林欄位（src/models/nav.py 的 node_brief） */
const FACILITIES = [{ value: 'services', label: '載具服務（補給、加油）' }, { value: 'loading_dock', label: '外部貨運' },
  { value: 'freight_elevator', label: '貨梯' }, { value: 'xl_hangar', label: '特大機庫' }, { value: 'docking', label: '對接口' }]
/** 預設標出來的類型：太空站、城市 */
const MAIN_TYPES = ['Manmade', 'Manmade_VisibleOnInteraction', 'LandingZone']
const LIST_PREVIEW = 60

// ── 資料 ──
const loading = ref(false)
const failed = ref(false)
let loaded = false
async function load() {
  loading.value = true
  const ok = await Promise.all([loadStarMap(props.fetcher), loadNavPlaces(props.fetcher), loadMining(props.fetcher)])
  loading.value = false
  failed.value = !(ok[0] && ok[1])   // 礦物讀不到時星圖照樣能用
  loaded = !failed.value
}
watch(() => props.active, (on) => { if (on && !loaded && !loading.value) load() }, { immediate: true })

// ── 條件 ──
const view = ref('places')
const system = ref('')
const query = ref('')
const facilities = ref([])
const mineralKey = ref('')
const focusKey = ref('')
const listMax = ref(LIST_PREVIEW)
const typeOf = p => p.type_zh || p.type || '其他'
const typeOptions = computed(() => [...new Set(navPlaces.value.map(typeOf))].map(t => ({ value: t, label: t }))
  .sort((a, b) => a.label.localeCompare(b.label, 'zh-Hant')))
/** null＝沒動過（用預設的太空站、城市） */
const pickedTypes = ref(null)
const mainTypes = computed(() => [...new Set(navPlaces.value.filter(p => MAIN_TYPES.includes(p.type)).map(typeOf))])
const types = computed({ get: () => pickedTypes.value ?? mainTypes.value, set: (v) => { pickedTypes.value = v } })
const hasFilter = computed(() => !!(query.value.trim() || types.value.length || facilities.value.length))
function clearFilters() {
  query.value = ''
  types.value = []
  facilities.value = []
}

// ── 地點 ──
// 打名稱時不套預設的類型（找得到地表前哨站）
const shownPlaces = computed(() => {
  const only = query.value.trim() && pickedTypes.value === null ? [] : types.value
  return filterByName(navPlaces.value.filter(p => p.p && (!only.length || only.includes(typeOf(p))) && facilities.value.every(f => p[f])),
    query.value, p => [p.name, p.name_zh]).rows
})
// 有設施的（太空站、城市）排前面：畫面上合併成一群時先列它們的名稱，不是通訊陣列
const hasFacility = p => FACILITIES.some(f => p[f.value])
const markers = computed(() => [...shownPlaces.value].sort((a, b) => hasFacility(b) - hasFacility(a)).map(placeMarker))
const hereMarkers = computed(() => markers.value.filter(m => m.system_key === system.value))
watch([markers, system], () => { listMax.value = LIST_PREVIEW })
const mapRef = ref(null)
const placeById = computed(() => new Map(navPlaces.value.map(p => [p.id, p])))
/** 選到的是單一地點才列設施（合併的一群不列） */
function facilitiesAt(item) {
  const p = item.keys?.length === 1 ? placeById.value.get(item.keys[0]) : null
  return p ? FACILITIES.filter(f => p[f.value]).map(f => f.label) : []
}

// ── 礦物 ──
const minerals = computed(() => buildMinerals(miningDeposits.value, miningLocations.value).filter(m => m.all.length))
const mineralLabel = m => m.name_zh || m.name
const mineralOptions = computed(() => minerals.value.map(m => ({ key: m.key, label: m.name_zh ? `${m.name_zh}（${m.name}）` : m.name }))
  .sort((a, b) => a.label.localeCompare(b.label, 'zh-Hant')))
const mineral = computed(() => minerals.value.find(m => m.key === mineralKey.value) || null)
/** 地點（小寫的「星系|名稱」）→ 那裡挖得到的礦物 */
const mineralsByPlace = computed(() => {
  const map = new Map()
  for (const m of minerals.value) {
    for (const k of new Set(m.all.map(o => placeKey(o).toLowerCase()))) {
      if (!map.has(k)) map.set(k, [])
      map.get(k).push({ key: m.key, label: mineralLabel(m) })
    }
  }
  return map
})
const mineralsAt = item => [...new Map((item.names || [])
  .flatMap(n => mineralsByPlace.value.get(`${system.value}|${n}`.toLowerCase()) || []).map(m => [m.key, m])).values()]
function showMineral(key) {
  focusKey.value = ''
  mineralKey.value = key
  view.value = 'minerals'
}

// 分享連結：t 沒帶＝預設類型、t=all＝不限
useUrlSync(props.urlPrefix, {
  active: () => props.active,
  read(q) {
    if (VIEWS.some(v => v.value === urlStr(q.v))) view.value = urlStr(q.v)
    system.value = urlStr(q.sys)
    query.value = urlStr(q.q)
    if (q.t) pickedTypes.value = urlStr(q.t) === 'all' ? [] : urlArr(q.t)
    facilities.value = urlArr(q.fa)
    mineralKey.value = urlStr(q.mn)
  },
  write: () => ({
    v: view.value === 'places' ? '' : view.value, sys: system.value === Object.keys(starMapBase.value)[0] ? '' : system.value, q: query.value.trim(),
    t: pickedTypes.value === null ? '' : pickedTypes.value.length ? pickedTypes.value : 'all', fa: facilities.value,
    mn: view.value === 'minerals' ? mineralKey.value : '',
  }),
})
</script>

<style scoped>
.smdb-list { display: flex; flex-wrap: wrap; gap: .3rem; max-height: 14rem; overflow-y: auto; }
</style>
