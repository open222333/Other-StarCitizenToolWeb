<!--
  後台「物品」：物品資料庫（item_master，唯讀）。

  資料由 tasks/scdata_sync.py 的「物品」同步項目從 Star Citizen Wiki API 同步（跟艦船、藍圖同一套），
  遊戲資料只能透過同步整批更新，這裡唯一能改的是「玩家頁面顯示」（PlayerVisibleToggle，
  src/models/visibility.py 的 items；名稱是佔位／測試用的自動不顯示）。

  列表：GET /item/?with_prices=1（後端分頁、多選篩選、排序白名單見 ItemMaster.SORTABLE_FIELDS），
  遊戲內價格來自 UEX（src/models/uex_item_price.py，「UEX 價格」同步項目，需 token）：
  最低購買價、最高收購價與地點數。點名稱展開詳細資料（components/ItemDetail.vue：
  基本欄位、遊戲內說明的數值、購買／收購地點）。
-->
<template>
  <div>
    <h5 class="mb-3 fw-bold"><i class="bi bi-database me-2 text-primary"></i>物品 Item</h5>

    <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；名稱打字停 300ms 就查 -->
    <AdminSearchCard :active="hasActiveFilters" :copy-link="imUrl.flushNow" @clear="resetFilters">
      <AdminSearchField label="名稱（英文／中文）" for-id="item-q" col="col-12 col-md-6 col-xl-3">
        <input id="item-q" v-model="nameQuery" type="search" class="form-control form-control-sm" placeholder="輸入物品名稱">
      </AdminSearchField>
      <AdminSearchField label="來源" for-id="item-source" col="col-6 col-md-3 col-xl">
        <SfChoice id="item-source" :model-value="source" :options="[{ value: 'personal', label: '個人物品' }, { value: 'vehicle', label: '飛船組件' }]"
          label="來源" @update:model-value="v => { source = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="類型" for-id="item-type" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-type" :model-value="selectedTypes" label="類型" :options="typeOptions" searchable block placeholder="全部"
          @update:model-value="v => { selectedTypes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="子類型" for-id="item-sub-type" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-sub-type" :model-value="selectedSubTypes" label="子類型" :options="subTypeOptions" searchable block placeholder="全部"
          @update:model-value="v => { selectedSubTypes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="尺寸" for-id="item-size" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-size" :model-value="selectedSizes" label="尺寸" :options="sizeOptions" block placeholder="全部"
          @update:model-value="v => { selectedSizes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="等級" for-id="item-grade" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-grade" :model-value="selectedGrades" label="等級" :options="gradeOptions" block placeholder="全部"
          @update:model-value="v => { selectedGrades = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="類別" for-id="item-class" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-class" :model-value="selectedClasses" label="類別" :options="classOptions" block placeholder="全部"
          @update:model-value="v => { selectedClasses = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="製造商" for-id="item-manufacturer" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-manufacturer" :model-value="selectedManufacturers" label="製造商" :options="facets.manufacturers" searchable block placeholder="全部"
          @update:model-value="v => { selectedManufacturers = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="取得方式" for-id="item-acquire" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="item-acquire" :model-value="selectedAcquire" label="取得方式" :options="ITEM_ACQUIRE_OPTIONS" block placeholder="全部"
          @update:model-value="v => { selectedAcquire = v; reload(0) }" />
      </AdminSearchField>
      <LocationAreaFilter :areas="buyAreas" system-title="購買星系" planet-title="購買行星" location-title="購買地點" col-class="admin-search__area"
        :systems="buySystems" :planets="buyPlanets" :locations="buyPlaces"
        @update:systems="v => { buySystems = v; reload(0) }"
        @update:planets="v => { buyPlanets = v; reload(0) }"
        @update:locations="v => { buyPlaces = v; reload(0) }" />
      <AdminSearchField label="玩家頁面" for-id="item-visible" col="col-6 col-md-3 col-xl">
        <SfChoice id="item-visible" :model-value="playerVisible" :options="VISIBLE_CHOICES" label="玩家頁面"
          @update:model-value="v => { playerVisible = v; reload(0) }" />
      </AdminSearchField>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <template v-for="c in COLUMNS" :key="c.label">
                  <SortTh v-if="c.sort" :sort="sort" :field="c.sort" :class="[c.cls, 'text-nowrap']">{{ c.label }}</SortTh>
                  <th v-else :class="[c.cls, 'text-nowrap']">{{ c.label }}</th>
                </template>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="COLUMNS.length" :loading="loading" :error="loadFailed ? '讀取物品資料失敗。' : ''"
                :empty="!items.length" :empty-text="hasActiveFilters ? '沒有符合篩選條件的物品。' : '尚無物品資料'" @retry="reload(offset)">
              <template v-for="it in items" :key="it._id">
                <tr>
                  <td class="ps-3">
                    <button type="button" class="btn btn-link p-0 text-start fw-semibold text-decoration-none"
                      :aria-expanded="openId === it._id ? 'true' : 'false'" @click="openId = openId === it._id ? '' : it._id">
                      <i class="bi me-1" :class="openId === it._id ? 'bi-chevron-down' : 'bi-chevron-right'"></i>{{ it.name }}
                    </button>
                    <span v-if="it.name_zh" class="ms-1">（{{ it.name_zh }}）</span>
                    <div class="small text-muted">{{ it.class_name }}
                      <span v-if="it.same_name > 1" class="badge text-bg-warning ms-1" :title="sameNameHint(it)">同名 {{ it.same_name }} 筆</span></div>
                  </td>
                  <td class="small">
                    {{ it.type ? (itemTypeZh(it.type) || it.type) : '—' }}
                    <div v-if="itemTypeZh(it.type)" class="text-muted">{{ it.type }}</div>
                    <div v-if="it.sub_type && it.sub_type !== 'UNDEFINED'" class="text-muted">
                      {{ itemSubTypeZh(it.sub_type) || it.sub_type }}
                    </div>
                  </td>
                  <td class="text-end small">{{ it.size ?? '—' }}</td>
                  <td class="text-end small">{{ it.grade ?? '—' }}
                    <div v-if="it.item_class" class="text-muted text-nowrap">{{ itemClassZh(it.item_class) || it.item_class }}</div>
                  </td>
                  <td class="small">{{ manufacturerLabel(it.manufacturer_name, it.manufacturer_code) }}</td>
                  <td class="text-end small text-nowrap">{{ it.volume_scu ? fmtNum(it.volume_scu) : '—' }}</td>
                  <td class="text-end small text-nowrap">
                    <template v-if="it.uex_price?.buy_min">{{ fmtAuec(it.uex_price.buy_min) }}
                      <div class="text-muted">{{ it.uex_price.buy_count }} 處</div></template>
                    <span v-else class="text-muted">—</span>
                  </td>
                  <td class="text-end small text-nowrap">
                    <template v-if="it.uex_price?.sell_max">{{ fmtAuec(it.uex_price.sell_max) }}
                      <div class="text-muted">{{ it.uex_price.sell_count }} 處</div></template>
                    <span v-else class="text-muted">—</span>
                  </td>
                  <td class="pe-3"><PlayerVisibleToggle dataset="items" :doc-id="it._id" :row="it" /></td>
                </tr>
                <tr v-if="openId === it._id">
                  <td :colspan="COLUMNS.length" class="ps-3 pe-3 py-2 detail-cell">
                    <ItemDetail :item="it" />
                  </td>
                </tr>
              </template>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading" admin @page="reload" />
  </div>
