<!--
  艦船詳細內容（資料庫 › 艦船、登記船艦資料共用；資料列模式是列內展開，卡片模式是跳出視窗）：
  大圖（ShipImage，附版權與官方頁面）＋載員／貨艙／價格欄位＋後台說明＋解包船體數值（VehicleStatsPanel）
  ＋購買／租船地點（VehiclePriceDetail）。fields 由父層算好（[{ label, value }]）。
-->
<template>
  <div class="vdd">
    <div class="vdd-top" :class="{ 'vdd-top--img': vehicle.image }">
      <ShipImage v-if="vehicle.image" :image="vehicle.image" size="medium" :alt="vehicle.name_zh || vehicle.name" credit class="vdd-img" />
      <div class="vdd-grid">
        <div v-for="f in fields" :key="f.label" class="vdd-field">
          <span class="vdd-field__label">{{ f.label }}</span>
          <span class="vdd-field__value">{{ f.value }}</span>
        </div>
      </div>
    </div>
    <div v-if="vehicle.note" class="sf-tree-info vdd-note">{{ vehicle.note }}</div>
    <VehicleStatsPanel v-if="!vehicle.is_concept" :vehicle-uuid="vehicle._id" :fetcher="fetcher" />
    <VehiclePriceDetail v-if="!vehicle.is_concept" :vehicle-uuid="vehicle._id" :fetcher="fetcher" player :name="zhEnLabel(vehicle)" />
  </div>
</template>

<script setup>
import { zhEnLabel } from '@/utils/navFormat'
import ShipImage from '@/components/ShipImage.vue'
import VehiclePriceDetail from '@/components/VehiclePriceDetail.vue'
import VehicleStatsPanel from '@/components/VehicleStatsPanel.vue'

defineProps({
  vehicle: { type: Object, required: true },
  fields: { type: Array, default: () => [] },
  fetcher: { type: Function, required: true },
})
</script>

<style scoped>
.vdd-top { display: grid; gap: .75rem; margin-bottom: .6rem; }
@media (min-width: 992px) {
  .vdd-top--img { grid-template-columns: minmax(0, 26rem) minmax(0, 1fr); align-items: start; }
}
.vdd-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(16rem, 1fr));
  gap: .35rem .75rem; align-content: start;
}
.vdd-field { display: flex; gap: .5rem; font-size: var(--sf-fs-base); }
.vdd-field__label { color: var(--sf-text-muted); white-space: nowrap; }
.vdd-field__value { color: var(--sf-text-strong); font-weight: 600; }
.vdd-note { white-space: pre-line; }
</style>
