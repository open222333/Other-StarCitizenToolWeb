<!--
  資料庫 › 飛船組件（待辦 P1–P4）：先選組件種類，再列出那個種類的全部組件，每個欄位都能排序。
  資料跟配裝模擬同一份（後端 src/models/loadout.py：/item/loadout/item-types、/item/loadout/items，@public_api，不用登入）。
  篩選：尺寸／等級／分類是直接列出來的選項按鈕（依目前種類實際有的值，可複選），取得是「可購買」「可製作」開關。
  欄位見 utils/componentColumns.js：名稱／尺寸／等級／分類／廠商＋那個種類的全部參數＋電力、冷卻、訊號、耐久、質量、售價；
  整欄都沒有值的不顯示。「取得」欄與篩選：可購買（UEX 買得到）、可製作（有藍圖）；買得到的列有「購買地點」按鈕跳出視窗，
  可製作的列有「藍圖」按鈕（BlueprintDetailModal：配方、品質試算、解鎖任務、登記）。
-->
<template>
  <div class="sf-split">
    <div class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <!-- 種類：手機種類太多排不下，改下拉 -->
        <template v-if="isPhone">
          <label class="form-label small fw-semibold mb-1" for="scd-type">種類</label>
          <select id="scd-type" v-model="type" class="form-select mb-2">
            <optgroup v-for="g in typeGroups" :key="g.label" :label="g.label">
              <option v-for="t in g.types" :key="t.type" :value="t.type">{{ typeName(t.type) }}</option>
            </optgroup>
          </select>
        </template>
        <span v-if="!isPhone" id="scd-type-l" class="form-label small fw-semibold mb-1 d-block text-center">種類</span>
        <!-- 種類：依物品類型分組（管理後台的分組，跟物品／藍圖同一套）分段，每段一排名稱卡片（置中），選中的實心強調色 -->
        <div v-if="!isPhone" class="scd-groups mb-3" role="group" aria-labelledby="scd-type-l">
          <section v-for="g in typeGroups" :key="g.label" class="scd-group" :aria-label="g.label">
            <h3 v-if="g.label" class="scd-group__title">{{ g.label }}</h3>
            <div class="scd-types">
              <button v-for="t in g.types" :key="t.type" type="button" class="scd-type"
                :class="{ active: type === t.type }" :aria-pressed="type === t.type ? 'true' : 'false'" @click="type = t.type">
                <span class="scd-type__name">{{ typeName(t.type) }}</span>
              </button>
            </div>
          </section>
        </div>
        <div class="row g-2 align-items-end">
          <div class="col col-md-4">
            <label class="form-label small fw-semibold mb-1" for="scd-q">名稱</label>
            <input id="scd-q" v-model="query" type="search" class="form-control" placeholder="中英文名稱、廠商…" autocomplete="off">
          </div>
          <SfFilterSheet :count="sheetCount" title="組件篩選" @clear="clearSheet">
            <div class="col-12 col-md-4">
              <label class="form-label small mb-1" for="scd-mfr">廠商</label>
              <MultiSelectFilter id="scd-mfr" v-model="mfrs" :options="mfrOptions" label="廠商" placeholder="全部" block searchable />
            </div>
            <!-- 取得：開關，打開＝只列可購買／可製作的（兩個都開＝兩種都行的） -->
            <div class="col-12 col-md-4">
              <span class="form-label small mb-1 d-block">取得</span>
              <div class="sf-pills sf-pills--field">
                <SfToggle v-model="buyOnly">可購買</SfToggle>
                <SfToggle v-model="craftOnly">可製作</SfToggle>
                <SavedOnlyToggle v-model="wishOnly" :list="wishlist" />
              </div>
            </div>
            <!-- 尺寸／等級／分類：選項直接列出來（依目前種類有的值），可以複選；都沒選＝全部 -->
            <div v-for="g in chipGroups" :key="g.key" class="col-12">
              <span :id="`scd-${g.key}-l`" class="form-label small mb-1 d-block">{{ g.label }}</span>
              <div class="sf-pills" role="group" :aria-labelledby="`scd-${g.key}-l`">
                <button v-for="o in g.options" :key="o.value" type="button" class="sf-pill scd-opt"
                  :class="[`scd-opt--${g.key}`, { active: g.model.value.includes(o.value) }]" :aria-pressed="g.model.value.includes(o.value) ? 'true' : 'false'"
                  @click="toggleOpt(g.model, o.value)">{{ o.label }}</button>
              </div>
            </div>
          </SfFilterSheet>
        </div>
      </div>
    </div>

    <SfState :loading="loading && !items.length" :empty="!shown.length"
      :empty-text="items.length ? '沒有符合條件的組件。' : '這個種類目前沒有資料。'">
      <SortSelect v-if="isPhone" class="mb-2" :sort="sort" :options="sortOptions" />
      <div class="card scifi-card" :class="{ 'sf-list-loading': loading }">
        <div class="card-body p-0">
          <div class="scd-scroll">
            <table class="table table-hover align-middle mb-0 sf-stack scd-table">
              <thead class="table-light">
                <tr>
                  <SortTh v-for="(c, i) in cols" :key="c.key" :sort="sort" :field="c.key"
                    :class="[i === 0 ? 'ps-3' : c.left ? 'text-nowrap' : 'text-end text-nowrap', { 'pe-3': i === cols.length - 1 }]">
                    {{ c.label }}<span v-if="c.unit" class="scd-unit">{{ c.unit }}</span>
                  </SortTh>
                </tr>
              </thead>
              <tbody>
                <tr v-for="it in sort.sorted.value" :key="it.id">
                  <td class="ps-3 sf-stack__title">
                    <span class="fw-semibold">{{ it.name_zh || it.name }}</span>
                    <span v-if="it.name_zh && it.name_zh !== it.name" class="sf-name__en">{{ it.name }}</span>
                  </td>
                  <td v-for="(c, i) in cols.slice(1)" :key="c.key" class="text-nowrap"
                    :class="{ 'text-end': !c.left, 'scd-na': c.get(it) == null, 'scd-wide': c.wide, 'pe-3': i === cols.length - 2 }"
                    :data-label="c.unit ? `${c.label}（${c.unit}）` : c.label">
                    <!-- 取得：買得到的是「購買地點」按鈕（跳出視窗），可製作另外標 -->
                    <template v-if="c.key === 'acquire'">
                      <button v-if="it.buyable" type="button" class="btn btn-sm btn-success text-nowrap scd-buy"
                        :aria-label="`${it.name_zh || it.name} 購買地點`" @click="openBuy(it)">
                        購買地點</button>
                      <!-- 可製作：打開藍圖詳細（配方、品質試算、解鎖任務、登記） -->
                      <button v-if="it.blueprint" type="button" class="btn btn-sm btn-info text-nowrap scd-craft" :class="{ 'ms-1': it.buyable }"
                        :aria-label="`${it.name_zh || it.name} 的藍圖`" @click="openBlueprint(it)">
                        <i class="bi bi-hammer me-1" aria-hidden="true"></i>可製作</button>
                      <template v-if="!it.buyable && !it.blueprint">—</template>
                      <!-- 願望清單（登入才有）：欄位窄，只放圖示 -->
                      <WishlistButton kind="item" :ref-id="it.id" :name="it.name_zh || it.name" icon class="ms-1" />
                    </template>
                    <MfrTag v-else-if="c.key === 'manufacturer' && (it.manufacturer_name || it.manufacturer)" :name="it.manufacturer_name" :code="it.manufacturer" />
                    <template v-else>{{ c.fmt(c.get(it), it) }}</template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </SfState>

    <!-- 藍圖（配方、品質試算、解鎖任務、登記，components/BlueprintDetailModal.vue） -->
    <BlueprintDetailModal ref="bpDetailRef" :fetcher="fetcher" />

    <!-- 購買地點（UEX 玩家回報的價格，components/ItemPriceDetail.vue） -->
    <SfModal id="scd-buy" v-model:open="buyOpen" :title="buyItem ? (buyItem.name_zh || buyItem.name) : '購買地點'"
      icon="bi bi-cart3" width="760px">
      <ItemPriceDetail v-if="buyItem" :key="buyItem.id" :item-uuid="buyItem.id" :fetcher="fetcher" player buy-only :name="zhEnLabel(buyItem)" />
    </SfModal>
  </div>
