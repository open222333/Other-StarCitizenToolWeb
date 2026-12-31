<!-- 「關注」按鈕：kind＝mission（任務）／blueprint（藍圖）；其他屬性見 SavedListButton.vue -->
<template><SavedListButton :list="follows" /></template>

<script setup>
import SavedListButton from '@/components/SavedListButton.vue'
import { follows } from '@/utils/myFollows'
</script>
