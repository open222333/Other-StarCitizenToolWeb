<!--
  後台「藍圖」頁，兩個分頁：
    - 藍圖資料庫：製造藍圖主檔 blueprint_master（唯讀，見 components/BlueprintMasterBrowser.vue）
    - 玩家擁有藍圖：玩家登記的名冊 blueprints（可編輯／刪除，不在後台新增——
      登記由玩家在玩家頁面做；篩選用共用搜尋卡 AdminSearchCard，排序/分頁見全站搜尋優化計畫第 2 項）
-->
<template>
  <div>
    <h5 class="mb-3 fw-bold"><i class="bi bi-journal-bookmark me-2 text-primary"></i>藍圖 Blueprint</h5>

    <ul class="nav nav-tabs mb-3">
      <li class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === 'master' }" @click="tab = 'master'">
          藍圖資料庫
        </button>
      </li>
      <li class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === 'owned' }" @click="switchToOwned">
          玩家擁有藍圖
        </button>
      </li>
    </ul>

    <BlueprintMasterBrowser v-show="tab === 'master'" admin-url-prefix="bm_" :active="tab === 'master'" />

    <div v-show="tab === 'owned'">
      <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；名稱、地點打字停 300ms 就查 -->
      <AdminSearchCard :active="hasActiveFilters" :copy-link="urlState.flushNow" @clear="resetFilters">
        <AdminSearchField label="Blueprint 名稱" for-id="owned-bp-q" col="col-12 col-md-6 col-xl-3">
          <input id="owned-bp-q" v-model="nameQuery" type="search" class="form-control form-control-sm" placeholder="輸入 Blueprint 名稱">
        </AdminSearchField>
        <AdminSearchField label="取得方式" for-id="owned-bp-method">
          <MultiSelectFilter id="owned-bp-method" :model-value="selectedMethods" label="取得方式" :options="methodOptions" block placeholder="全部"
            @update:model-value="onMethodsChange" />
        </AdminSearchField>
        <AdminSearchField label="取得地點" for-id="owned-bp-location">
          <input id="owned-bp-location" v-model="locationQuery" type="search" class="form-control form-control-sm" placeholder="輸入取得地點">
        </AdminSearchField>
        <AdminSearchField label="取得玩家" for-id="owned-bp-player">
          <MultiSelectFilter id="owned-bp-player" :model-value="selectedPlayers" label="取得玩家" :options="playerOptions" block placeholder="全部"
            @update:model-value="onPlayersChange" />
        </AdminSearchField>
        <AdminSearchField label="狀態" for-id="owned-bp-status">
          <MultiSelectFilter id="owned-bp-status" :model-value="selectedStatuses" label="狀態" :options="statusOptions" block placeholder="全部"
            @update:model-value="onStatusesChange" />
        </AdminSearchField>
      </AdminSearchCard>

      <div class="card shadow-sm border-0">
        <div class="card-body p-0">
          <div style="overflow-x:auto">
            <table class="table table-hover align-middle mb-0">
              <thead class="table-light">
                <tr>
                  <SortTh :sort="sort" field="name" class="ps-3">Blueprint 名稱</SortTh>
                  <SortTh :sort="sort" field="acquisition_method">取得方式</SortTh>
                  <SortTh :sort="sort" field="acquisition_location">取得地點</SortTh>
                  <th>取得玩家</th>
                  <SortTh :sort="sort" field="unlock_status">狀態</SortTh>
                  <th style="width:140px" class="pe-3">操作</th>
                </tr>
              </thead>
              <tbody>
                <SfStateRow :colspan="6" :loading="loading" :error="loadFailed ? '讀取藍圖失敗。' : ''"
                  :empty="!blueprints.length" :empty-text="hasActiveFilters ? '沒有符合篩選條件的藍圖。' : '尚無藍圖資料'" @retry="reload(offset)">
                  <tr v-for="bp in blueprints" :key="bp._id">
                    <td class="ps-3 fw-semibold">
                      {{ bp.name }}<span v-if="bp.name_zh" class="text-muted">（{{ bp.name_zh }}）</span>
                    </td>
                    <td class="small">{{ bp.acquisition_method || '未知' }}</td>
                    <td class="small">{{ bp.acquisition_location || '—' }}</td>
                    <td class="small">{{ playerName(bp.player_id) }}</td>
                    <td><StatusBadge :status="bp.unlock_status" /></td>
                    <td class="pe-3">
                      <button class="btn btn-sm btn-outline-secondary me-1" aria-label="編輯" title="編輯" @click="bpModalRef.open(bp)">
                        <i class="bi bi-pencil"></i>
                      </button>
                      <button class="btn btn-sm btn-outline-danger" aria-label="刪除" title="刪除" @click="handleDelete(bp)">
                        <i class="bi bi-trash"></i>
                      </button>
                    </td>
                  </tr>
                </SfStateRow>
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- ── 分頁 ────────────────────────────────────────────── -->
      <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading" admin @page="reload" />

    </div>

    <BlueprintFormModal ref="bpModalRef" :players="playerStore.players" @saved="reload(offset)" />
    <ConfirmModal       ref="confirmModalRef" />
  </div>