</template>

<script setup>
import SavedOnlyToggle from '@/components/SavedOnlyToggle.vue'
import { useSavedOnly } from '@/composables/useSavedOnly'
import { wishlist } from '@/utils/myWishlist'
import { zhEnLabel } from '@/utils/navFormat'
import { filterByName } from '@/utils/nameSearch'
import WishlistButton from '@/components/WishlistButton.vue'
import MfrTag from '@/components/MfrTag.vue'
import SfToggle from '@/components/SfToggle.vue'
import { computed, ref, watch } from 'vue'
import ItemPriceDetail from '@/components/ItemPriceDetail.vue'
import BlueprintDetailModal from '@/components/BlueprintDetailModal.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfModal from '@/components/SfModal.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SfState from '@/components/SfState.vue'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { useTableSort } from '@/composables/useTableSort'
import { useColumns } from '@/composables/useColumns'
import { urlArr, urlBool, urlStr, sortFromUrl, sortToUrl, useUrlSync } from '@/composables/useUrlSync'
import { baseColumns, componentColumns, visibleColumns } from '@/utils/componentColumns'
import { getJson } from '@/utils/getJson'
import { itemTypeGroup } from '@/utils/itemType'
import { classLabel, loadLoadoutZh, typeLabel } from '@/utils/loadoutLabels'
import { manufacturerLabel, manufacturerShort } from '@/utils/vehicle'
import { toast } from '@/utils/toast'