</template>

<script setup>
import { VISIBLE_CHOICES } from '@/utils/adminChoices'
import { sameNameHint } from '@/utils/itemSameName'
import { manufacturerLabel } from '@/utils/vehicle'
import SfChoice from '@/components/SfChoice.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { itemApi } from '@/api'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import SortTh from '@/components/SortTh.vue'
import SfPager from '@/components/SfPager.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import { useTableSort } from '@/composables/useTableSort'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { urlArr, urlStr } from '@/composables/useUrlSync'
import AdminSearchField from '@/components/AdminSearchField.vue'
import ItemDetail from '@/components/ItemDetail.vue'
import LocationAreaFilter from '@/components/LocationAreaFilter.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import PlayerVisibleToggle from '@/components/PlayerVisibleToggle.vue'
import { itemClassOption, itemClassZh, itemSubTypeOption, itemSubTypeZh, itemTypeOption, itemTypeZh, loadItemClassZh,
  loadItemTypeZh } from '@/utils/itemType'
import { fmtAuec, ITEM_ACQUIRE_OPTIONS, loadLocationZh } from '@/utils/uexCommodity'
// 玩家頁面：膠囊單選（再點一次取消＝全部）

const COLUMNS = [
  { label: '名稱', cls: 'ps-3', sort: 'name' },
  { label: '類型', sort: 'type' },
  { label: '尺寸', cls: 'text-end', sort: 'size' },
  { label: '等級／類別', cls: 'text-end text-nowrap', sort: 'grade' },
  { label: '製造商' },
  { label: '體積 (SCU)', cls: 'text-end', sort: 'volume_uscu' },
  { label: '最低購買', cls: 'text-end text-nowrap' },
  { label: '最高收購', cls: 'text-end text-nowrap' },
  { label: '玩家頁面', cls: 'pe-3 text-nowrap' },
]

