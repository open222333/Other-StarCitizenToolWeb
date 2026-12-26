<!--
  後台「資料同步排程 › 解包資料來源」：scunpacked-data（礦物、地點、艦船配件與掛點、藍圖品質、英文在地化表）
  要從哪裡抓（src/scunpacked_source.py）。官方跟 Wiki API 一起更新，遊戲改版後常常晚好幾天；同格式的社群鏡像
  可能先跟上。「自動」挑遊戲版本最新的；「新版本優先」開著時，解包比 Wiki 新就讓多來源合併先用解包的值。
  換來源後，下一次同步礦物、地點、艦船配件、藍圖、翻譯時才會用新的資料。
  下面的「自己解包」（ScdumpPanel.vue）：桌機跑解包助手上傳的資料，也是其中一個來源。
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-3">
      <h6 class="fw-semibold mb-3">解包資料來源（scunpacked）</h6>
      <div v-if="loading" class="text-muted small" role="status"><span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>載入中…</div>
      <div v-else-if="loadError" class="small" role="alert">
        <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ loadError }}</span>
        <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="load">重試</button>
      </div>
      <template v-else-if="info">
        <div class="d-flex flex-wrap align-items-center gap-3 mb-2">
          <div>
            <span class="form-label small fw-semibold d-block mb-1">來源</span>
            <SfChoice id="sus-mode" :model-value="info.settings.mode" :options="modeOptions" label="來源" required
              @update:model-value="v => save({ mode: v })" />
          </div>
          <div>
            <span class="form-label small fw-semibold d-block mb-1">多來源合併</span>
            <div class="sf-pills sf-pills--field">
              <SfToggle :model-value="info.settings.prefer_newer" :disabled="!canWrite || saving"
                @update:model-value="v => save({ prefer_newer: v })">解包比 Wiki 新時優先用解包</SfToggle>
            </div>
          </div>
          <button v-if="canWrite" type="button" class="btn btn-sm btn-info ms-auto" :disabled="checking" @click="check">
            <span v-if="checking" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
            <i v-else class="bi bi-arrow-repeat me-1"></i>重新檢查版本</button>
        </div>
        <div class="small mb-2">
          Wiki 主檔版本：<strong>{{ info.wiki_version || '—' }}</strong>
          <template v-if="info.last_choice">
            · 目前使用：<strong>{{ info.last_choice.label }}</strong>（{{ info.last_choice.version || '版本不明' }}，{{ info.last_choice.reason }}）
            <span v-if="info.newer_than_wiki" class="badge bg-success ms-1">比 Wiki 新</span>
          </template>
          <template v-else> · 還沒有同步過解包資料</template>
        </div>
        <table v-if="info.last_choice?.mirrors?.length" class="table table-sm small mb-0">
          <thead><tr><th>鏡像</th><th>遊戲版本</th><th>產生時間</th><th>狀態</th></tr></thead>
          <tbody>
            <tr v-for="m in info.last_choice.mirrors" :key="m.key" :class="{ 'fw-semibold': m.key === info.last_choice.key }">
              <td>{{ m.label }}</td>
              <td>{{ m.version || '—' }}<span v-if="m.inferred" class="text-muted">（同 Wiki）</span></td>
              <td>{{ m.generated_at || '—' }}</td>
              <td><span v-if="m.error" class="text-warning">{{ m.error }}</span><span v-else-if="m.key === info.last_choice.key">使用中</span><span v-else>可用</span></td>
            </tr>
          </tbody>
        </table>
      </template>
      <ScdumpPanel :can-write="canWrite" @changed="onDumpChanged" />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { itemApi } from '@/api'
import { toast } from '@/utils/toast'
import SfChoice from '@/components/SfChoice.vue'
import SfToggle from '@/components/SfToggle.vue'
import ScdumpPanel from '@/components/ScdumpPanel.vue'

const props = defineProps({ canWrite: { type: Boolean, default: false } })
// 選擇或版本變了：通知排程頁重新讀上游 API 表（「資料版本」欄）
const emit = defineEmits(['changed'])

const loading = ref(true)
const loadError = ref('')
const info = ref(null)
const saving = ref(false)
const checking = ref(false)
const modeOptions = computed(() => [{ value: 'auto', label: '自動（版本最新）' },
  ...(info.value?.mirrors || []).map(m => ({ value: m.key, label: m.label }))])

async function load() {
  loading.value = true
  loadError.value = ''
  const res = await itemApi.scunpackedSource()
  const body = res ? await res.json().catch(() => null) : null
  if (res?.ok && body?.success) info.value = body.data
  else loadError.value = body?.message || '讀取解包資料來源失敗。'
  loading.value = false
}

async function save(patch) {
  if (!props.canWrite || saving.value) return
  saving.value = true
  const res = await itemApi.setScunpackedSource(patch)
  const body = res ? await res.json().catch(() => null) : null
  saving.value = false
  if (!(res?.ok && body?.success)) return toast(body?.message || '儲存失敗', 'danger')
  info.value.settings = body.data
  emit('changed')
  toast('mode' in patch ? '已儲存，下一次同步起套用' : '已儲存，已重新合併', 'success')
}

async function check() {
  checking.value = true
  const res = await itemApi.checkScunpackedSource()
  const body = res ? await res.json().catch(() => null) : null
  checking.value = false
  if (!(res?.ok && body?.success)) return toast(body?.message || '檢查失敗', 'danger')
  info.value = body.data
  emit('changed')
  toast(`已檢查：使用 ${body.data.last_choice?.label || '官方'}`, 'success')
}

// 刪掉自己解包的那一份：重新選來源（不然表格還顯示舊的選擇）
async function onDumpChanged() {
  const res = await itemApi.checkScunpackedSource()
  const body = res ? await res.json().catch(() => null) : null
  if (res?.ok && body?.success) info.value = body.data
  emit('changed')
}

onMounted(load)
</script>