const props = defineProps({
  fetcher: { type: Function, required: true },
  /** 目前顯示中（第一次顯示才載資料） */
  active: { type: Boolean, default: false },
  /** 搜尋條件、排序、打開的那一筆記在網址上的前綴（資料庫的分享連結，composables/useUrlSync.js）；空＝不記 */
  urlPrefix: { type: String, default: '' },
})

const { isPhone } = useBreakpoint()
const types = ref([])          // [{ type, count }]
const type = ref('')
const byType = ref({})         // type → 組件清單（查過的留著）
const loading = ref(false)
const query = ref('')
const sizes = ref([])
const grades = ref([])
const classes = ref([])
const mfrs = ref([])
// 取得方式開關：打開的都要符合（兩個都開＝兩種都行的）
const buyOnly = ref(false)
const craftOnly = ref(false)
const { on: wishOnly, active: wishActive, pass: inWish } = useSavedOnly(wishlist)
const buyOpen = ref(false)
const buyItem = ref(null)
function openBuy(it) {
  buyItem.value = it
  buyOpen.value = true
}
const bpDetailRef = ref(null)
function openBlueprint(it) {
  bpDetailRef.value?.open({ uuid: it.blueprint, name: it.name, name_zh: it.name_zh })
}

// 種類按鈕的順序：常查的核心組件在前，其他照數量
const TYPE_ORDER = ['Shield', 'PowerPlant', 'Cooler', 'QuantumDrive', 'WeaponGun', 'Missile', 'Radar',
  'MissileLauncher', 'WeaponDefensive', 'Turret', 'WeaponMining', 'JumpDrive']
const typeName = t => typeLabel([t]) || t
// 種類分段：照物品類型分組的順序，組內維持原本排序；分組還沒載入時整批一段（沒有標題）
const typeGroups = computed(() => {
  const out = []
  for (const t of types.value) {
    const g = itemTypeGroup(t.type)
    let sec = out.find(x => x.label === g.label)
    if (!sec) out.push(sec = { label: g.label, index: g.index, types: [] })
    sec.types.push(t)
  }
  return out.sort((a, b) => a.index - b.index)
})
const items = computed(() => byType.value[type.value] || [])

