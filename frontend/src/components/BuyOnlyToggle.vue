<!-- 「只有這裡買得到」開關（一格，接在購買地點三欄後面；有選地點才放）：其他地方也有賣的不列，規則見 src/models/buy_area.py 的 bought_in -->
<template>
  <div>
    <span class="form-label small fw-semibold mb-1 d-block">購買限定</span>
    <div class="sf-pills sf-pills--field">
      <SfToggle :model-value="modelValue" @update:model-value="v => $emit('update:modelValue', v)">只有這裡買得到</SfToggle>
    </div>
  </div>
</template>

<script setup>
import SfToggle from '@/components/SfToggle.vue'

defineProps({ modelValue: { type: Boolean, default: false } })
defineEmits(['update:modelValue'])
</script>
