<!--
  一種礦物／商品的買賣價格：收購（MineralSellPanel）＋購買（MineralBuyPanel）。
  資料庫「礦物」的「買賣價格」視窗、艦長室 › 關注的礦物與商品共用。
  market＝composables/useMineralMarket.js；group＝{ resource_key, resource_name, uex: { id, code, raw_id, …, label } }
  （商品不分精煉品／原礦，uex.label 給區塊標題）。
-->
<template>
  <div>
    <div class="mpp-sec">收購（售價）</div>
    <MineralSellPanel :market="market" :group="group" show-empty />
    <div class="mpp-sec mt-3">購買</div>
    <MineralBuyPanel :uex="group.uex" :fetcher="fetcher" :name="name" />
  </div>
</template>

<script setup>
import MineralBuyPanel from '@/components/MineralBuyPanel.vue'
import MineralSellPanel from '@/components/MineralSellPanel.vue'

defineProps({
  market: { type: Object, required: true },
  group: { type: Object, required: true },
  name: { type: String, default: '' },
  fetcher: { type: Function, required: true },
})
</script>

<style scoped>
.mpp-sec { font-weight: 700; font-size: var(--sf-fs-sm); color: var(--sf-accent-text, var(--sf-accent)); margin-bottom: .35rem; }
</style>
