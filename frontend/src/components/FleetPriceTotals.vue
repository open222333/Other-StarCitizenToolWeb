<!--
  艦隊依標籤分開的總價（艦長室 › 艦隊：整個艦隊／符合篩選的、勾選的幾款）。
  items 來自 useMyFleet 的 fleetPriceTotals(rows)：[{key, label, ships, text, missing, note}]。
-->
<template>
  <span v-if="items.length" class="fpt">
    <span v-for="it in items" :key="it.key" class="fpt__item" :title="it.note || undefined">
      <span v-if="it.key !== 'none'" class="sf-chip sf-tag mb-0" :style="tagStyle(it.label)">{{ it.label }}</span>
      <span v-else class="sf-chip mb-0">{{ it.label }}</span>
      <span class="fpt__val">{{ it.ships }} 艘<template v-if="it.text"> · <b>{{ it.text }}</b></template></span>
      <span v-if="it.missing" class="fpt__miss">（{{ it.missing }}）</span>
    </span>
  </span>
</template>

<script setup>
import { tagStyle } from '@/utils/tagColor'

defineProps({
  items: { type: Array, default: () => [] },
})
</script>

<style scoped>
.fpt { display: inline-flex; flex-wrap: wrap; align-items: center; gap: .35rem .9rem; }
.fpt__item { display: inline-flex; align-items: center; gap: .35rem; white-space: nowrap; }
.fpt__val b { font-weight: 600; }
.fpt__miss { color: var(--sf-text-muted); font-size: var(--sf-fs-sm); }
</style>
