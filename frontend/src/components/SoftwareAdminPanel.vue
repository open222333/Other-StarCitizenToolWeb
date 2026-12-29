<!--
  後台「工具網站」頁的「軟體下載」：維護玩家頁「工具網站」分頁上方的軟體下載（src/models/software.py、/links/software*）。
  一個軟體一張卡：名稱、說明、排序、玩家頁顯示；底下是各版本（平台 Windows／Android／iOS、版本、更新說明、
  上傳的檔案或外部網址、下載次數）。新增／編輯軟體、新增／編輯版本都用跳出視窗（SfModal）。
  新增版本：上傳檔案（單檔上限看後端 max_bytes，環境變數 SOFTWARE_MAX_MB，預設 100 MB；有進度條）或填外部網址擇一；
  編輯版本只改平台、版本、更新說明（檔案／網址要換請新增版本）。
  刪除都是軟刪除（檔案留在伺服器的 data/software）。
-->
<template>
  <div class="card shadow-sm border-0 mt-4">
    <div class="card-body">
      <div class="d-flex flex-wrap align-items-center gap-2 mb-3">
        <h6 class="fw-semibold mb-0"><i class="bi bi-download me-2 text-primary"></i>軟體下載</h6>
        <span class="text-muted small">{{ rows.length }} 個</span>
        <div class="ms-auto d-flex gap-2">
          <button v-if="canWrite" type="button" class="btn btn-primary btn-sm" aria-haspopup="dialog" @click="openSoftware()">
            <i class="bi bi-plus-lg me-1"></i>新增軟體</button>
          <button type="button" class="btn btn-outline-secondary btn-sm" :disabled="loading" @click="load">
            <span v-if="loading" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-arrow-clockwise me-1"></i>重新整理</button>
        </div>
      </div>

      <!-- 上傳資料夾寫不進去（主機 data/software 是 root 的）：後端 storage_check 給的原因與修法 -->
      <div v-if="storageError" class="alert alert-danger py-2 small"><i class="bi bi-exclamation-triangle me-1"></i>{{ storageError }}</div>

      <div v-if="!rows.length && !loading" class="text-muted small">還沒有軟體。</div>
      <div v-for="sw in rows" :key="sw._id" class="border rounded p-3 mb-3">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-1">
          <span class="fw-semibold">{{ sw.name }}</span>
          <span v-if="!sw.player_visible" class="badge text-bg-secondary">玩家頁不顯示</span>
          <span class="text-muted small">排序 {{ sw.sort_order }}</span>
          <div v-if="canWrite" class="ms-auto d-flex flex-wrap gap-2">
            <button type="button" class="btn btn-success btn-sm" aria-haspopup="dialog" @click="openRelease(sw)">
              <i class="bi bi-upload me-1"></i>新增版本</button>
            <button type="button" class="btn btn-outline-primary btn-sm" aria-haspopup="dialog" @click="openSoftware(sw)">
              <i class="bi bi-pencil-square me-1"></i>編輯</button>
            <button type="button" class="btn btn-outline-danger btn-sm" @click="removeSoftware(sw)"><i class="bi bi-trash me-1"></i>刪除</button>
          </div>
        </div>
        <div v-if="sw.description" class="small text-muted mb-2 sw-desc">{{ sw.description }}</div>

        <table v-if="sw.releases.length" class="table table-sm align-middle mb-0">
          <thead><tr><th>平台</th><th>版本</th><th>檔案／網址</th><th class="text-end">下載</th><th>上傳</th><th></th></tr></thead>
          <tbody>
            <tr v-for="r in sw.releases" :key="r.id">
              <td class="text-nowrap">{{ r.platform_label }}</td>
              <td class="text-nowrap">{{ r.version }}
                <div v-if="r.notes" class="small text-muted sw-desc">{{ r.notes }}</div></td>
              <td class="small">
                <template v-if="r.file">{{ r.file.name }}（{{ fmtSize(r.file.size) }}）
                  <div class="text-muted font-monospace sw-sha" :title="r.file.sha256">SHA-256 {{ r.file.sha256.slice(0, 16) }}…</div></template>
                <a v-else :href="r.url" target="_blank" rel="noopener noreferrer">{{ r.url }}</a>
              </td>
              <td class="text-end">{{ r.downloads }}</td>
              <td class="small text-nowrap">{{ dateTime(r.created_at, { utc: true }) }}<div class="text-muted">{{ r.created_by }}</div></td>
              <td class="text-end text-nowrap">
                <template v-if="canWrite">
                  <button type="button" class="btn btn-outline-primary btn-sm me-1" aria-haspopup="dialog"
                    :aria-label="`編輯 ${r.platform_label} ${r.version}`" @click="openRelease(sw, r)"><i class="bi bi-pencil-square"></i></button>
                  <button type="button" class="btn btn-outline-danger btn-sm" :aria-label="`刪除 ${r.platform_label} ${r.version}`"
                    @click="removeRelease(sw, r)"><i class="bi bi-trash"></i></button>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-else class="small text-muted">還沒有版本。</div>
      </div>
    </div>

    <!-- 新增／編輯軟體 -->
    <SfModal id="sw-edit" v-model:open="swOpen" :title="editId ? '編輯軟體' : '新增軟體'" icon="bi bi-download" width="640px">
      <form class="row g-2" @submit.prevent="saveSoftware">
        <div class="col-12 col-md-8">
          <label class="form-label small fw-semibold" for="sw-name">名稱</label>
          <input id="sw-name" v-model="form.name" type="text" maxlength="80" required class="form-control form-control-sm">
        </div>
        <div class="col-6 col-md-4">
          <label class="form-label small fw-semibold" for="sw-order">排序</label>
          <input id="sw-order" v-model.number="form.sort_order" type="number" step="1" class="form-control form-control-sm">
        </div>
        <div class="col-12">
          <label class="form-label small fw-semibold" for="sw-desc">說明</label>
          <textarea id="sw-desc" v-model="form.description" rows="3" maxlength="2000" class="form-control form-control-sm"></textarea>
        </div>
        <div class="col-12">
          <div class="sf-pills"><SfToggle v-model="form.player_visible">玩家頁顯示</SfToggle></div>
        </div>
        <div class="col-12 d-flex gap-2 justify-content-end">
          <button type="button" class="btn btn-outline-secondary btn-sm" @click="swOpen = false">取消</button>
          <button type="submit" class="btn btn-primary btn-sm" :disabled="saving">
            <span v-if="saving" class="spinner-border spinner-border-sm me-1"></span>{{ editId ? '儲存' : '新增' }}</button>
        </div>
      </form>
    </SfModal>

    <!-- 新增／編輯版本：新增時上傳檔案或外部網址擇一；編輯只改平台、版本、更新說明（檔案／網址不能換，要換請新增版本） -->
    <SfModal id="rel-edit" v-model:open="relOpen" :title="relTitle" icon="bi bi-upload" width="720px" :closable="!rel.busy">
      <form v-if="rel.sw" class="row g-2" @submit.prevent="saveRelease">
        <div class="col-6 col-md-3">
          <label class="form-label small fw-semibold" for="rel-pf">平台</label>
          <select id="rel-pf" v-model="rel.platform" class="form-select form-select-sm">
            <option v-for="(label, key) in platforms" :key="key" :value="key">{{ label }}</option>
          </select>
        </div>
        <div class="col-6 col-md-3">
          <label class="form-label small fw-semibold" for="rel-ver">版本</label>
          <input id="rel-ver" v-model="rel.version" type="text" maxlength="40" required class="form-control form-control-sm" placeholder="1.0.0">
        </div>
        <template v-if="!rel.id">
          <div class="col-12 col-md-6">
            <label class="form-label small fw-semibold" for="rel-file">檔案（上限 {{ fmtSize(maxBytes) }}）</label>
            <input id="rel-file" ref="fileEl" type="file" class="form-control form-control-sm" :accept="extensions.join(',')"
              :disabled="!!rel.url.trim() || rel.busy" @change="e => { rel.file = e.target.files?.[0] || null }">
          </div>
          <div class="col-12">
            <label class="form-label small fw-semibold" for="rel-url">或外部下載網址</label>
            <input id="rel-url" v-model="rel.url" type="url" maxlength="2000" class="form-control form-control-sm"
              placeholder="https://apps.apple.com/…" :disabled="!!rel.file || rel.busy">
          </div>
        </template>
        <div v-else class="col-12 col-md-6 small">
          <span class="form-label small fw-semibold d-block mb-1">檔案／網址</span>
          <span v-if="rel.current?.file">{{ rel.current.file.name }}（{{ fmtSize(rel.current.file.size) }}）</span>
          <span v-else class="text-break">{{ rel.current?.url }}</span>
        </div>
        <div class="col-12">
          <label class="form-label small fw-semibold" for="rel-notes">更新說明</label>
          <textarea id="rel-notes" v-model="rel.notes" rows="3" maxlength="2000" class="form-control form-control-sm"></textarea>
        </div>
        <div v-if="rel.busy && rel.file" class="col-12">
          <div class="progress" role="progressbar" :aria-valuenow="Math.round(rel.progress * 100)" aria-valuemin="0" aria-valuemax="100">
            <div class="progress-bar" :style="{ width: `${Math.round(rel.progress * 100)}%` }">{{ Math.round(rel.progress * 100) }}%</div>
          </div>
        </div>
        <div class="col-12 d-flex gap-2 justify-content-end">
          <button type="button" class="btn btn-outline-secondary btn-sm" :disabled="rel.busy" @click="relOpen = false">取消</button>
          <button type="submit" class="btn btn-success btn-sm" :disabled="rel.busy">
            <span v-if="rel.busy" class="spinner-border spinner-border-sm me-1"></span>{{ rel.id ? '儲存' : '新增版本' }}</button>
        </div>
      </form>
    </SfModal>
    <ConfirmModal ref="confirmRef" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { softwareApi } from '@/api'