async function loadTypes() {
  const { ok, data, message } = await getJson(props.fetcher, '/item/loadout/item-types', undefined, '讀取組件種類失敗')
  if (!ok) { toast(message, 'danger'); return }
  const rank = t => { const i = TYPE_ORDER.indexOf(t); return i < 0 ? TYPE_ORDER.length : i }
  types.value = (data || []).slice().sort((a, b) => rank(a.type) - rank(b.type) || b.count - a.count)
  loadLoadoutZh(types.value.map(t => ({ type: t.type })))
  if (!type.value && types.value.length) type.value = types.value[0].type
}

async function loadItems(t) {
  if (!t || byType.value[t]) return
  loading.value = true
  const { ok, data, message } = await getJson(props.fetcher, `/item/loadout/items?types=${encodeURIComponent(t)}`,
    undefined, '讀取組件失敗')
  loading.value = false
  if (!ok) { toast(message, 'danger'); return }
  // 子槽帶出來的預設配件（例如砲塔上的武器）不是這個種類，不列
  const rows = (data || []).filter(it => it.type === t)
  byType.value = { ...byType.value, [t]: rows }
  loadLoadoutZh(rows)
  // 分享連結帶的那一筆：打開「購買地點」
  const want = pendingOpen && rows.find(it => String(it.id) === pendingOpen)
  pendingOpen = ''
  if (want) openBuy(want)
}

let started = false
watch(() => props.active, (on) => {
  if (on && !started) { started = true; loadTypes() }
}, { immediate: true })

// 換種類：條件清掉（尺寸、等級每種不一樣），排序回預設；分享連結帶進來的那一次不清（條件就是給這個種類的）
let keepFiltersOnce = false
watch(type, (t) => {
  if (keepFiltersOnce) {
    keepFiltersOnce = false
    loadItems(t)
    return
  }
  sizes.value = []
  grades.value = []
  classes.value = []
  mfrs.value = []
  buyOnly.value = false
  craftOnly.value = false
  sort.set('')
  loadItems(t)
})

// 選項：目前種類的組件實際有的值，數字照大小、文字照字母排
function option(values, label) {
  const counts = new Map()
  for (const v of values) if (v != null && v !== '') counts.set(v, (counts.get(v) || 0) + 1)
  return [...counts].sort(([a], [b]) => (typeof a === 'number' ? a - b : String(a).localeCompare(String(b))))
    .map(([v, count]) => ({ value: String(v), label: label(v), count }))
}
function toggleOpt(model, value) {
  model.value = model.value.includes(value) ? model.value.filter(v => v !== value) : [...model.value, value]
}
const sizeOptions = computed(() => option(items.value.map(it => it.size), v => `S${v}`))
const gradeOptions = computed(() => option(items.value.map(it => it.grade), v => v))
const classOptions = computed(() => option(items.value.map(it => it.item_class), v => classLabel(v)))
const mfrOptions = computed(() => option(items.value.map(it => it.manufacturer), v => {
  const it = items.value.find(x => x.manufacturer === v)
  return manufacturerLabel(it?.manufacturer_name, v)
}))
// 選項少於 2 個的分組不列（例如全部都是 S1，選了也沒差）
const chipGroups = computed(() => [
  { key: 'size', label: '尺寸', model: sizes, options: sizeOptions.value },
  { key: 'grade', label: '等級', model: grades, options: gradeOptions.value },
  { key: 'class', label: '分類', model: classes, options: classOptions.value },
].filter(g => g.options.length > 1))
const sheetCount = computed(() => sizes.value.length + grades.value.length + classes.value.length + mfrs.value.length
  + (buyOnly.value ? 1 : 0) + (craftOnly.value ? 1 : 0) + (wishActive.value ? 1 : 0))
