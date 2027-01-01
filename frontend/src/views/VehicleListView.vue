<!--
  後台「艦船」頁，兩個分頁：艦船資料庫（下面這些）、玩家擁有艦船
  （components/FleetOwnersBrowser.vue，玩家登記的船，唯讀）。

  艦船基本資料（管理後台）。

  資料來源是 vehicle_master（由 tasks/scdata_sync.py 從 Star Citizen Wiki
  API 同步而來，跟 item_master／blueprint_master 是同一套同步機制），遊戲
  資料本身只能透過同步整批更新，不在這裡改。

  後台可以改的只有兩個（都存在主檔的另外欄位，重新同步不會蓋掉）：
    - 玩家頁面顯示（PlayerVisibleToggle，見 src/models/visibility.py）
    - （自動，不能改）系統說明 system_note：同名變體多出來的 class_name 部分（例如
      ANVL_Lightning_F8C_Plat →「Plat」），同步後由 VehicleMaster.apply_system_notes() 算
    - 統一名稱 display_name（PUT /item/vehicles/<id>/display-name，格式「船廠 船名 其他」，
      最多 60 字）：全站艦船中文名稱優先用它（src/sc_zh.py vehicle_name_zh），空白＝用自動產生的
      「廠商短稱 船名」（name_zh_auto，見 src/sc_zh.py _auto_names）
    - 手寫說明 note（PUT /item/vehicles/<id>/note，最多 1000 字；玩家頁的艦隊、
      持有船艦、批量登記會顯示，換行照原樣）

  篩選/排序/分頁比照全站搜尋優化計畫（藍圖登記管理那批）的既有做法：
  篩選放在共用搜尋卡（components/AdminSearchCard.vue，條件名稱跟列表欄位一致），
  多選篩選用 MultiSelectFilter，排序欄位在後端 VehicleMaster.SORTABLE_FIELDS
  有白名單擋著，分頁走 limit/offset。

  中文名稱 name_zh 是讀取時補的：手填統一名稱 → 自動產生的（name_zh_auto）→ 翻譯包（name_zh_pack）。

  ⚠️ 「建議售價」是 msrp 欄位，數值是遊戲官網的美金標價（真實貨幣，不是
  遊戲內 UEC），例如新手船 100i 是 50（代表 $50 USD）、Idris-P 巡防艦是
  1900（$1,900 USD）——不要跟遊戲內經濟的 UEC 價格搞混。

  遊戲內價格（aUEC）另外來自 UEX（src/models/uex_vehicle_price.py，「UEX 價格」同步項目，需 token）：
  列表的「遊戲內購買」「租船」是最低價與地點數（/item/vehicles?with_prices=1），點價格展開地點清單
  （components/VehiclePriceDetail.vue）。「購買價格」「租船價格」分頁直接列 UEX 價格表的原始內容
  （components/UexVehiclePriceTable.vue），用來檢查哪些 UEX 載具對不到主檔。
