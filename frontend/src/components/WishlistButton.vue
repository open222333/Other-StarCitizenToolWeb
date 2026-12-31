<!-- 「願望清單」按鈕：kind＝item（物品、飛船組件）／vehicle（艦船）／commodity（商品、礦物：UEX 商品 id）；其他屬性見 SavedListButton.vue -->
<template><SavedListButton :list="wishlist" /></template>

<script setup>
import SavedListButton from '@/components/SavedListButton.vue'
import { wishlist } from '@/utils/myWishlist'
</script>
