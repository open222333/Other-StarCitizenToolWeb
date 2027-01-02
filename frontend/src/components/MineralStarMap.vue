<!--
  一種礦物的產地星圖：標出全部挖得到的地點（utils/mineralPlaces.js 的 mineralMarkers），下面一排地點按鈕點了飛過去。
  資料庫「礦物」的「星圖」視窗、資料庫 › 星圖的「礦物產地」共用；對不到座標的地點列在最後（沒有按鈕）。
  occurrences＝礦物的 all／occurrences；focus＝開場飛到的地點（placeKey）。#info 插槽轉給星圖。
-->
<template>
  <SfState :loading="loading" :error="failed ? '讀取星圖失敗。' : ''" @retry="load">
    <StarMap3D ref="mapRef" v-model:system="system" :map="starMapBase" :systems="systems" :markers="markers" :focus="focus">
      <template #info="{ item }"><slot name="info" :item="item"></slot></template>
    </StarMap3D>
    <div class="d-flex flex-wrap gap-1 mt-2">
      <button v-for="m in shown" :key="m.key" type="button" class="btn btn-sm btn-info" @click="mapRef?.flyToMarker(m.key)">{{ m.label }}</button>
      <span v-for="o in unplaced" :key="o.key" class="sf-chip align-self-center mb-0" title="遊戲資料沒有座標">{{ o.name_zh || o.name }}</span>
    </div>
  </SfState>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import SfState from '@/components/SfState.vue'
import StarMap3D from '@/components/StarMap3D.vue'
import { mineralMarkers, placeKey } from '@/utils/mineralPlaces'
import { loadStarMap, starMapBase } from '@/utils/starMap'

const props = defineProps({
  fetcher: { type: Function, required: true },
  occurrences: { type: Array, required: true },
  focus: { type: String, default: '' },
})
const system = defineModel('system', { type: String, default: '' })
const mapRef = ref(null)
const loading = ref(true)
const failed = ref(false)
async function load() {
  loading.value = true
  failed.value = !(await loadStarMap(props.fetcher))
  loading.value = false
}
onMounted(load)

const markers = computed(() => mineralMarkers(props.occurrences))
/** 有產地的星系，照底圖的順序 */
const systems = computed(() => {
  const has = new Set(markers.value.map(m => m.system_key))
  const keys = Object.keys(starMapBase.value)
  return has.size ? keys.filter(k => has.has(k)) : keys
})
// 小行星帶有好幾個代表點，按鈕只列第一個
const shown = computed(() => markers.value.filter(m => m.system_key === system.value && !m.key.includes('#')))
const unplaced = computed(() => [...new Map(props.occurrences.filter(o => !o.points?.length && o.system_key === system.value)
  .map(o => [placeKey(o), o])).values()])
</script>