</template>

<script setup>
import { toast } from '@/utils/toast'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePlayerStore } from '@/stores/player'
import { blueprintApi } from '@/api'
import StatusBadge         from '@/components/StatusBadge.vue'
import BlueprintFormModal   from '@/components/BlueprintFormModal.vue'
import ConfirmModal          from '@/components/ConfirmModal.vue'
import MultiSelectFilter     from '@/components/MultiSelectFilter.vue'
import BlueprintMasterBrowser from '@/components/BlueprintMasterBrowser.vue'
import AdminSearchCard       from '@/components/AdminSearchCard.vue'
import SortTh from '@/components/SortTh.vue'
import SfPager from '@/components/SfPager.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import { useTableSort } from '@/composables/useTableSort'
import { escapeHtml } from '@/utils/html'
import AdminSearchField      from '@/components/AdminSearchField.vue'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { urlArr, urlStr } from '@/composables/useUrlSync'

const playerStore = usePlayerStore()

// 目前分頁記在網址的 tab（藍圖資料庫是預設，不寫；同艦船頁）；重新整理或貼連結停在同一個分頁
const TAB_KEYS = ['master', 'owned']
const route = useRoute()
const router = useRouter()
const tab = ref(TAB_KEYS.includes(route.query.tab) ? route.query.tab : 'master')
watch(tab, (t) => {
  router.replace({ query: { ...route.query, tab: t === 'master' ? undefined : t } })
})
// 玩家擁有藍圖第一次切過去才載入（第一次用網址帶來的頁碼 startOffset）
let ownedLoaded = false
let startOffset = 0
async function switchToOwned() {
  tab.value = 'owned'
  if (ownedLoaded) return
  ownedLoaded = true
  await reload(startOffset)
  if (!playerStore.players.length) await playerStore.load()
}

// 跟 BlueprintFormModal.vue 用同一份列舉值 —— 那邊也是照抄規格書第 5.2／5.3
// 節寫死的常數，這裡刻意保持一樣的重複而不是抽共用檔，理由見那個檔案的
// 註解：欄位很少改動，多一個共用模組換來的維護成本不值得。
const METHOD_OPTIONS = ['任務', 'NPC 掉落', '寶箱', '探索', '活動', '商店', '聲望獎勵', '特殊事件', '玩家取得', '未知']
const STATUS_OPTIONS = [
  { value: 'locked',      label: '🔒 未取得' },
  { value: 'obtained',    label: '📘 已取得' },
  { value: 'unlocked',    label: '✅ 已解鎖' },
  { value: 'unconfirmed', label: '❓ 未確認' },
  { value: 'outdated',    label: '⚠️ 已過時' },
]

const blueprints  = ref([])
const total       = ref(0)
const limit       = 50
const offset      = ref(0)
const loading     = ref(false)
const loadFailed  = ref(false)
const bpModalRef       = ref(null)
const confirmModalRef  = ref(null)

const methodOptions = METHOD_OPTIONS
const statusOptions = STATUS_OPTIONS
const playerOptions = computed(() =>
  playerStore.players.map((p) => ({ value: p._id, label: p.player_name })))

const selectedMethods  = ref([])
const selectedStatuses = ref([])
const selectedPlayers  = ref([])
const nameQuery     = ref('')
const locationQuery = ref('')
// 後端排序：點同一欄升冪↔降冪（不取消），換欄從升冪開始，改了就回第一頁重查
const sort = useTableSort(null, { key: 'name', dir: 'asc', cycle: false, onChange: () => reload(0) })
const sortBy = sort.sortKey
const sortDir = sort.sortDir

