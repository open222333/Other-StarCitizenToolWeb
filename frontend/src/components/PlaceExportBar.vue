<!--
  購買地點列表勾選後的操作列：全選、清除、匯出 JSON（下載）、複製 JSON；航線規劃「JSON 設定」讀進去變成站點並比較（utils/buyPlaces.js）。
  state：composables/usePlacePicks.js 的結果。沒有勾選時不顯示。
-->
<template>
  <div v-if="state.count.value" class="d-flex flex-wrap align-items-center gap-2 my-2">
    <span class="small text-muted">已勾選 {{ state.count.value }} 處</span>
    <button v-if="state.count.value < state.total.value" type="button" class="btn btn-sm btn-secondary" @click="state.all()">全選</button>
    <button type="button" class="btn btn-sm btn-warning" @click="state.clear()">清除勾選</button>
    <button type="button" class="btn btn-sm btn-info" @click="download"><i class="bi bi-download me-1"></i>匯出 JSON</button>
    <button type="button" class="btn btn-sm btn-info" @click="copy"><i class="bi bi-clipboard me-1"></i>複製 JSON</button>
  </div>
</template>

<script setup>
import { buyStops } from '@/utils/buyPlaces'
import { copyText } from '@/utils/clipboard'
import { downloadJson } from '@/utils/download'
import { PLACES_KIND, planFileName, wrapPlan } from '@/utils/planFile'
import { toast } from '@/utils/toast'

const props = defineProps({
  state: { type: Object, required: true },
})

const plan = () => wrapPlan(PLACES_KIND, { stops: buyStops(props.state.picks.value) })
function download() {
  downloadJson(plan(), planFileName(PLACES_KIND))
  toast('已匯出，可到「航線規劃」的「JSON 設定」讀入')
}
function copy() {
  copyText(JSON.stringify(plan(), null, 2), { okText: '已複製，可到「航線規劃」的「JSON 設定」貼上' })
}
</script>