-->
<template>
  <div>
    <h5 class="mb-3 fw-bold"><i class="bi bi-rocket-takeoff me-2 text-primary"></i>艦船 Vehicle</h5>

    <ul class="nav nav-tabs mb-3">
      <li class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === 'master' }" @click="tab = 'master'">
          艦船資料庫
        </button>
      </li>
      <li class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === 'owned' }" @click="tab = 'owned'">
          玩家擁有艦船
        </button>
      </li>
      <li class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === 'purchase' }" @click="tab = 'purchase'">
          購買價格
        </button>
      </li>
      <li class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === 'rental' }" @click="tab = 'rental'">
          租船價格
        </button>
      </li>
    </ul>

    <div v-show="tab === 'master'">

    <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；名稱打字停 300ms 就查 -->
    <AdminSearchCard :active="!!hasActiveFilters" :copy-link="vmUrl.flushNow" @clear="resetFilters">
      <AdminSearchField label="名稱（英文／中文）" for-id="vehicle-q" col="col-12 col-md-6 col-xl-3">
        <input id="vehicle-q" v-model="nameQuery" type="search" class="form-control form-control-sm" placeholder="輸入艦船名稱">
      </AdminSearchField>
      <AdminSearchField label="製造商" for-id="vehicle-manufacturer">
        <MultiSelectFilter id="vehicle-manufacturer" :model-value="selectedManufacturers" label="製造商" :options="manufacturerOptions"
          block placeholder="全部" @update:model-value="onManufacturersChange" />
      </AdminSearchField>
      <AdminSearchField label="Career" for-id="vehicle-career">
        <MultiSelectFilter id="vehicle-career" :model-value="selectedCareers" label="Career" :options="careerOptions"
          block placeholder="全部" @update:model-value="onCareersChange" />
      </AdminSearchField>
      <AdminSearchField label="Role" for-id="vehicle-role">
        <MultiSelectFilter id="vehicle-role" :model-value="selectedRoles" label="Role" :options="roleOptions"
          block placeholder="全部" @update:model-value="onRolesChange" />
      </AdminSearchField>
      <AdminSearchField label="尺寸" for-id="vehicle-size" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="vehicle-size" :model-value="selectedSizeClasses" label="尺寸" :options="sizeClassOptions"
          block placeholder="全部" @update:model-value="onSizeClassesChange" />
      </AdminSearchField>
      <AdminSearchField label="遊戲內購買／租船" for-id="vehicle-acquire" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="vehicle-acquire" :model-value="selectedAcquire" label="取得方式" :options="VEHICLE_ACQUIRE_OPTIONS"
          block placeholder="全部" @update:model-value="onAcquireChange" />
      </AdminSearchField>
      <BuyAreaFilter :model-value="buyArea" :areas="buyAreas" col-class="admin-search__area"
        @update:model-value="v => { buyArea = v; reload(0) }" />
      <!-- 價格、貨艙：跟玩家頁「資料庫 › 艦船」同一套（選貨幣出現那種的範圍；拉條＋輸入框＋級距，SfRangeFilter） -->
      <AdminSearchField label="價格" for-id="vehicle-price" wide>
        <div class="vl-ranges">
          <MultiSelectFilter id="vehicle-price" v-model="range.priceOn" :options="PRICE_CURRENCY_OPTIONS" label="價格貨幣" block />
          <div v-for="c in PRICE_CURRENCIES.filter(x => range.priceOn.includes(x.key))" :key="c.key" class="vl-range">
            <span class="vl-range__label">{{ c.label }}</span>
            <SfRangeFilter v-model="range.price[c.key]" :max="c.max" :presets="c.presets" :unit="c.unit" :label="`${c.label}價格`" />
          </div>
        </div>
      </AdminSearchField>
      <AdminSearchField label="貨艙（SCU）" for-id="vehicle-scu" wide>
        <div>
          <SfRangeFilter id="vehicle-scu" v-model="range.scu" :max="SCU_RANGE.max" :presets="SCU_RANGE.presets" unit="SCU" label="貨艙" />
        </div>
      </AdminSearchField>
      <AdminSearchField label="玩家頁面" for-id="vehicle-visible" col="col-6 col-md-3 col-xl">
        <SfChoice id="vehicle-visible" :model-value="playerVisible" :options="VISIBLE_CHOICES" label="玩家頁面"
          @update:model-value="v => { playerVisible = v; reload(0) }" />
      </AdminSearchField>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="sort" field="name" class="ps-3">名稱</SortTh>
                <th>製造商</th>
                <th>Career</th>
                <th>Role</th>
                <SortTh :sort="sort" field="size_class" class="text-end">尺寸</SortTh>
                <SortTh :sort="sort" field="crew_max" class="text-end">載員</SortTh>
                <SortTh :sort="sort" field="cargo_capacity_scu" class="text-end">貨艙 (SCU)</SortTh>
                <SortTh :sort="sort" field="mass_hull" class="text-end">質量 (kg)</SortTh>
                <SortTh :sort="sort" field="msrp" class="text-end">建議售價 (USD)</SortTh>
                <th class="text-end text-nowrap">遊戲內購買</th>
                <th class="text-end text-nowrap">租船</th>
                <th class="text-nowrap">玩家頁面</th>
                <th class="pe-3">說明</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="13" :loading="loading" :error="loadFailed ? '讀取艦船資料失敗。' : ''"
                :empty="!vehicles.length" :empty-text="hasActiveFilters ? '沒有符合篩選條件的艦船。' : '尚無艦船資料'"
                @retry="reload(offset)">
                <template v-for="v in vehicles" :key="v._id">
                <tr>
                  <td class="ps-3">
                    <span class="fw-semibold">{{ v.name }}</span>
                    <span v-if="v.name_zh" class="ms-1">（{{ v.name_zh }}）</span>
                    <span v-if="v.display_name" class="badge bg-secondary ms-1" :title="`自動：${v.name_zh_auto || '—'}／翻譯包：${v.name_zh_pack || '—'}`">手填名稱</span>
                    <span v-if="v?.system_note" class="badge bg-info text-dark ms-1" title="系統說明：同名變體的區別">{{ v.system_note }}</span>
                    <span v-if="v.class_name" class="small text-muted ms-1">{{ v.class_name }}</span>
                  </td>
                  <td class="small">{{ manufacturerLabel(v.manufacturer_name, v.manufacturer_code) }}</td>
                  <td class="small">{{ v.career || '—' }}</td>
                  <td class="small">{{ v.role_zh ? `${v.role_zh}（${v.role}）` : (v.role || '—') }}</td>
                  <td class="text-end small">{{ v.size_class ?? '—' }}</td>
                  <td class="text-end small">{{ crewLabel(v) }}</td>
                  <td class="text-end small">{{ fmtNum(v.cargo_capacity_scu) }}</td>
                  <td class="text-end small">{{ fmtNum(v.mass_hull) }}</td>
                  <td class="text-end small">{{ v.msrp ? '$' + fmtNum(v.msrp) : '—' }}</td>
                  <td v-for="k in PRICE_KINDS" :key="k.key" class="text-end small text-nowrap">
                    <button v-if="v.uex_price?.[k.min]" type="button" class="btn btn-link btn-sm p-0"
                      :aria-expanded="priceOpenId === v._id ? 'true' : 'false'"
                      :title="`${v.uex_price[k.count]} 個地點，點開看清單`" @click="togglePrices(v._id)">
                      {{ fmtAuec(v.uex_price[k.min]) }}
                    </button>
                    <span v-else class="text-muted">—</span>
                    <BuyPlace :at="k.key === 'buy' ? v.uex_price?.buy_at : null" :cheaper="k.key === 'buy' ? v.uex_price?.cheaper : null" />
                  </td>
                  <td><PlayerVisibleToggle dataset="vehicles" :doc-id="v._id" :row="v" /></td>
                  <td class="pe-3 small note-cell">
                    <span v-if="v.note" class="note-text" :title="v.note">{{ v.note }}</span>
                    <span v-if="!v.note && !canWrite" class="text-muted">—</span>
                    <button v-if="canWrite && editingId !== v._id" type="button" class="btn btn-link btn-sm p-0 ms-1"
                      :aria-label="`編輯 ${v.name} 的統一名稱與說明`" @click="startEdit(v)">
                      <i class="bi bi-pencil"></i>
                    </button>
                  </td>
                </tr>
                <tr v-if="priceOpenId === v._id">
                  <td colspan="13" class="ps-3 pe-3 py-2 edit-cell">
                    <VehiclePriceDetail :vehicle-uuid="v._id" />
                  </td>
                </tr>
                <tr v-if="editingId === v._id">
                  <td colspan="13" class="ps-3 pe-3 py-2 edit-cell">
                    <label class="form-label small fw-semibold mb-1" :for="`dn-${v._id}`">統一名稱（船廠 船名 其他）</label>
                    <input :id="`dn-${v._id}`" v-model="nameDraft" type="text" class="form-control form-control-sm mb-2"
                      :maxlength="DISPLAY_NAME_MAX" :placeholder="v.name_zh_auto || v.name_zh_pack || v.name">
                    <label class="form-label small fw-semibold mb-1" :for="`note-${v._id}`">說明</label>
                    <textarea :id="`note-${v._id}`" v-model="noteDraft" class="form-control form-control-sm" rows="3"
                      :maxlength="NOTE_MAX"></textarea>
                    <div class="small text-muted text-end">{{ noteDraft.length }} / {{ NOTE_MAX }}</div>
                    <div class="d-flex align-items-center gap-2 mt-2">
                      <button type="button" class="btn btn-primary btn-sm" :disabled="savingNote"
                        @click="saveNote(v)">儲存</button>
                      <button type="button" class="btn btn-outline-secondary btn-sm" :disabled="savingNote"
                        @click="editingId = ''">取消</button>
                      <span v-if="noteError" class="small text-danger">{{ noteError }}</span>
                    </div>
                  </td>
                </tr>
                </template>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- ── 分頁 ────────────────────────────────────────────── -->
    <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading" admin
      :count="vehicles.length" :has-more="vehicles.length >= limit" @page="reload">
      <template v-if="total === null" #info>
        搜尋模式下不顯示總筆數{{ vehicles.length >= limit ? '，可能還有下一頁' : '' }}
      </template>
    </SfPager>
    </div>

    <FleetOwnersBrowser v-show="tab === 'owned'" :active="tab === 'owned'" />
    <UexVehiclePriceTable v-if="tab === 'purchase' || tab === 'rental'" :kind="tab" />
  </div>