function clearSheet() {
  sizes.value = []
  grades.value = []
  classes.value = []
  mfrs.value = []
  buyOnly.value = false
  craftOnly.value = false
  wishOnly.value = false
}

// 名稱搜尋跟其他資料庫同一套（utils/nameSearch.js：空白分詞、英文比字首、中文任意位置，找不到才放寬）
const shown = computed(() => {
  const has = (sel, v) => !sel.length || sel.includes(String(v ?? ''))
  const rows = items.value.filter(it => has(sizes.value, it.size) && has(grades.value, it.grade)
    && has(classes.value, it.item_class) && has(mfrs.value, it.manufacturer)
    && (!buyOnly.value || it.buyable) && (!craftOnly.value || it.blueprint) && inWish('item', it.id))
  return filterByName(rows, query.value, it => [it.name, it.name_zh, it.manufacturer, it.manufacturer_name, it.class_name]).rows
})

// 欄位：基本欄＋這個種類有值的參數欄；再扣掉玩家在工具列「欄位」藏起來的（composables/useColumns.js，第一欄名稱固定顯示）
const allCols = computed(() => [
  ...baseColumns(classLabel, manufacturerShort),
  ...visibleColumns(componentColumns(type.value), items.value),
])
const colPrefs = useColumns(props.urlPrefix, computed(() => allCols.value.map((c, i) => ({
  key: c.key, label: c.unit ? `${c.label}（${c.unit}）` : c.label, locked: i === 0 }))))
const cols = computed(() => allCols.value.filter(c => colPrefs.show(c.key)))
const accessors = {}
watch(allCols, (list) => {
  for (const k of Object.keys(accessors)) delete accessors[k]
  for (const c of list) accessors[c.key] = c.get
}, { immediate: true })
const sort = useTableSort(shown, { accessors })
const sortOptions = computed(() => cols.value.map(c => ({ field: c.key, label: c.label })))

// 資料庫的分享連結（composables/useUrlSync.js）：種類、名稱、尺寸／等級／分類／廠商、取得方式、排序、打開購買地點的那一筆
let pendingOpen = ''
useUrlSync(props.urlPrefix, {
  active: () => props.active,
  read(q) {
    if (q.type) { type.value = urlStr(q.type); keepFiltersOnce = true }
    query.value = urlStr(q.q)
    sizes.value = urlArr(q.sz)
    grades.value = urlArr(q.gr)
    classes.value = urlArr(q.cl)
    mfrs.value = urlArr(q.mf)
    buyOnly.value = urlBool(q.buy)
    craftOnly.value = urlBool(q.craft)
    wishOnly.value = urlBool(q.wl)
    sortFromUrl(sort, q)
    pendingOpen = urlStr(q.o)
  },
  write: () => ({
    type: type.value, q: query.value.trim(), sz: sizes.value, gr: grades.value, cl: classes.value, mf: mfrs.value,
    buy: buyOnly.value, craft: craftOnly.value, wl: wishOnly.value, ...sortToUrl(sort), o: buyOpen.value && buyItem.value ? buyItem.value.id : '',
  }),
})
</script>