import ConfirmModal from '@/components/ConfirmModal.vue'
import SfModal from '@/components/SfModal.vue'
import SfToggle from '@/components/SfToggle.vue'
import { useAuthStore } from '@/stores/auth'
import { dateTime, fileSize } from '@/utils/format'
import { getJson } from '@/utils/getJson'
import { toast } from '@/utils/toast'
import { escapeHtml } from '@/utils/html'

const auth = useAuthStore()
const canWrite = computed(() => auth.role === 'admin' || auth.role === 'operator')
const rows = ref([])
const loading = ref(false)
const platforms = ref({ windows: 'Windows', android: 'Android', ios: 'iOS' })
const maxBytes = ref(100 * 1024 * 1024)
const extensions = ref([])
const storageError = ref('')
const confirmRef = ref(null)

const fmtSize = n => fileSize(n)   // utils/format.js

async function load() {
  loading.value = true
  const { ok, body, message } = await getJson(() => softwareApi.list(), '')
  loading.value = false
  if (!ok) return toast(message || '讀取軟體下載失敗', 'danger')
  rows.value = body.data || []
  platforms.value = body.platforms || platforms.value
  maxBytes.value = body.max_bytes || maxBytes.value
  extensions.value = body.extensions || []
  storageError.value = body.storage_error || ''
}
onMounted(load)