</template>

<script setup>
import BuyPlace from '@/components/BuyPlace.vue'
import { VISIBLE_CHOICES } from '@/utils/adminChoices'
import { manufacturerLabel } from '@/utils/vehicle'
import SfChoice from '@/components/SfChoice.vue'
import { groupRoleOptions } from '@/utils/vehicleRole'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { vehicleApi } from '@/api'
import { buyAreaCount, buyAreaFromUrl, buyAreaParams, buyAreaToUrl, emptyBuyArea } from '@/utils/buyArea'
import BuyAreaFilter from '@/components/BuyAreaFilter.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import SortTh from '@/components/SortTh.vue'
import { useTableSort } from '@/composables/useTableSort'
import AdminSearchField from '@/components/AdminSearchField.vue'
import PlayerVisibleToggle from '@/components/PlayerVisibleToggle.vue'
import FleetOwnersBrowser from '@/components/FleetOwnersBrowser.vue'
import UexVehiclePriceTable from '@/components/UexVehiclePriceTable.vue'
import VehiclePriceDetail from '@/components/VehiclePriceDetail.vue'
import { emptyVehicleRange, fmtAuec, PRICE_CURRENCIES, SCU_RANGE, vehicleRangeCount, vehicleRangeParams, VEHICLE_ACQUIRE_OPTIONS } from '@/utils/uexCommodity'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import SfPager from '@/components/SfPager.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import { useAuthStore } from '@/stores/auth'
import { useRoute, useRouter } from 'vue-router'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { rangeIn, rangeOut, urlArr, urlStr } from '@/composables/useUrlSync'
// 玩家頁面：膠囊單選（再點一次取消＝全部）

