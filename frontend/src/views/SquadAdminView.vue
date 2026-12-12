<!--
  戰術小隊分配表（後台）。表是玩家在「工具箱 › 戰術小隊」建立的（components/SquadBoards.vue），
  後台只看、刪除、關閉分享連結（例如建立者已經離開公會、表裡有不該公開的名單）。
  API：app/player/squad_view.py 的 /player/squads/admin…；內容用玩家頁同一個唯讀版面（components/SquadBoardView.vue）。
-->
<template>
  <div>
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h5 class="mb-0 fw-bold"><i class="bi bi-diagram-3 me-2 text-primary"></i>戰術小隊</h5>
      <button class="btn btn-outline-secondary btn-sm" :disabled="loading" @click="load">
        <span v-if="loading" class="spinner-border spinner-border-sm me-1"></span>
        <i v-else class="bi bi-arrow-clockwise me-1"></i>重新整理
      </button>
    </div>

    <AdminSearchCard :active="hasActiveFilters" @clear="resetFilters">
      <AdminSearchField label="名稱／建立者" for-id="sqa-q" wide>
        <input id="sqa-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="輸入關鍵字">
      </AdminSearchField>
      <AdminSearchField label="分享" for-id="sqa-shared">
        <SfChoice id="sqa-shared" v-model="sharedFilter" :options="sharedOptions" />
      </AdminSearchField>
      <template #summary>{{ filtered.length }} / {{ boards.length }}</template>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="sort" field="title" class="ps-3">名稱</SortTh>
                <SortTh :sort="sort" field="event_at">行動時間</SortTh>
                <SortTh :sort="sort" field="owner_name">建立者</SortTh>
                <SortTh :sort="sort" field="squad_count" class="text-end">小隊</SortTh>
                <SortTh :sort="sort" field="ship_count" class="text-end">艦船</SortTh>
                <SortTh :sort="sort" field="people_count" class="text-end">人數</SortTh>
                <SortTh :sort="sort" field="shared">分享</SortTh>
                <SortTh :sort="sort" field="updated_at">更新時間</SortTh>
                <th class="pe-3 text-end">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="loading && !boards.length">
                <td colspan="9" class="text-center py-4 text-muted"><span class="spinner-border spinner-border-sm me-2"></span>載入中…</td>
              </tr>
              <tr v-else-if="error">
                <td colspan="9" class="text-center py-4 text-danger">{{ error }}</td>
              </tr>
              <tr v-else-if="!filtered.length">
                <td colspan="9" class="text-center py-4 text-muted">{{ boards.length ? '查無結果' : '尚無分配表' }}</td>
              </tr>
              <template v-for="b in sort.sorted.value" :key="b.id">
                <tr :class="{ 'table-active': openId === b.id }">
                  <td class="ps-3 fw-semibold">{{ b.title || '（未命名）' }}</td>
                  <td class="text-nowrap">{{ fmtEventAt(b.event_at) }}</td>
                  <td>{{ b.owner_name || b.owner_scid }}<div v-if="b.owner_name" class="small text-muted">{{ b.owner_scid }}</div></td>
                  <td class="text-end">{{ b.squad_count }}</td>
                  <td class="text-end">{{ b.ship_count }}</td>
                  <td class="text-end">{{ b.people_count }}</td>
                  <td>
                    <span v-if="b.shared" class="badge text-bg-warning"><i class="bi bi-link-45deg me-1"></i>開啟</span>
                    <span v-else class="text-muted">關閉</span>
                  </td>
                  <td class="text-nowrap small">{{ fmtTs(b.updated_at) }}</td>
                  <td class="pe-3 text-end text-nowrap">
                    <button class="btn btn-outline-secondary btn-sm me-1" :aria-expanded="openId === b.id ? 'true' : 'false'"
                      @click="toggle(b)"><i class="bi me-1" :class="openId === b.id ? 'bi-chevron-up' : 'bi-eye'"></i>{{ openId === b.id ? '收起' : '查看' }}</button>
                    <button v-if="canWrite && b.shared" class="btn btn-outline-warning btn-sm me-1" :disabled="busy === b.id"
                      @click="unshare(b)"><i class="bi bi-link-45deg me-1"></i>關閉分享</button>
                    <button v-if="canWrite" class="btn btn-outline-danger btn-sm" :disabled="busy === b.id"
                      :aria-label="`刪除 ${b.title}`" @click="remove(b)"><i class="bi bi-trash"></i></button>
                  </td>
                </tr>
                <tr v-if="openId === b.id">
                  <td colspan="9" class="bg-body-tertiary p-3">
                    <div v-if="detailLoading" class="text-muted"><span class="spinner-border spinner-border-sm me-2"></span>載入中…</div>
                    <div v-else-if="detailError" class="text-danger">{{ detailError }}</div>
                    <SquadBoardView v-else-if="detail" :board="detail" card-class="card shadow-sm border-0" />
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <ConfirmModal ref="confirmRef" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { squadAdminApi } from '@/api'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import ConfirmModal from '@/components/ConfirmModal.vue'
import SfChoice from '@/components/SfChoice.vue'
import SortTh from '@/components/SortTh.vue'
import SquadBoardView from '@/components/SquadBoardView.vue'
import { useTableSort } from '@/composables/useTableSort'
import { useAuthStore } from '@/stores/auth'
import { escapeHtml } from '@/utils/html'
import { fmtEventAt, normalizeBoard } from '@/utils/squadBoard'
import { toast } from '@/utils/toast'

