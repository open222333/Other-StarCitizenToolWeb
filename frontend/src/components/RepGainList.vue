<!--
  任務完成後的聲望異動（每筆：+/- 數字＋勢力名稱）：任務列表、任務詳細、勢力聲望、後台勢力資料庫共用。
  factionId／factionName 有給＝目前看的就是這個勢力，給它的那筆只寫數字（判斷：有 uuid 比 uuid，沒有比英文名稱）。
  admin：後台樣式（Bootstrap 的 text-success／text-danger、勢力名稱「中文（英文）」）；inline：排在同一行（後台清單）。
  勢力中文要先 loadTranslations('faction', repFactions(rows))（utils/repLabel.js）。
-->
<template>
  <component :is="inline ? 'span' : 'div'">
    <component :is="inline ? 'span' : 'div'" v-for="(r, i) in gains || []" :key="i" class="text-nowrap" :class="{ 'ms-1': inline }">
      <span class="fw-semibold" :class="Number(r.amount) < 0 ? (admin ? 'text-danger' : 'sf-bad') : (admin ? 'text-success' : 'sf-good')">{{ fmtRep(r.amount) }}</span>
      <span v-if="r.faction && !isSelf(r)" class="text-muted" :class="[admin ? 'fw-normal' : 'ms-1', small ? 'small' : '']">{{ admin ? `（${repFactionPair(r.faction)}）` : repFactionLabel(r.faction) }}</span>
    </component>
    <span v-if="!gains?.length && !inline" class="text-muted">—</span>
  </component>
</template>

<script setup>
import { fmtRep } from '@/utils/mission'
import { repFactionLabel, repFactionPair } from '@/utils/repLabel'

const props = defineProps({
  gains: { type: Array, default: () => [] },
  factionId: { type: String, default: '' },
  factionName: { type: String, default: '' },
  admin: { type: Boolean, default: false },
  inline: { type: Boolean, default: false },
  /** 勢力名稱用小字 */
  small: { type: Boolean, default: true },
})

function isSelf(r) {
  if (!props.factionId && !props.factionName) return false
  return r.faction_uuid ? r.faction_uuid === props.factionId : r.faction === props.factionName
}
</script>