const vehicles   = ref([])
const total      = ref(0)
const limit      = 50
const offset     = ref(0)
const loading    = ref(false)
const loadFailed = ref(false)

const careerOptions       = ref([])
const roleOptions         = ref([])
const rawManufacturers = ref([])
// 顯示「中文（英文全名）」；翻譯載入後自動更新
const manufacturerOptions = computed(() =>
  rawManufacturers.value.map(m => ({ value: m.value, label: manufacturerLabel(m.label, m.value) })))
const sizeClassOptions    = ref([])

const selectedCareers       = ref([])
const selectedRoles         = ref([])
const selectedManufacturers = ref([])
const selectedSizeClasses   = ref([])
// 取得方式：只看可用遊戲幣購買／可租船（UEX 價格，多選取聯集）
const selectedAcquire       = ref([])
// 購買地點：選項是遊戲幣買得到艦船的星系／行星／地點（facets 的 buy_areas）
const buyAreas = ref([])
const buyArea = ref(emptyBuyArea())
const nameQuery = ref('')
// 後端排序：點同一欄升冪↔降冪（不取消），換欄從升冪開始，改了就回第一頁重查
const sort = useTableSort(null, { key: 'name', dir: 'asc', cycle: false, onChange: () => reload(0) })
const sortBy = sort.sortKey
const sortDir = sort.sortDir
const playerVisible = ref('')
// 價格（勾了哪幾種貨幣、每種一條範圍）、貨艙範圍；改了停 300ms 再查
const PRICE_CURRENCY_OPTIONS = PRICE_CURRENCIES.map(c => ({ value: c.key, label: c.label }))
const range = reactive(emptyVehicleRange())
// 分頁：艦船資料庫／玩家擁有艦船（components/FleetOwnersBrowser.vue）／購買價格／租船價格
// 目前分頁記在網址的 tab（艦船資料庫是預設，不寫）；重新整理或貼連結停在同一個分頁
const TAB_KEYS = ['master', 'owned', 'purchase', 'rental']
const route = useRoute()
const router = useRouter()
const tab = ref(TAB_KEYS.includes(route.query.tab) ? route.query.tab : 'master')

