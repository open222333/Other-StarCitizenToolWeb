<!--
  後台「資料同步排程 › 解包資料來源」裡的「自己解包」：在 Windows 桌機跑解包助手（sc-dump.ps1，後端 src/scdump_helper.ps1）
  解包遊戲資料、上傳回來（POST /item/scdump/upload，API 金鑰權限 scdump:write），當成解包資料來源 'self'（src/scdump.py）。
  這裡顯示目前那一份、下載解包助手（網址與檔案清單已填好）、到「API 金鑰」建立上傳用的金鑰、刪掉那一份。
-->
<template>
  <div class="border-top pt-3 mt-3">
    <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
      <h6 class="fw-semibold mb-0 me-auto">自己解包</h6>
      <button type="button" class="btn btn-sm btn-info" :disabled="downloading" @click="downloadHelper">
        <span v-if="downloading" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
        <i v-else class="bi bi-download me-1" aria-hidden="true"></i>下載解包助手</button>
      <button v-if="auth.isAdmin" type="button" class="btn btn-sm btn-outline-secondary" @click="router.push({ name: 'api-keys' })">
        <i class="bi bi-key me-1" aria-hidden="true"></i>建立上傳金鑰</button>
      <button v-if="canWrite && info?.uploaded" type="button" class="btn btn-sm btn-outline-danger" :disabled="deleting" @click="remove">
        <i class="bi bi-trash me-1" aria-hidden="true"></i>刪除這份</button>
    </div>
    <div v-if="loading" class="text-muted small" role="status"><span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>載入中…</div>
    <div v-else-if="loadError" class="small text-warning" role="alert"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ loadError }}</div>
    <template v-else-if="info">
      <div v-if="!info.uploaded" class="small text-muted">還沒上傳</div>
      <template v-else>
        <div class="small mb-1">
          遊戲版本：<strong>{{ info.version }}</strong><span v-if="info.branch" class="text-muted">（{{ info.branch }}）</span>
          · 上傳：{{ fmtTime(info.uploaded_at) }}<span v-if="info.uploaded_by" class="text-muted">（{{ info.uploaded_by }}）</span>
          · {{ info.files.length }} / {{ info.needed.length }} 個檔案
        </div>
        <div v-if="info.missing.length" class="small text-warning">
          <i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>缺少（改用其他來源）：{{ info.missing.join('、') }}
        </div>
      </template>
    </template>
    <ConfirmModal ref="confirmRef" />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { itemApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { toast } from '@/utils/toast'
import { downloadBlob } from '@/utils/download'
import { escapeHtml } from '@/utils/html'
import ConfirmModal from '@/components/ConfirmModal.vue'

const props = defineProps({ canWrite: { type: Boolean, default: false } })
const emit = defineEmits(['changed'])
const auth = useAuthStore()
const router = useRouter()

const loading = ref(true)
const loadError = ref('')
const info = ref(null)
const downloading = ref(false)
const deleting = ref(false)
const confirmRef = ref(null)

function fmtTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('zh-TW', { hour12: false })
}

async function load() {
  loading.value = true
  loadError.value = ''
  const res = await itemApi.scdump()
  const body = res ? await res.json().catch(() => null) : null
  if (res?.ok && body?.success) info.value = body.data
  else loadError.value = body?.message || '讀取自己解包的資料失敗。'
  loading.value = false
}

async function downloadHelper() {
  downloading.value = true
  const res = await itemApi.scdumpHelper(window.location.origin)
  downloading.value = false
  if (!res?.ok) {
    const body = res ? await res.json().catch(() => null) : null
    return toast(body?.message || '下載失敗', 'danger')
  }
  downloadBlob(await res.blob(), 'sc-dump.ps1')
  toast('已下載 sc-dump.ps1，使用方式寫在檔案開頭', 'success')
}

async function remove() {
  if (!props.canWrite || deleting.value) return
  if (!(await confirmRef.value?.confirm(`刪除自己解包的 <strong>${escapeHtml(info.value.version)}</strong>？之後的同步改用其他來源。`,
    { title: '刪除自己解包的資料', okText: '刪除' }))) return
  deleting.value = true
  const res = await itemApi.deleteScdump()
  const body = res ? await res.json().catch(() => null) : null
  deleting.value = false
  if (!(res?.ok && body?.success)) return toast(body?.message || '刪除失敗', 'danger')
  info.value = { ...info.value, ...body.data }
  emit('changed')
  toast('已刪除', 'success')
}

defineExpose({ load })
onMounted(load)
</script>