const items = ref([])
const total = ref(0)
const limit = 50
const offset = ref(0)
const loading = ref(false)
const loadFailed = ref(false)
const openId = ref('')

const facets = ref({ types: [], sub_types: [], manufacturers: [], sizes: [], grades: [], item_classes: [] })
const byLabel = (a, b) => a.label.localeCompare(b.label, 'zh-Hant')
const typeOptions = computed(() => facets.value.types.map(itemTypeOption).sort(byLabel))
const subTypeOptions = computed(() => facets.value.sub_types.filter(s => s !== 'UNDEFINED').map(itemSubTypeOption).sort(byLabel))
const sizeOptions = computed(() => facets.value.sizes.map(n => ({ value: String(n), label: `Size ${n}` })))
const classOptions = computed(() => facets.value.item_classes.map(itemClassOption).sort(byLabel))
const gradeOptions = computed(() => facets.value.grades.map(n => ({ value: String(n), label: `等級 ${n}` })))

const nameQuery = ref('')
const selectedTypes = ref([])
const selectedSubTypes = ref([])
const selectedManufacturers = ref([])
const selectedSizes = ref([])
const selectedGrades = ref([])
const selectedAcquire = ref([])
const selectedClasses = ref([])
// 購買地點：選項是買得到物品的星系／行星／地點（GET /item/buy-areas）
const buyAreas = ref([])
const buySystems = ref([])
const buyPlanets = ref([])
const buyPlaces = ref([])
const source = ref('')
const playerVisible = ref('')
// 後端排序：點同一欄升冪↔降冪（不取消），換欄從升冪開始，改了就回第一頁重查
const sort = useTableSort(null, { key: 'name', dir: 'asc', cycle: false, onChange: () => reload(0) })
const sortBy = sort.sortKey
const sortDir = sort.sortDir

// 條件／排序／頁碼記在網址（im_ 前綴，同艦船資料庫的 vm_；見 composables/useAdminUrlState.js）。
// 要在下面名稱的 watch 之前讀，開場才不會多查一次；第一次查詢用 startOffset。
const SORT_FIELDS = COLUMNS.map(c => c.sort).filter(Boolean)
let startOffset = 0
const imUrl = useAdminUrlState('im_', {
  read(q) {
    nameQuery.value = urlStr(q.q)
    if (['personal', 'vehicle'].includes(urlStr(q.src))) source.value = urlStr(q.src)
    selectedTypes.value = urlArr(q.type)
    selectedSubTypes.value = urlArr(q.sub)
    selectedSizes.value = urlArr(q.size)
    selectedGrades.value = urlArr(q.grade)
    selectedClasses.value = urlArr(q.cls)
    selectedManufacturers.value = urlArr(q.mfr)
    selectedAcquire.value = urlArr(q.acq).filter(v => ITEM_ACQUIRE_OPTIONS.some(o => o.value === v))
    buySystems.value = urlArr(q.bs)
    buyPlanets.value = urlArr(q.bp)
    buyPlaces.value = urlArr(q.bl)
    if (['0', '1'].includes(urlStr(q.vis))) playerVisible.value = urlStr(q.vis)
    if (SORT_FIELDS.includes(urlStr(q.s))) {
      sort.sortKey.value = urlStr(q.s)
      sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
    }
    const page = parseInt(urlStr(q.p), 10)
    if (page > 1) startOffset = (page - 1) * limit
  },
  write: () => ({
    q: nameQuery.value.trim(),
    src: source.value,
    type: selectedTypes.value,
    sub: selectedSubTypes.value,
    size: selectedSizes.value,
    grade: selectedGrades.value,
    cls: selectedClasses.value,
    mfr: selectedManufacturers.value,
    acq: selectedAcquire.value,
    bs: buySystems.value,
    bp: buyPlanets.value,
    bl: buyPlaces.value,
    vis: playerVisible.value,
    // 預設排序（名稱升冪）不寫
    s: sortBy.value === 'name' && sortDir.value === 'asc' ? '' : sortBy.value,
    d: sortBy.value === 'name' && sortDir.value === 'asc' ? '' : sortDir.value,
    p: offset.value > 0 ? Math.floor(offset.value / limit) + 1 : '',
  }),
})