// 艦船資料庫的條件／排序／頁碼記在網址（vm_ 前綴，避開 tab 與玩家擁有艦船的 fo_）。
// 要在下面會觸發查詢的 watch 之前讀，開場才不會多查一次；第一次查詢用 startOffset。
const SORT_FIELDS = ['name', 'size_class', 'crew_max', 'cargo_capacity_scu', 'mass_hull', 'msrp']
let startOffset = 0
const vmUrl = useAdminUrlState('vm_', {
  active: () => tab.value === 'master',
  read(q) {
    nameQuery.value = urlStr(q.q)
    selectedManufacturers.value = urlArr(q.mfr)
    selectedCareers.value = urlArr(q.career)
    selectedRoles.value = urlArr(q.role)
    selectedSizeClasses.value = urlArr(q.size)
    selectedAcquire.value = urlArr(q.acq).filter(v => VEHICLE_ACQUIRE_OPTIONS.some(o => o.value === v))
    buyArea.value = buyAreaFromUrl(q, urlArr)
    if (['0', '1'].includes(urlStr(q.vis))) playerVisible.value = urlStr(q.vis)
    range.priceOn = urlArr(q.cur).filter(k => PRICE_CURRENCIES.some(c => c.key === k))
    for (const k of range.priceOn) if (q[`p_${k}`]) range.price[k] = rangeIn(q[`p_${k}`])
    if (q.scu) range.scu = rangeIn(q.scu)
    if (SORT_FIELDS.includes(urlStr(q.s))) {
      sort.sortKey.value = urlStr(q.s)
      sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
    }
    const page = parseInt(urlStr(q.p), 10)
    if (page > 1) startOffset = (page - 1) * limit
  },
  write: () => ({
    q: nameQuery.value.trim(),
    mfr: selectedManufacturers.value,
    career: selectedCareers.value,
    role: selectedRoles.value,
    size: selectedSizeClasses.value,
    acq: selectedAcquire.value,
    ...buyAreaToUrl(buyArea.value),
    vis: playerVisible.value,
    cur: range.priceOn,
    ...Object.fromEntries(PRICE_CURRENCIES.map(c => [`p_${c.key}`, range.priceOn.includes(c.key) ? rangeOut(range.price[c.key]) : ''])),
    scu: rangeOut(range.scu),
    // 預設排序（名稱升冪）不寫
    s: sortBy.value === 'name' && sortDir.value === 'asc' ? '' : sortBy.value,
    d: sortBy.value === 'name' && sortDir.value === 'asc' ? '' : sortDir.value,
    p: offset.value > 0 ? Math.floor(offset.value / limit) + 1 : '',
  }),
})

let rangeTimer = null
watch(range, () => { clearTimeout(rangeTimer); rangeTimer = setTimeout(() => reload(0), 300) }, { deep: true })
watch(tab, (t) => {
  router.replace({ query: { ...route.query, tab: t === 'master' ? undefined : t } })
})

// 遊戲內價格（UEX）：列表顯示最低價，點了展開地點清單
const PRICE_KINDS = [
  { key: 'buy', min: 'buy_min', count: 'buy_count' },
  { key: 'rent', min: 'rent_min', count: 'rent_count' },
]
const priceOpenId = ref('')
function togglePrices(id) {
  priceOpenId.value = priceOpenId.value === id ? '' : id
}

// ── 手寫說明（玩家頁的艦隊、持有船艦、船艦資料會顯示）──
const NOTE_MAX = 1000
const DISPLAY_NAME_MAX = 60
const auth = useAuthStore()
const canWrite = computed(() => auth.role === 'admin' || auth.role === 'operator')
const editingId = ref('')
const noteDraft = ref('')
const nameDraft = ref('')
const savingNote = ref(false)
const noteError = ref('')

function startEdit(v) {
  editingId.value = v._id
  noteDraft.value = v.note || ''
  nameDraft.value = v.display_name || ''
  noteError.value = ''
}


async function saveNote(v) {
  savingNote.value = true
  noteError.value = ''
  if (nameDraft.value.trim() !== (v.display_name || '')) {
    const res = await vehicleApi.setDisplayName(v._id, nameDraft.value)
    const body = res ? await res.json().catch(() => null) : null
    if (!(res?.ok && body?.success)) {
      noteError.value = body?.message || '統一名稱儲存失敗'
      savingNote.value = false
      return
    }
    v.display_name = body.data.display_name
    v.name_zh = body.data.name_zh
    v.name_zh_pack = body.data.name_zh_pack
  }
  if (noteDraft.value !== (v.note || '')) {
    const res = await vehicleApi.setNote(v._id, noteDraft.value)
    const body = res ? await res.json().catch(() => null) : null
    if (!(res?.ok && body?.success)) {
      noteError.value = body?.message || '說明儲存失敗'
      savingNote.value = false
      return
    }
    v.note = body.data.note
  }
  editingId.value = ''
  savingNote.value = false
}

const hasActiveFilters = computed(() =>
  selectedCareers.value.length || selectedRoles.value.length ||
  selectedManufacturers.value.length || selectedSizeClasses.value.length || nameQuery.value
  || selectedAcquire.value.length || buyAreaCount(buyArea.value) || vehicleRangeCount(range)
  || playerVisible.value)

