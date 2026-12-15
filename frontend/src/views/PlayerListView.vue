<!-- 玩家管理列表（規格書第 4 節） -->
<template>
  <div>
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h5 class="mb-0 fw-bold"><i class="bi bi-people me-2 text-primary"></i>玩家</h5>
      <div class="d-flex gap-2 align-items-center">
        <button class="btn btn-primary btn-sm" @click="playerModalRef.open()">
          <i class="bi bi-plus-lg me-1"></i>新增玩家
        </button>
      </div>
    </div>

    <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；前端即時過濾 -->
    <AdminSearchCard :active="hasActiveFilters" :copy-link="urlState.flushNow" @clear="resetFilters">
      <AdminSearchField label="玩家名稱／SCID／Discord" col="col-12 col-md-6 col-xl-3">
        <SearchBox v-model="keyword" placeholder="輸入玩家名稱 / SCID / Discord" />
      </AdminSearchField>
      <template #options>
        <!-- 已移除的玩家預設不顯示，但要有辦法看到他們才能還原：
             誤刪之後那個人在名冊上等於消失，而他的遊戲ID重新註冊時
             又會被擋（同ID已有使用中資料），沒有這個開關就沒人能修。 -->
        <SfToggle :model-value="showDeleted" @update:model-value="toggleDeleted">顯示已移除</SfToggle>
      </template>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="pSort" field="player_name" class="ps-3">玩家名稱</SortTh>
                <SortTh :sort="pSort" field="star_citizen_id">Star Citizen ID</SortTh>
                <SortTh :sort="pSort" field="discord_name">Discord</SortTh>
                <SortTh :sort="pSort" field="created_at">加入日期</SortTh>
                <th style="width:160px" class="pe-3">操作</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="5" :loading="store.loading" :error="store.loadError" :empty="!filtered.length"
                :empty-text="keyword.trim() ? '沒有符合條件的玩家' : '尚無玩家資料'" @retry="store.load(showDeleted)">
                <tr v-for="p in pSort.sorted.value" :key="p._id"
                  :class="['row-click', { 'row-deleted': p.deleted_at }]" role="button" tabindex="0"
                  :aria-label="`${p.player_name} 的詳細資料`"
                  @click="goDetail(p._id)" @keydown.enter.self="goDetail(p._id)">
                  <td class="ps-3 fw-semibold">
                    {{ p.player_name }}
                    <span v-if="p.deleted_at" class="badge bg-secondary ms-1">已移除</span>
                  </td>
                  <td class="small text-muted">{{ p.star_citizen_id }}</td>
                  <td class="small">{{ p.discord_name || '—' }}</td>
                  <td class="text-muted small">{{ fmtDate(p.created_at) }}</td>
                  <td class="pe-3" @click.stop>
                    <!-- 已移除的玩家只留「還原」一個動作：編輯／再刪一次都沒有意義 -->
                    <button v-if="p.deleted_at" class="btn btn-sm btn-outline-success"
                      @click="handleRestore(p)">
                      <i class="bi bi-arrow-counterclockwise"></i> 還原
                    </button>
                    <template v-else>
                      <button class="btn btn-sm btn-outline-secondary me-1" @click="playerModalRef.open(p)">
                        <i class="bi bi-pencil"></i> 編輯
                      </button>
                      <button class="btn btn-sm btn-outline-danger" :aria-label="`刪除 ${p.player_name}`" @click="handleDelete(p)">
                        <i class="bi bi-trash"></i>
                      </button>
                    </template>
                  </td>
                </tr>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <PlayerFormModal ref="playerModalRef" @saved="onSaved" />
    <ConfirmModal    ref="confirmModalRef" />
  </div>
</template>

