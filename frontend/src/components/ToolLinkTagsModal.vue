<!--
  後台「工具網站 › 標籤管理」跳出視窗：調整標籤順序（玩家頁依標籤分組的順序）、設定玩家頁顯示與否
  （GET/PUT /links/tags，src/models/tool_link.py）。不顯示的標籤不出現在玩家頁的標籤按鈕與分組，網址上也拿掉；
  網址的標籤全部都不顯示時，那個網址也不列。後台列表照常看得到全部。
-->
<template>
  <SfModal id="tl-tags-modal" :open="open" title="標籤管理" icon="bi bi-tags" width="560px" @update:open="v => $emit('update:open', v)">
    <SfState :loading="loading" :error="error" :empty="!loading && !rows.length" empty-text="還沒有標籤。" @retry="load">
      <ol class="list-unstyled mb-3 tlt-list">
        <li v-for="(t, i) in rows" :key="t.name" class="tlt-row" :class="{ 'tlt-row--hidden': t.hidden }">
          <span class="badge bg-secondary">{{ i + 1 }}</span>
          <span class="flex-grow-1 tlt-name">{{ t.name }}<span class="text-muted small ms-1">{{ t.count }} 個網址</span></span>
          <SfToggle :model-value="!t.hidden" :disabled="!canWrite" @update:model-value="v => { t.hidden = !v }">玩家頁顯示</SfToggle>
          <template v-if="canWrite">
            <button type="button" class="btn btn-secondary btn-sm tlt-btn" :disabled="i === 0" :aria-label="`${t.name} 往前`"
              @click="move(i, -1)"><i class="bi bi-arrow-up"></i></button>
            <button type="button" class="btn btn-secondary btn-sm tlt-btn" :disabled="i === rows.length - 1" :aria-label="`${t.name} 往後`"
              @click="move(i, 1)"><i class="bi bi-arrow-down"></i></button>
          </template>
        </li>
      </ol>
      <div v-if="canWrite" class="d-flex gap-2 justify-content-end">
        <button type="button" class="btn btn-outline-secondary btn-sm" :disabled="saving" @click="$emit('update:open', false)">取消</button>
        <button type="button" class="btn btn-primary btn-sm" :disabled="saving || !dirty" @click="save">
          <span v-if="saving" class="spinner-border spinner-border-sm me-1"></span>儲存</button>
      </div>
    </SfState>
  </SfModal>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { toolLinkApi } from '@/api'
import SfModal from '@/components/SfModal.vue'
import SfState from '@/components/SfState.vue'
import SfToggle from '@/components/SfToggle.vue'
import { toast } from '@/utils/toast'

const props = defineProps({
  open: { type: Boolean, default: false },
  canWrite: { type: Boolean, default: false },
})
const emit = defineEmits(['update:open', 'saved'])

const rows = ref([])
const loading = ref(false)
const error = ref('')
const saving = ref(false)
let original = ''
const sig = list => JSON.stringify(list.map(t => [t.name, !!t.hidden]))
const dirty = computed(() => sig(rows.value) !== original)

async function load() {
  loading.value = true
  error.value = ''
  const res = await toolLinkApi.tags()
  const body = res ? await res.json().catch(() => null) : null
  loading.value = false
  if (!res?.ok || !body?.success) {
    error.value = body?.message || '讀取標籤失敗。'
    return
  }
  rows.value = body.data || []
  original = sig(rows.value)
}
// 每次打開都重讀（新增網址時可能多了標籤）
watch(() => props.open, (v) => { if (v) load() })

function move(i, step) {
  const list = rows.value
  ;[list[i], list[i + step]] = [list[i + step], list[i]]
}

async function save() {
  saving.value = true
  const res = await toolLinkApi.saveTags(rows.value.map(t => ({ name: t.name, hidden: !!t.hidden })))
  const body = res ? await res.json().catch(() => null) : null
  saving.value = false
  if (!res?.ok || !body?.success) return toast(body?.message || '儲存失敗', 'danger')
  rows.value = body.data
  original = sig(rows.value)
  toast('已儲存標籤順序與顯示設定')
  emit('saved')
  emit('update:open', false)
}
</script>

<style scoped>
.tlt-row { display: flex; align-items: center; gap: .5rem; padding: .35rem 0; border-bottom: 1px solid var(--bs-border-color); flex-wrap: wrap; }
.tlt-row--hidden .tlt-name { opacity: .55; }
.tlt-name { min-width: 8rem; }
.tlt-btn { min-width: 2rem; }
</style>
