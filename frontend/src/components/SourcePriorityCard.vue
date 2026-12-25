<!--
  後台「資料同步排程 › 來源優先順序」：同一筆資料有好幾個來源時（艦船美金價、基本數值、物品基本資料），
  每個欄位群組依這裡的順序取值，前面的來源沒有值才往下一個找（src/source_merge.py）。
  用上下按鈕調整，按「儲存」後端會立刻重新合併那份資料；「值不同」列出各來源數值不一樣的資料。
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-3">
      <h6 class="fw-semibold mb-3">來源優先順序</h6>
      <div v-if="loading" class="text-muted small" role="status"><span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>載入中…</div>
      <div v-else-if="loadError" class="small" role="alert">
        <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ loadError }}</span>
        <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="load">重試</button>
      </div>
      <div v-else class="row g-3">
        <div v-for="g in groups" :key="g.key" class="col-12 col-lg-4">
          <div class="border rounded p-2 h-100 d-flex flex-column">
            <div class="fw-semibold">{{ g.label }}</div>
            <div class="small text-muted mb-2">{{ g.fields.map(f => f.label).join('、') }}</div>
            <!-- 「新版本優先」（ScunpackedSourceCard）讓實際順序跟設定不同時標出來 -->
            <div v-if="g.effective && g.effective.join(',') !== keys(g.order)" class="small text-warning mb-1">
              <i class="bi bi-info-circle me-1" aria-hidden="true"></i>目前遊戲解包比 Wiki 新，實際先用解包（scunpacked）
            </div>
            <ol class="list-unstyled mb-2">
              <li v-for="(src, i) in drafts[g.key]" :key="src.key" class="d-flex align-items-center gap-2 py-1">
                <span class="badge bg-secondary">{{ i + 1 }}</span>
                <span class="flex-grow-1 small">{{ src.label }}</span>
                <template v-if="canWrite">
                  <button type="button" class="btn btn-secondary btn-sm spc-btn" :disabled="i === 0"
                    :aria-label="`${src.label} 往前`" @click="move(g.key, i, -1)"><i class="bi bi-arrow-up"></i></button>
                  <button type="button" class="btn btn-secondary btn-sm spc-btn" :disabled="i === drafts[g.key].length - 1"
                    :aria-label="`${src.label} 往後`" @click="move(g.key, i, 1)"><i class="bi bi-arrow-down"></i></button>
                </template>
              </li>
            </ol>
            <div class="mt-auto d-flex flex-wrap align-items-center gap-2">
              <button v-if="canWrite" type="button" class="btn btn-primary btn-sm" :disabled="!dirty(g) || saving === g.key"
                @click="save(g)">
                <span v-if="saving === g.key" class="spinner-border spinner-border-sm me-1"></span>儲存</button>
              <button v-if="canWrite && dirty(g)" type="button" class="btn btn-secondary btn-sm" @click="reset(g)">取消</button>
              <button type="button" class="btn btn-info btn-sm ms-auto" @click="toggleConflicts(g.key)">
                值不同<span v-if="conflicts[g.key] && !conflicts[g.key].error" class="ms-1">（{{ conflicts[g.key].total }}）</span></button>
            </div>
            <div v-if="openConflicts === g.key" class="mt-2">
              <div v-if="!conflicts[g.key]" class="small text-muted" role="status"><span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>載入中…</div>
              <div v-else-if="conflicts[g.key].error" class="small" role="alert">
                <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ conflicts[g.key].error }}</span>
                <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="loadConflicts(g.key)">重試</button>
              </div>
              <div v-else-if="!conflicts[g.key].rows.length" class="small text-muted">各來源的值都一致</div>
              <div v-else class="table-responsive spc-conflicts">
                <table class="table table-sm small mb-0">
                  <thead><tr><th>名稱</th><th>欄位</th><th>各來源</th></tr></thead>
                  <tbody>
                    <tr v-for="r in conflicts[g.key].rows" :key="`${r._id}-${r.field}`">
                      <td>{{ r.name_zh || r.name || r._id }}
                        <div v-if="r.name_zh && r.name && r.name_zh !== r.name" class="text-muted small">{{ r.name }}</div></td>
                      <td class="text-nowrap">{{ r.field_label }}</td>
                      <td>
                        <div v-for="v in r.values" :key="v.source" :class="{ 'fw-semibold': v.source === r.used }">
                          {{ v.label }}：{{ v.value }}<i v-if="v.source === r.used" class="bi bi-check2 ms-1" title="目前採用"></i>
                        </div>
                      </td>
                    </tr>
                  </tbody>
                </table>
                <div v-if="conflicts[g.key].total > conflicts[g.key].rows.length" class="small text-muted mt-1">
                  只列前 {{ conflicts[g.key].rows.length }} 筆，共 {{ conflicts[g.key].total }} 筆</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { itemApi } from '@/api'
import { toast } from '@/utils/toast'

defineProps({ canWrite: { type: Boolean, default: false } })

const loading = ref(true)
const loadError = ref('')
const groups = ref([])
const drafts = reactive({})
const saving = ref('')
const conflicts = reactive({})
const openConflicts = ref('')

async function load() {
  loading.value = true
  loadError.value = ''
  const res = await itemApi.sourcePriority()
  const body = res ? await res.json().catch(() => null) : null
  if (!(res?.ok && body?.success)) loadError.value = body?.message || '讀取來源優先順序失敗。'
  groups.value = body?.success ? body.data : []
  for (const g of groups.value) drafts[g.key] = [...g.order]
  loading.value = false
}

const keys = list => list.map(s => s.key).join(',')
const dirty = g => keys(drafts[g.key] || []) !== keys(g.order)

function move(key, i, step) {
  const list = drafts[key]
  ;[list[i], list[i + step]] = [list[i + step], list[i]]
}

function reset(g) { drafts[g.key] = [...g.order] }

async function save(g) {
  saving.value = g.key
  const res = await itemApi.setSourcePriority(g.key, drafts[g.key].map(s => s.key))
  const body = res ? await res.json().catch(() => null) : null
  saving.value = ''
  if (!(res?.ok && body?.success)) {
    toast(body?.message || '儲存失敗', 'danger')
    return
  }
  g.order = [...drafts[g.key]]
  const m = body.data.merged || {}
  const n = (m.vehicles?.updated || 0) + (m.items?.updated || 0)
  const added = m.items?.supplement_added || 0
  toast(`已儲存，重新合併更新 ${n} 筆${added ? `，補上 ${added} 個物品` : ''}`, 'success')
  delete conflicts[g.key]
  if (openConflicts.value === g.key) loadConflicts(g.key)
}

async function loadConflicts(key) {
  delete conflicts[key]
  const res = await itemApi.sourceConflicts(key)
  const body = res ? await res.json().catch(() => null) : null
  // 失敗不要當成「沒有衝突」：記錯誤，畫面顯示錯誤＋重試
  conflicts[key] = res?.ok && body?.success ? body.data : { total: 0, rows: [], error: body?.message || '讀取失敗。' }
}

function toggleConflicts(key) {
  openConflicts.value = openConflicts.value === key ? '' : key
  if (openConflicts.value && !conflicts[key]) loadConflicts(key)
}

onMounted(load)
</script>

<style scoped>
.spc-btn { min-width: 2rem; }
.spc-conflicts { max-height: 20rem; overflow-y: auto; }
</style>