<script setup>
import { toast } from '@/utils/toast'
import { ref, computed, onMounted } from 'vue'
import { adminPath } from '@/router'
import { useRouter } from 'vue-router'
import { usePlayerStore } from '@/stores/player'
import { playerApi } from '@/api'
import SortTh from '@/components/SortTh.vue'
import { useTableSort } from '@/composables/useTableSort'
import SearchBox        from '@/components/SearchBox.vue'
import AdminSearchCard  from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import SfToggle         from '@/components/SfToggle.vue'
import SfStateRow       from '@/components/SfStateRow.vue'
import PlayerFormModal   from '@/components/PlayerFormModal.vue'
import ConfirmModal      from '@/components/ConfirmModal.vue'
import { escapeHtml } from '@/utils/html'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { urlStr } from '@/composables/useUrlSync'

const router = useRouter()
const store  = usePlayerStore()
const keyword = ref('')
// 「顯示已移除」記在這頁自己（網址 pl_del）：store.includeDeleted 也會被玩家詳細頁的 load(true) 改到，
// 不拿它當這頁的條件，免得從詳細頁回來時開關自己變成開的。
const showDeleted = ref(false)

const playerModalRef  = ref(null)
const confirmModalRef = ref(null)

const filtered = computed(() => {
  if (!keyword.value) return store.players
  const kw = keyword.value.toLowerCase()
  return store.players.filter(p =>
    `${p.player_name} ${p.star_citizen_id} ${p.discord_name || ''}`.toLowerCase().includes(kw)
  )
})
const hasActiveFilters = computed(() => !!keyword.value.trim() || showDeleted.value)
function resetFilters() {
  keyword.value = ''
  if (showDeleted.value) toggleDeleted(false)
}

const pSort = useTableSort(filtered, { accessors: {
  created_at: p => (p.created_at ? new Date(p.created_at).getTime() : null),
} })

// 條件／排序記在網址（pl_ 前綴，同艦船的 vm_；見 composables/useAdminUrlState.js）
const SORT_FIELDS = ['player_name', 'star_citizen_id', 'discord_name', 'created_at']
const urlState = useAdminUrlState('pl_', {
  read: q => {
    keyword.value = urlStr(q.q)
    showDeleted.value = urlStr(q.del) === '1'
    if (SORT_FIELDS.includes(urlStr(q.s))) {
      pSort.sortKey.value = urlStr(q.s)
      pSort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
    }
  },
  write: () => ({
    q: keyword.value.trim(),
    del: showDeleted.value,
    s: pSort.sortKey.value,
    d: pSort.sortKey.value ? pSort.sortDir.value : '',
  }),
})

function fmtDate(d) { return d ? new Date(d).toLocaleDateString('zh-TW') : '—' }
function goDetail(id) { router.push(adminPath(`/players/${id}`)) }

function flash(text, type = 'danger') {
  toast(text, type)
}

async function onSaved() { await store.load(showDeleted.value) }

function toggleDeleted(checked) {
  showDeleted.value = !!checked
  store.load(showDeleted.value)
}

async function handleDelete(p) {
  const ok = await confirmModalRef.value.confirm(
    `確定要移除玩家 <strong>${escapeHtml(p.player_name)}</strong>？<br>`
    + '<span class="small text-muted">資料會保留，之後可以用「顯示已移除」找回來。</span>'
  )
  if (!ok) return
  const res = await playerApi.remove(p._id)
  if (!res) return
  const data = await res.json().catch(() => null)
  if (data?.success) store.load(showDeleted.value)
  else flash(data?.message || '移除失敗')
}

async function handleRestore(p) {
  const ok = await confirmModalRef.value.confirm(
    `確定要還原玩家 <strong>${escapeHtml(p.player_name)}</strong>？<br>`
    + '<span class="small text-muted">他原本的庫存與藍圖會一併回到名下。</span>'
  )
  if (!ok) return
  const res = await playerApi.restore(p._id)
  if (!res) return
  const data = await res.json().catch(() => null)
  if (data?.success) {
    flash(`已還原 ${p.player_name}`, 'success')
    store.load(showDeleted.value)
  } else {
    flash(data?.message || '還原失敗')
  }
}


onMounted(() => store.load(showDeleted.value))
</script>

<style scoped>
.row-click { cursor: pointer; }
/* 已移除的玩家：整列淡化，跟使用中的名冊一眼分得開 */
.row-deleted > td { opacity: .55; }
</style>