<style scoped>
/* 種類分段：標題左右拉線置中，段與段之間留空 */
.scd-groups { display: flex; flex-direction: column; gap: 1rem; }
.scd-group__title {
  display: flex; align-items: center; gap: .75rem; margin: 0 0 .6rem;
  color: rgb(var(--sf-accent-rgb)); font-size: var(--sf-fs-base); font-weight: 700; letter-spacing: .08em;
}
.scd-group__title::before, .scd-group__title::after {
  content: ''; flex: 1; height: 1px; background: rgba(var(--sf-accent-rgb), .55);
}
.scd-group__title::before { background: linear-gradient(90deg, transparent, rgba(var(--sf-accent-rgb), .55)); }
.scd-group__title::after { background: linear-gradient(90deg, rgba(var(--sf-accent-rgb), .55), transparent); }
/* 種類卡：寬度照內容、整排置中，只有名稱；hover 微亮、選中實心強調色加光暈 */
.scd-types { display: flex; flex-wrap: wrap; justify-content: center; gap: .4rem; }
.scd-type {
  display: inline-flex; align-items: center; justify-content: center; padding: .4rem .9rem;
  border: 1px solid rgba(var(--sf-accent-rgb), .35); border-radius: .55rem;
  background: linear-gradient(135deg, rgba(var(--sf-accent-rgb), .1), rgba(var(--sf-accent-rgb), .02));
  color: var(--sf-text-strong); font-weight: 600; font-size: var(--sf-fs-base);
  transition: border-color .15s, background .15s, box-shadow .15s, transform .15s;
}
.scd-type:hover:not(.active) {
  border-color: rgb(var(--sf-accent-rgb)); background: rgba(var(--sf-accent-rgb), .18); transform: translateY(-1px);
}
.scd-type.active {
  border-color: rgb(var(--sf-accent-rgb));
  background: linear-gradient(135deg, rgba(var(--sf-accent-rgb), .55), rgba(var(--sf-accent-rgb), .3));
  box-shadow: 0 0 0 1px rgb(var(--sf-accent-rgb)), 0 .25rem .9rem rgba(var(--sf-accent-rgb), .4);
}
.scd-type.active .scd-type__name { white-space: nowrap; }
/* 平板觸控：小卡至少 44px 高 */
@media (pointer: coarse) { .scd-type { min-height: 44px; } }
@media (prefers-reduced-motion: reduce) { .scd-type { transition: none; } .scd-type:hover:not(.active) { transform: none; } }
/* 尺寸／等級／分類的選項：全站膠囊樣式（scifi-theme.css 的 .sf-pill），每組換一個顏色（尺寸＝主強調色、等級＝黃、分類＝綠） */
.scd-opt--grade { --sf-accent-rgb: var(--bs-warning-rgb); }
.scd-opt--class { --sf-accent-rgb: var(--bs-success-rgb); }

/* 購買地點：比一般按鈕更醒目的綠色（實心底、粗體） */
.scifi-page .btn.scd-buy {
  font-weight: 700; color: var(--sf-text-strong);
  background: rgba(var(--bs-success-rgb), .4); border-color: rgb(var(--bs-success-rgb));
}
.scifi-page .btn.scd-buy:hover { background: rgba(var(--bs-success-rgb), .6); }
.scd-buy .bi { color: rgb(var(--bs-success-rgb)); }
/* 可製作（按鈕，打開藍圖）：跟配裝模擬的「可製作」同一個顏色（次要強調色），粗體，跟綠色的購買地點按鈕一眼分得出來 */
.scifi-page .btn.scd-craft:hover { background: rgba(var(--sf-accent-2-rgb), .55); }
.scifi-page .btn.scd-craft {
  white-space: nowrap; font-weight: 700; color: var(--sf-text-strong);
  background: rgba(var(--sf-accent-2-rgb), .35); border-color: rgb(var(--sf-accent-2-rgb));
}
.scd-craft .bi { color: rgb(var(--sf-accent-2-rgb)); }
.scd-unit { display: block; font-size: var(--sf-fs-xs); font-weight: 400; color: var(--sf-text-muted); }
.scd-scroll { overflow-x: auto; }
.scd-table th, .scd-table td { white-space: nowrap; }
.scd-table td.scd-na { color: var(--sf-text-muted); }
/* 手機卡片：這一筆沒有值的參數整格不顯示，免得滿滿的「—」 */
@media (max-width: 767.98px) {
  .scifi-page table.sf-stack.scd-table td.scd-na[data-label] { display: none !important; }
  .scd-table th, .scd-table td { white-space: normal; }
  /* 長的文字（電源分段、傷害類型）佔整列 */
  .scifi-page table.sf-stack.scd-table tr:not(.sf-stack__detail) > td.scd-wide { flex-basis: 100%; }
}
</style>
