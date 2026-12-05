<!--
  列表顯示方式切換（待辦 Y6）：資料列／卡片。v-model＝'rows' | 'cards'。
  艦船相關列表共用，選擇記在這台瀏覽器（composables/useShipView.js，全站共用一個設定）。
-->
<template>
  <div class="btn-group view-toggle" role="group" aria-label="顯示方式">
    <button v-for="o in OPTIONS" :key="o.value" type="button" class="btn btn-sm"
      :class="modelValue === o.value ? 'btn-primary' : 'btn-secondary'" :aria-pressed="modelValue === o.value ? 'true' : 'false'"
      @click="emit('update:modelValue', o.value)">
      <i class="bi me-1" :class="o.icon" aria-hidden="true"></i>{{ o.label }}</button>
  </div>
</template>

<script setup>
defineProps({ modelValue: { type: String, default: 'rows' } })
const emit = defineEmits(['update:modelValue'])
const OPTIONS = [
  { value: 'rows', label: '資料列', icon: 'bi-list-ul' },
  { value: 'cards', label: '卡片', icon: 'bi-grid-3x3-gap' },
]
</script>

<style scoped>
.view-toggle .btn { min-height: 44px; }
</style>
