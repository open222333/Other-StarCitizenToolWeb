<!--
  航線選船的篩選（「航線規劃」「合約分配」共用同一份設定，記在這台瀏覽器；見 utils/navBase.js 的 shipFilter）。
  條件跟「資料庫 › 艦船」一樣（components/ShipSearchFilter.vue）：類型、尺寸、廠商、角色、價格、貨物量（預設 1 SCU 以上）、
  只看我的機庫。只影響船的候選清單，已選的船不會被清掉。
-->
<template>
  <ShipSearchFilter :id="id" :filter="shipFilter" :ships="ships" :fetcher="fetcher" :defaults="SHIP_FILTER_DEFAULTS"
    show-fleet :fleet-label="fleetLabel" :fleet-count="fleetCount" :match-count="matchCount" />
</template>

<script setup>
import { computed } from 'vue'
import ShipSearchFilter from '@/components/ShipSearchFilter.vue'
import { SHIP_FILTER_DEFAULTS, shipFilter, shipPasses } from '@/utils/navBase'

const props = defineProps({
  id: { type: String, required: true },
  ships: { type: Array, default: () => [] },
  fetcher: { type: Function, required: true },
  fleetUuids: { type: Array, default: () => [] },
  fleetLabel: { type: String, default: '只看我的機庫' },
})
const fleet = computed(() => new Set(props.fleetUuids))
const fleetCount = computed(() => (props.fleetUuids.length ? props.ships.filter(s => fleet.value.has(s.id)).length : null))
const matchCount = computed(() => props.ships.filter(s => shipPasses(s, fleet.value)).length)
</script>