// ── 軟體（新增／編輯用跳出視窗）──
const emptyForm = () => ({ name: '', description: '', sort_order: 0, player_visible: true })
const form = reactive(emptyForm())
const editId = ref('')
const saving = ref(false)
const swOpen = ref(false)
function openSoftware(sw = null) {
  Object.assign(form, sw
    ? { name: sw.name, description: sw.description, sort_order: sw.sort_order, player_visible: sw.player_visible }
    : emptyForm())
  editId.value = sw?._id || ''
  swOpen.value = true
}
async function saveSoftware() {
  saving.value = true
  const res = editId.value ? await softwareApi.update(editId.value, { ...form }) : await softwareApi.create({ ...form })
  const body = res ? await res.json().catch(() => null) : null
  saving.value = false
  if (!res?.ok || !body?.success) return toast(body?.message || '儲存失敗', 'danger')
  toast(editId.value ? '已儲存' : '已新增軟體')
  swOpen.value = false
  load()
}
async function removeSoftware(sw) {
  if (!await confirmRef.value?.confirm(`確定刪除 <strong>${escapeHtml(sw.name)}</strong>？玩家頁不會再顯示（檔案留在伺服器）。`, { title: '刪除軟體' })) return
  const res = await softwareApi.remove(sw._id)
  if (!res?.ok) return toast('刪除失敗', 'danger')
  toast('已刪除')
  load()
}

