<!--
  搜尋卡的「我的清單」一欄：「只看願望清單」「只看關注」（沒登入整欄不顯示）。沒綁的那一個不列：
    <SavedOnlyFilter v-model:wish="wishOnly" v-model:follow="followOnly" class="col-12 col-md-4" />
  搜尋卡已經有「條件」按鈕列的，直接把 SavedOnlyToggle 放進那一列。狀態用 composables/useSavedOnly.js。
-->
<template>
  <div v-if="auth.isLoggedIn">
    <span class="form-label small fw-semibold mb-1 d-block">我的清單</span>
    <div class="sf-pills sf-pills--field">
      <SavedOnlyToggle v-if="wish !== null" :list="wishlist" :model-value="wish" @update:model-value="v => $emit('update:wish', v)" />
      <SavedOnlyToggle v-if="follow !== null" :list="follows" :model-value="follow" @update:model-value="v => $emit('update:follow', v)" />
    </div>
  </div>
</template>

<script setup>
import SavedOnlyToggle from '@/components/SavedOnlyToggle.vue'
import { usePlayerAuthStore } from '@/stores/playerAuth'
import { follows } from '@/utils/myFollows'
import { wishlist } from '@/utils/myWishlist'

defineProps({
  wish: { type: Boolean, default: null },
  follow: { type: Boolean, default: null },
})
defineEmits(['update:wish', 'update:follow'])
const auth = usePlayerAuthStore()
</script>