const auth = useAuthStore()
const canWrite = computed(() => auth.role === 'admin' || auth.role === 'operator')

const boards = ref([])
const loading = ref(false)
const error = ref('')
const busy = ref('')
const confirmRef = ref(null)

async function readJson(res) {
  const data = res ? await res.json().catch(() => null) : null
  return { ok: !!res?.ok && !!data?.success, data: data || {} }
}

async function load() {
  loading.value = true
  error.value = ''
  const { ok, data } = await readJson(await squadAdminApi.list())
  loading.value = false
  if (!ok) { error.value = data.message || '讀取失敗'; return }
  boards.value = data.data || []
  if (openId.value && !boards.value.some(b => b.id === openId.value)) openId.value = ''
}

// ── 篩選（量少，前端做）──
const query = ref('')
const sharedFilter = ref('')
const sharedOptions = computed(() => [
  { value: 'on', label: '開啟', count: boards.value.filter(b => b.shared).length },
  { value: 'off', label: '關閉', count: boards.value.filter(b => !b.shared).length },
])
const hasActiveFilters = computed(() => !!query.value.trim() || !!sharedFilter.value)
function resetFilters() { query.value = ''; sharedFilter.value = '' }
const filtered = computed(() => {
  const t = query.value.trim().toLowerCase()
  return boards.value.filter(b => {
    if (sharedFilter.value === 'on' && !b.shared) return false
    if (sharedFilter.value === 'off' && b.shared) return false
    if (!t) return true
    return [b.title, b.owner_name, b.owner_scid].some(v => (v || '').toLowerCase().includes(t))
  })
})
const sort = useTableSort(filtered)

function fmtTs(ts) {
  if (!ts) return ''
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleString('zh-TW', { hour12: false })
}

// ── 查看（列內展開唯讀版面）──
const openId = ref('')
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
async function toggle(b) {
  if (openId.value === b.id) { openId.value = ''; return }
  openId.value = b.id
  detail.value = null
  detailError.value = ''
  detailLoading.value = true
  const { ok, data } = await readJson(await squadAdminApi.get(b.id))
  if (openId.value !== b.id) return
  detailLoading.value = false
  if (!ok) { detailError.value = data.message || '讀取失敗'; return }
  detail.value = normalizeBoard(data.data)
}

// ── 關閉分享、刪除 ──
async function unshare(b) {
  const sure = await confirmRef.value.confirm(`關閉 <strong>${escapeHtml(b.title)}</strong> 的分享連結？`,
    { title: '關閉分享', okText: '關閉分享' })
  if (!sure) return
  busy.value = b.id
  const { ok, data } = await readJson(await squadAdminApi.unshare(b.id))
  busy.value = ''
  if (!ok) { toast(data.message || '操作失敗', 'danger'); return }
  b.shared = false
  toast('已關閉分享')
}
async function remove(b) {
  const sure = await confirmRef.value.confirm(`確定要刪除 <strong>${escapeHtml(b.title)}</strong>（${escapeHtml(b.owner_name || b.owner_scid || '')} 建立）？`)
  if (!sure) return
  busy.value = b.id
  const { ok, data } = await readJson(await squadAdminApi.remove(b.id))
  busy.value = ''
  if (!ok) { toast(data.message || '刪除失敗', 'danger'); return }
  boards.value = boards.value.filter(x => x.id !== b.id)
  if (openId.value === b.id) openId.value = ''
  toast('已刪除')
}

onMounted(load)
</script>
