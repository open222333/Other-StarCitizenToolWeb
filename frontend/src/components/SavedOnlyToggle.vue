<!-- 「只看願望清單」「只看關注」開關（list＝utils/myWishlist.js 的 wishlist、utils/myFollows.js 的 follows）；沒登入不顯示 -->
<template>
  <SfToggle v-if="auth.isLoggedIn" :model-value="modelValue" @update:model-value="v => $emit('update:modelValue', v)">{{ list.onlyText }}</SfToggle>
</template>

<script setup>
import SfToggle from '@/components/SfToggle.vue'
import { usePlayerAuthStore } from '@/stores/playerAuth'

defineProps({
  list: { type: Object, required: true },
  modelValue: { type: Boolean, default: false },
})
defineEmits(['update:modelValue'])
const auth = usePlayerAuthStore()
</script>
