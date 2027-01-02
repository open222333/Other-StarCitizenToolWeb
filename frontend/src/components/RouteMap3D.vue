<!--
  航線結果的 3D 星圖：把一個方案（POST /starmap/nav/route 的 plan）轉成通用星圖（StarMap3D.vue）的標記與線——
  站點（編號跟航段表一樣，0＝起點；要補燃料的換成警示色、有外部貨運的有徽章）、量子航段、經過的 OM 點與跳躍點；
  「直達距離」從起點拉線。下面一排站點按鈕，點了飛過去。
-->
<template>
  <div>
    <StarMap3D ref="mapRef" v-model:system="system" :map="map" :systems="systems" :markers="markers" :segments="segments"
      :waypoints="waypoints" origin="s0" />
    <div class="d-flex flex-wrap gap-1 mt-2">
      <button v-for="m in markers.filter(x => x.system_key === system)" :key="m.key" type="button" class="sf-chip route-stop"
        :class="m.warn ? 'sf-chip--warn' : 'sf-chip--accent'" @click="mapRef?.flyToMarker(m.key)">
        {{ m.badge }} {{ m.label }}<i v-if="m.warn" class="bi bi-fuel-pump ms-1"></i>
        <i v-if="m.dock" class="bi bi-box-seam ms-1" title="外部貨運" aria-label="外部貨運"></i>
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import StarMap3D from '@/components/StarMap3D.vue'
import { zhEnLabel } from '@/utils/navFormat'
import { placeMarker } from '@/utils/starMap'

const props = defineProps({
  plan: { type: Object, required: true },       // 一個方案（start, legs[].steps[], refuel_stops）
  map: { type: Object, default: () => ({}) },   // {system_key: {name, name_zh, bodies}}
})
const mapRef = ref(null)
const system = ref('')

const legs = computed(() => props.plan.legs || [])
const steps = computed(() => legs.value.flatMap(l => l.steps || []))
/** 這個方案經過的星系（依序） */
const systems = computed(() => [...new Set([props.plan.start?.system_key,
  ...legs.value.flatMap(l => [...(l.steps || []).flatMap(s => [s.from?.system_key, s.to?.system_key]), l.to?.system_key])].filter(Boolean))])

const markers = computed(() => {
  const refuel = new Set(props.plan.refuel_stops || [])
  return [props.plan.start, ...legs.value.map(l => l.to)].flatMap((n, i) => {
    if (!n?.p) return []
    const m = placeMarker(n)
    return [{ ...m, key: `s${i}`, badge: String(i), title: `${i} ${zhEnLabel(n)}`, warn: refuel.has(i), dock: !!n.loading_dock,
      sub: [m.sub, n.loading_dock ? '有外部貨運' : '無外部貨運', refuel.has(i) ? '需補充燃料' : ''].filter(Boolean).join(' · ') }]
  })
})
const segments = computed(() => steps.value
  .filter(s => s.kind === 'qt' && s.from?.p && s.to?.p && s.from.system_key === s.to.system_key)
  .map(s => ({ system_key: s.from.system_key, a: s.from.p, b: s.to.p })))
/** 航線中途經過的 OM 點、跳躍點（不是站點的） */
const waypoints = computed(() => {
  const found = new Map()
  for (const n of steps.value.flatMap(s => [s.from, s.to])) {
    if (n?.p && !found.has(n.id) && (n.synthetic || n.jump || n.type === 'JumpPoint')) {
      found.set(n.id, { id: n.id, p: n.p, system_key: n.system_key, kind: n.synthetic ? 'om' : 'jump', node: n })
    }
  }
  return [...found.values()]
})
</script>

<style scoped>
.route-stop { cursor: pointer; border: 0; user-select: none; }
</style>
