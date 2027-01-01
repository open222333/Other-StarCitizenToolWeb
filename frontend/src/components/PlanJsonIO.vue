<!--
  「JSON 設定」按鈕＋跳出視窗（航線規劃 RoutePlanner、合約分配 ContractPlanner 共用）：匯出、匯入、複製範例都在裡面。
  匯出＝把目前表單存成 JSON 檔下載或複製；匯入＝選 JSON 檔（或拖進視窗）或直接貼上內容；複製範例＝複製一份只用名稱寫的設定檔。
  地點、船只寫名稱的，匯入時用 places／ships 對應補上 id，對不到的列在提示裡。格式見 utils/planFile.js。
  snapshot：回傳目前表單；匯入成功 emit('load', data) 換掉整份表單，由頁面自己套用（缺的欄位照預設值）。
  addable（航線規劃）：可以只把檔案裡的站點加進目前的表單，emit('add', stops)；勾選購買地點匯出的檔案（utils/buyPlaces.js）一律用加的。
-->
<template>
  <button type="button" class="btn btn-sm btn-info" aria-haspopup="dialog" @click="openDialog">
    <i class="bi bi-filetype-json me-1"></i>JSON 設定</button>

  <SfModal :id="`plan-json-${kind}`" v-model:open="open" :title="`${title} · JSON 設定`" icon="bi bi-filetype-json" width="640px">
    <section class="pj-sec">
      <h4 class="pj-h">匯出</h4>
      <div class="d-flex flex-wrap gap-2">
        <button type="button" class="btn btn-sm btn-info" @click="doExport"><i class="bi bi-download me-1"></i>下載檔案</button>
        <button type="button" class="btn btn-sm btn-info" @click="copyPlan"><i class="bi bi-clipboard me-1"></i>複製內容</button>
      </div>
    </section>
    <form class="pj-sec" @submit.prevent="importText(text)" @dragover.prevent @drop.prevent="e => readFiles(e.dataTransfer?.files)">
      <h4 class="pj-h">匯入</h4>
      <SfChoice v-if="addable && hasContent" :id="`plan-mode-${kind}`" v-model="mode" :options="MODES" label="匯入方式" required class="mb-2" />
      <div class="d-flex flex-wrap gap-2 mb-2">
        <button type="button" class="btn btn-sm btn-primary" @click="fileEl?.click()"><i class="bi bi-file-earmark-arrow-up me-1"></i>選擇檔案</button>
        <button type="button" class="btn btn-sm btn-secondary" @click="copyExample"><i class="bi bi-clipboard me-1"></i>複製範例</button>
        <input ref="fileEl" type="file" accept=".json,application/json" :multiple="addable" class="d-none" :aria-label="`匯入${title}設定（JSON）`" @change="onPick">
      </div>
      <textarea v-model="text" class="form-control form-control-sm font-monospace" rows="8" spellcheck="false"
        placeholder="貼上 JSON" aria-label="JSON 內容"></textarea>
      <div class="d-flex justify-content-end mt-2">
        <button type="submit" class="btn btn-sm btn-success" :disabled="!text.trim()"><i class="bi bi-check-lg me-1"></i>匯入</button>
      </div>
    </form>
  </SfModal>
</template>

<script setup>
import { computed, ref } from 'vue'
import SfChoice from '@/components/SfChoice.vue'
import SfModal from '@/components/SfModal.vue'
import { resolveBuyStops } from '@/utils/buyPlaces'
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
  addable: { type: Boolean, default: false },
  /** 目前表單有沒有內容（沒有就不用問取代還是加入） */
  hasContent: { type: Boolean, default: false },
})
const emit = defineEmits(['load', 'add'])
const title = computed(() => PLAN_KINDS[props.kind] || '')
const fileEl = ref(null)
const open = ref(false)
const text = ref('')
const MODES = [{ value: 'replace', label: '取代整份表單' }, { value: 'add', label: '只加入站點' }]
const mode = ref('replace')

function doExport() {
  downloadJson(wrapPlan(props.kind, props.snapshot()), planFileName(props.kind))
  toast('已匯出設定檔')
}
function copyPlan() {
  copyText(JSON.stringify(wrapPlan(props.kind, props.snapshot()), null, 2), { okText: '已複製目前的設定' })
}
function openDialog() {
  text.value = ''
  mode.value = 'replace'
  open.value = true
}

/** 匯入一份 JSON 文字；成功回 true（結果用 toast 回報） */
function importText(json, source = '') {
  const res = parsePlanFile(json, props.kind)
  if (!res.ok) {
    toast(`匯入失敗：${res.error}`, 'warning')
    return false
  }
  let missing
  let done = '已匯入'
  if (res.places || (props.addable && props.hasContent && mode.value === 'add')) {
    const r = res.places ? resolveBuyStops(res.data, props.places) : resolveNames({ stops: res.data.stops || [] }, { places: props.places, commodities: props.commodities })
    const stops = (res.places ? r.stops : r.data.stops).filter(s => s?.id)
    missing = r.missing
    if (!stops.length) {
      toast(missing.length ? `匯入失敗，找不到：${some(missing)}` : '匯入失敗：檔案裡沒有站點', 'warning')
      return false
    }
    emit('add', stops)
    done = `已匯入 ${stops.length} 個站點`
  } else {
    const r = resolveNames(res.data, { places: props.places, ships: props.ships, commodities: props.commodities })
    missing = r.missing
    emit('load', r.data)
  }
  open.value = false
  if (missing.length) toast(`${done}，但找不到：${some(missing)}`, 'warning')
  else toast(`${done}${source ? `：${source}` : ''}`)
  return true
}
const some = list => `${list.slice(0, 5).join('、')}${list.length > 5 ? ` 等 ${list.length} 個` : ''}`

async function readFiles(files) {
  for (const file of [...(files || [])].slice(0, props.addable ? 20 : 1)) {
    if (file.size > PLAN_FILE_MAX) {
      toast(`${file.name} 太大（上限 1 MB），不像是設定檔`, 'warning')
      continue
    }
    try {
      importText(await file.text(), file.name)
    } catch {
      toast(`讀不到 ${file.name}`, 'danger')
    }
  }
}
function copyExample() {
  const ex = wrapPlan(props.kind, planExample(props.kind, { places: props.places, ships: props.ships, commodities: props.commodities }))
  delete ex.exported_at
  copyText(JSON.stringify(ex, null, 2), { okText: '已複製範例，改好後貼到下面匯入' })
}
function onPick(e) {
  const files = [...e.target.files]
  e.target.value = ''
  readFiles(files)
}
</script>

<style scoped>
.pj-sec + .pj-sec { margin-top: 1rem; padding-top: 1rem; border-top: 1px solid var(--sf-border); }
.pj-h { margin-bottom: .5rem; font-size: var(--sf-fs-base); font-weight: 700; color: var(--sf-text-strong); }
</style>