function crewLabel(v) {
  if (!v.crew_max) return '—'
  if (v.crew_min && v.crew_min !== v.crew_max) return `${v.crew_min}–${v.crew_max}`
  return String(v.crew_max)
}

function fmtNum(v) {
  if (v === null || v === undefined) return '—'
  return Math.round(v).toLocaleString('en-US')
}

// 跟 BlueprintListView.vue 同一個理由：明確的 change handler 一次做完
// 「更新選取狀態」跟「重新查詢」，不靠 v-model + watch。
function onCareersChange(values) { selectedCareers.value = values; reload(0) }
function onRolesChange(values) { selectedRoles.value = values; reload(0) }
function onManufacturersChange(values) { selectedManufacturers.value = values; reload(0) }
function onSizeClassesChange(values) { selectedSizeClasses.value = values; reload(0) }
function onAcquireChange(values) { selectedAcquire.value = values; reload(0) }

function resetFilters() {
  selectedAcquire.value = []
  buyArea.value = emptyBuyArea()
  selectedCareers.value = []
  selectedRoles.value = []
  selectedManufacturers.value = []
  selectedSizeClasses.value = []
  nameQuery.value = ''
  playerVisible.value = ''
  Object.assign(range, emptyVehicleRange())
  reload(0)
}

async function reload(newOffset = 0) {
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  loadedQuery = nameQuery.value.trim()
  const res = await vehicleApi.list({
    career: selectedCareers.value,
    role: selectedRoles.value,
    manufacturer_code: selectedManufacturers.value,
    size_class: selectedSizeClasses.value,
    acquire: selectedAcquire.value,
    ...buyAreaParams(buyArea.value),
    q: loadedQuery,
    sort_by: sortBy.value,
    sort_dir: sortDir.value,
    player_visible: playerVisible.value,
    with_prices: 1,
    ...vehicleRangeParams(range),
    limit, offset: newOffset,
  })
  if (res && res.ok) {
    const body = await res.json()
    vehicles.value = body.data || []
    total.value = body.total ?? null   // q 帶關鍵字且無其他篩選時後端回 null（見 app/item/view.py）
  } else {
    vehicles.value = []
    loadFailed.value = true
  }
  loading.value = false
}

// 名稱打字停 300ms 就查；跟上次查的一樣（例如按了清除篩選已經查過）就不重查
let loadedQuery = ''
let queryTimer = null
watch(nameQuery, () => {
  clearTimeout(queryTimer)
  queryTimer = setTimeout(() => { if (nameQuery.value.trim() !== loadedQuery) reload(0) }, 300)
})
onBeforeUnmount(() => clearTimeout(rangeTimer))
onBeforeUnmount(() => clearTimeout(queryTimer))

onMounted(async () => {
  await reload(startOffset)
  const [careersRes, rolesRes, manufacturersRes, sizeClassesRes] = await Promise.all([
    vehicleApi.careers(), vehicleApi.facets(), vehicleApi.manufacturers(), vehicleApi.sizeClasses(),
  ])
  if (careersRes?.ok) careerOptions.value = (await careersRes.json()).data || []
  // 角色選項用 facets 的 [{value, label}]，label 含中文（見 VehicleMaster.role_options）
  if (rolesRes?.ok) {
    const facets = (await rolesRes.json()).data || {}
    roleOptions.value = groupRoleOptions(facets.roles || [])
    buyAreas.value = facets.buy_areas || []
  }
  if (manufacturersRes?.ok) {
    rawManufacturers.value = (await manufacturersRes.json()).data || []
  }
  if (sizeClassesRes?.ok) {
    const sizes = (await sizeClassesRes.json()).data || []
    sizeClassOptions.value = sizes.map(n => ({ value: String(n), label: `Size ${n}` }))
  }
})
</script>

<style scoped>
.note-cell { max-width: 16rem; }
.note-text { display: inline-block; max-width: 14rem; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; vertical-align: bottom; }
.edit-cell { background: var(--bs-tertiary-bg); }
.vl-ranges { display: flex; flex-direction: column; gap: .5rem; }
.vl-range { display: flex; gap: .6rem; align-items: flex-start; }
.vl-range__label { flex: 0 0 3rem; padding-top: .1rem; font-size: .875rem; font-weight: 600; }
.vl-range > .srf { flex: 1 1 auto; min-width: 0; }
</style>
