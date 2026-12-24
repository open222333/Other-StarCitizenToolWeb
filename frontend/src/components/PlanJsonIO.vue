<!--
  「匯出設定」「匯入設定」「複製範例」按鈕（航線規劃 RoutePlanner、合約分配 ContractPlanner 共用）：
  匯出＝把目前表單存成 JSON 檔下載；匯入＝選 JSON 檔（或拖進按鈕）換掉整份表單；複製範例＝複製一份只用名稱寫的設定檔。
  地點、船只寫名稱的，匯入時用 places／ships 對應補上 id，對不到的列在提示裡。格式見 utils/planFile.js。
  snapshot：回傳目前表單；匯入成功 emit('load', data)，由頁面自己套用（缺的欄位照預設值）。
-->
<template>
  <button type="button" class="btn btn-sm btn-info" @click="doExport">
    <i class="bi bi-download me-1"></i>匯出設定</button>
  <button type="button" class="btn btn-sm btn-info" :disabled="reading" @click="fileEl?.click()"
    @dragover.prevent @drop.prevent="e => readFile(e.dataTransfer?.files?.[0])">
    <span v-if="reading" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
    <i v-else class="bi bi-upload me-1"></i>匯入設定</button>
  <button type="button" class="btn btn-sm btn-secondary" @click="copyExample">
    <i class="bi bi-clipboard me-1"></i>複製範例</button>
  <input ref="fileEl" type="file" accept=".json,application/json" class="d-none" :aria-label="`匯入${title}設定（JSON）`"
    @change="onPick">
</template>

<script setup>
import { computed, ref } from 'vue'
import { downloadJson } from '@/utils/download'
import { copyText } from '@/utils/clipboard'
import { PLAN_FILE_MAX, PLAN_KINDS, parsePlanFile, planExample, planFileName, resolveNames, wrapPlan } from '@/utils/planFile'
import { toast } from '@/utils/toast'

const props = defineProps({
  /** route（航線規劃）／contracts（合約分配） */
  kind: { type: String, required: true },
  /** () => 目前表單 */
  snapshot: { type: Function, required: true },
  /** 地點、船清單（名稱對應、範例用） */
  places: { type: Array, default: () => [] },
  ships: { type: Array, default: () => [] },
  /** 商品清單（貨物名稱對應成「中文（英文）」、範例的貨物用） */
  commodities: { type: Array, default: () => [] },
})
const emit = defineEmits(['load'])
const title = computed(() => PLAN_KINDS[props.kind] || '')
const fileEl = ref(null)
const reading = ref(false)

function doExport() {
  downloadJson(wrapPlan(props.kind, props.snapshot()), planFileName(props.kind))
  toast('已匯出設定檔')
}

async function readFile(file) {
  if (!file) return
  if (file.size > PLAN_FILE_MAX) return toast('檔案太大（上限 1 MB），不像是設定檔', 'warning')
  reading.value = true
  try {
    const res = parsePlanFile(await file.text(), props.kind)
    if (!res.ok) return toast(`匯入失敗：${res.error}`, 'warning')
    const { data, missing } = resolveNames(res.data, { places: props.places, ships: props.ships, commodities: props.commodities })
    emit('load', data)
    if (missing.length) toast(`已匯入，但找不到：${missing.slice(0, 5).join('、')}${missing.length > 5 ? ` 等 ${missing.length} 個` : ''}`, 'warning')
    else toast(`已匯入：${file.name}`)
  } catch {
    toast('讀不到這個檔案', 'danger')
  } finally {
    reading.value = false
  }
}
function copyExample() {
  const ex = wrapPlan(props.kind, planExample(props.kind, { places: props.places, ships: props.ships, commodities: props.commodities }))
  delete ex.exported_at
  copyText(JSON.stringify(ex, null, 2), { okText: '已複製範例（存成 .json 檔再匯入）' })
}
function onPick(e) {
  readFile(e.target.files?.[0])
  e.target.value = ''
}
</script>