// 玩家擁有藍圖的條件／排序／頁碼記在網址（bp_ 前綴，見 composables/useAdminUrlState.js）。
// 要在下面名稱／地點的 debounce watch 之前讀，開場才不會多查一次。
const SORT_FIELDS = ['name', 'acquisition_method', 'acquisition_location', 'unlock_status']
const urlState = useAdminUrlState('bp_', {
  active: () => tab.value === 'owned',
  read(q) {
    nameQuery.value = urlStr(q.q)
    locationQuery.value = urlStr(q.loc)
    selectedMethods.value = urlArr(q.method).filter(v => METHOD_OPTIONS.includes(v))
    selectedStatuses.value = urlArr(q.status).filter(v => STATUS_OPTIONS.some(o => o.value === v))
    selectedPlayers.value = urlArr(q.player)
    if (SORT_FIELDS.includes(urlStr(q.s))) {
      sortBy.value = urlStr(q.s)
      sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
    }
    const page = parseInt(urlStr(q.p), 10)
    if (page > 1) startOffset = (page - 1) * limit
  },
  write: () => ({
    q: nameQuery.value.trim(),
    loc: locationQuery.value.trim(),
    method: selectedMethods.value,
    status: selectedStatuses.value,
    player: selectedPlayers.value,
    // 預設排序（名稱升冪）不寫
    s: sortBy.value === 'name' && sortDir.value === 'asc' ? '' : sortBy.value,
    d: sortBy.value === 'name' && sortDir.value === 'asc' ? '' : sortDir.value,
    p: offset.value > 0 ? Math.floor(offset.value / limit) + 1 : '',
  }),
})

const hasActiveFilters = computed(() => !!(
  selectedMethods.value.length || selectedStatuses.value.length ||
  selectedPlayers.value.length || nameQuery.value.trim() || locationQuery.value.trim()))

function playerName(id) {
  return id ? (playerStore.byId(id)?.player_name || '') : '—'
}

function flash(text, type = 'danger') {
  toast(text, type)
}

// 跟 LogsView.vue 同一個理由：明確的 change handler 一次做完
// 「更新選取狀態」跟「重新查詢」，不靠 v-model + watch。
function onMethodsChange(values) {
  selectedMethods.value = values
  reload(0)
}
function onStatusesChange(values) {
  selectedStatuses.value = values
  reload(0)
}
function onPlayersChange(values) {
  selectedPlayers.value = values
  reload(0)
}

function resetFilters() {
  selectedMethods.value = []
  selectedStatuses.value = []
  selectedPlayers.value = []
  nameQuery.value = ''
  locationQuery.value = ''
  reload(0)
  // 文字欄被清空也會觸發下面的 debounce watch；已經直接 reload 了，把那一次取消掉
  nextTick(() => clearTimeout(queryTimer))
}

// 名稱、取得地點打字停 300ms 就查
let queryTimer = null
watch([nameQuery, locationQuery], () => {
  clearTimeout(queryTimer)
  queryTimer = setTimeout(() => reload(0), 300)
})
onBeforeUnmount(() => clearTimeout(queryTimer))

async function reload(newOffset = 0) {
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  const res = await blueprintApi.list({
    acquisition_method:  selectedMethods.value,
    unlock_status:       selectedStatuses.value,
    player_id:           selectedPlayers.value,
    q:                    nameQuery.value,
    acquisition_location: locationQuery.value,
    sort_by:  sortBy.value,
    sort_dir: sortDir.value,
    limit, offset: newOffset,
  })
  if (res && res.ok) {
    const body = await res.json()
    blueprints.value = body.data || []
    total.value = body.total || 0
  } else {
    blueprints.value = []
    loadFailed.value = true
  }
  loading.value = false
}

async function handleDelete(bp) {
  const ok = await confirmModalRef.value.confirm(
    `確定要刪除藍圖 <strong>${escapeHtml(bp.name)}</strong>？`
  )
  if (!ok) return
  const res = await blueprintApi.remove(bp._id)
  if (!res) return
  const data = await res.json()
  if (data.success) reload(offset.value)
  else flash(data.message || '刪除失敗')
}

// 網址帶 tab=owned 進來時直接載入玩家擁有藍圖
if (tab.value === 'owned') switchToOwned()


</script>