// ── 版本（新增／編輯用跳出視窗；新增：上傳檔案或外部網址擇一，編輯：平台、版本、更新說明）──
const emptyRel = () => ({ sw: null, id: '', current: null, platform: 'windows', version: '', notes: '', url: '', file: null,
  busy: false, progress: 0 })
const rel = reactive(emptyRel())
const relOpen = ref(false)
const fileEl = ref(null)
const relTitle = computed(() => `${rel.sw?.name || ''} · ${rel.id ? '編輯版本' : '新增版本'}`)
function openRelease(sw, r = null) {
  Object.assign(rel, emptyRel(), { sw, id: r?.id || '', current: r,
    platform: r?.platform || 'windows', version: r?.version || '', notes: r?.notes || '' })
  if (fileEl.value) fileEl.value.value = ''
  relOpen.value = true
}
async function saveRelease() {
  if (rel.id) return updateRelease()
  if (!rel.file && !rel.url.trim()) return toast('請選擇檔案或填外部下載網址', 'warning')
  if (rel.file && rel.file.size > maxBytes.value) return toast(`檔案太大（上限 ${fmtSize(maxBytes.value)}）`, 'warning')
  const fd = new FormData()
  fd.append('platform', rel.platform)
  fd.append('version', rel.version.trim())
  fd.append('notes', rel.notes.trim())
  if (rel.file) fd.append('file', rel.file, rel.file.name)
  else fd.append('url', rel.url.trim())
  rel.busy = true
  rel.progress = 0
  const res = await softwareApi.addRelease(rel.sw._id, fd, (p) => { rel.progress = p })
  rel.busy = false
  if (res.status === 413) return toast(`檔案太大（上限 ${fmtSize(maxBytes.value)}）`, 'danger')
  if (res.status !== 201 || !res.body?.success) return toast(res.body?.message || '新增版本失敗', 'danger')
  toast(`已新增 ${platforms.value[rel.platform]} ${rel.version.trim()}`)
  relOpen.value = false
  load()
}
async function updateRelease() {
  rel.busy = true
  const res = await softwareApi.updateRelease(rel.sw._id, rel.id,
    { platform: rel.platform, version: rel.version.trim(), notes: rel.notes.trim() })
  const body = res ? await res.json().catch(() => null) : null
  rel.busy = false
  if (!res?.ok || !body?.success) return toast(body?.message || '儲存失敗', 'danger')
  toast('已儲存版本')
  relOpen.value = false
  load()
}
async function removeRelease(sw, r) {
  if (!await confirmRef.value?.confirm(`確定刪除 <strong>${escapeHtml(`${r.platform_label} ${r.version}`)}</strong>？`, { title: '刪除版本' })) return
  const res = await softwareApi.removeRelease(sw._id, r.id)
  if (!res?.ok) return toast('刪除失敗', 'danger')
  toast('已刪除')
  load()
}
</script>

<style scoped>
.sw-desc { white-space: pre-line; }
.sw-sha { font-size: .75rem; }
</style>