const hasActiveFilters = computed(() => !!(nameQuery.value.trim() || selectedTypes.value.length
  || selectedSubTypes.value.length || selectedManufacturers.value.length || selectedSizes.value.length
  || selectedGrades.value.length || selectedAcquire.value.length || selectedClasses.value.length
  || buySystems.value.length || buyPlanets.value.length || buyPlaces.value.length
  || source.value || playerVisible.value))

function fmtNum(v) {
  return Number(v).toLocaleString('en-US', { maximumFractionDigits: 6 })
}

function resetFilters() {
  nameQuery.value = ''
  selectedTypes.value = []
  selectedSubTypes.value = []
  selectedManufacturers.value = []
  selectedSizes.value = []
  selectedGrades.value = []
  selectedAcquire.value = []
  selectedClasses.value = []
  buySystems.value = []
  buyPlanets.value = []
  buyPlaces.value = []
  source.value = ''
  playerVisible.value = ''
  reload(0)
}

let seq = 0
async function reload(newOffset = 0) {
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  const mine = ++seq
  const res = await itemApi.list({
    q: nameQuery.value.trim(),
    type: selectedTypes.value,
    sub_type: selectedSubTypes.value,
    manufacturer_code: selectedManufacturers.value,
    size: selectedSizes.value,
    grade: selectedGrades.value,
    acquire: selectedAcquire.value,
    item_class: selectedClasses.value,
    buy_system: buySystems.value,
    buy_planet: buyPlanets.value,
    buy_place: buyPlaces.value,
    source: source.value,
    player_visible: playerVisible.value,
    sort_by: sortBy.value,
    sort_dir: sortDir.value,
    with_prices: 1,
    limit, offset: newOffset,
  })
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (mine !== seq) return
  loading.value = false
  if (!body?.success) {
    items.value = []
    total.value = 0
    loadFailed.value = true
    return
  }
  items.value = body.data || []
  total.value = body.total || 0
  loadItemTypeZh(items.value.map(r => r.type), items.value.map(r => r.sub_type))
  loadItemClassZh(items.value.map(r => r.item_class))
  openId.value = ''
}

let timer = null
watch(nameQuery, () => {
  clearTimeout(timer)
  timer = setTimeout(() => reload(0), 300)
})
onBeforeUnmount(() => clearTimeout(timer))

async function loadBuyAreas() {
  const res = await itemApi.buyAreas()
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (!body?.success) return
  buyAreas.value = body.data || []
  loadLocationZh([...new Set(buyAreas.value.flatMap(a => [a.system, a.planet, a.place]))])
}

onMounted(async () => {
  reload(startOffset)
  loadBuyAreas()
  const res = await itemApi.facets()
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (body?.success) {
    facets.value = { ...facets.value, ...body.data }
    loadItemTypeZh(facets.value.types, facets.value.sub_types)
    loadItemClassZh(facets.value.item_classes)
  }
})
</script>

<style scoped>
.detail-cell { background: var(--bs-tertiary-bg); }
</style>
