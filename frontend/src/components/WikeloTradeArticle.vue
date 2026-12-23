<!--
  一筆維克洛交易的區塊：標題（中文＋英文）＋ WikeloTradePanel（需要的物品、獎勵、前置條件）。
  物品／藍圖／艦船的「維克洛」視窗（WikeloButton.vue）與面板裡「跟維克洛換」的視窗（WikeloTradePanel.vue）共用（Q3）。
-->
<template>
  <article class="wta-trade">
    <h5 class="wta-title">{{ trade.title_zh || trade.title }}<span v-if="trade.title_zh" class="sf-name__en">{{ trade.title }}</span></h5>
    <WikeloTradePanel :trade="trade" :fetcher="fetcher" :inventory="inventory" :highlight="highlight" />
  </article>
</template>

<script setup>
import { defineAsyncComponent } from 'vue'

// 面板裡又會用到這個元件（跟維克洛換 → 一層層點下去）：非同步載入，避免兩個檔案互相 import
const WikeloTradePanel = defineAsyncComponent(() => import('@/components/WikeloTradePanel.vue'))

defineProps({
  trade: { type: Object, required: true },
  fetcher: { type: Function, default: undefined },
  inventory: { type: Array, default: null },
  highlight: { type: Array, default: () => [] },
})
</script>

<style scoped>
.wta-trade { padding: .75rem; border: 1px solid var(--sf-border); border-radius: .5rem; background: var(--sf-inset); }
.wta-trade + .wta-trade { margin-top: .75rem; }
.wta-title { margin: 0 0 .6rem; font-size: var(--sf-fs-md); font-weight: 700; color: var(--sf-text-strong); }
.wta-title .sf-name__en { display: block; font-size: var(--sf-fs-sm); font-weight: 400; }
</style>
