<!--
  艦船卡片（待辦 Y6／AA4）：船圖＋船名（中文＋英文）＋廠商／角色／尺寸／貨艙＋價格（美金、遊戲幣、租用）＋按鈕。
  資料庫 › 艦船、艦長室 › 我的艦隊、資料庫 › 船價的「卡片」顯示共用（外層用 VehicleCardGrid 排版）。
  slot：badges（船名後面的膠囊）、overlay（圖上左上角，例如勾選框）、extra（價格下面的補充）、actions（按鈕列）。
  prices：要列的價格 [{ label, text }]；不給就用載具的 msrp／uex_price。
-->
<template>
  <article class="vc-card scifi-card" :class="{ 'is-dim': dim }">
    <div class="vc-card__img">
      <ShipImage :image="vehicle.image" size="thumb" :alt="vehicle.name_zh || vehicle.name" class="ship-img--card" />
      <slot name="overlay" />
    </div>
    <div class="vc-card__body">
      <div class="sf-name">
        <span class="fw-semibold">{{ vehicle.name_zh || vehicle.name }}</span>
        <span v-if="vehicle.system_note" class="sf-tree-chip ms-1" title="系統說明：同名變體的區別">{{ vehicle.system_note }}</span>
        <slot name="badges" />
        <span v-if="vehicle.name_zh && vehicle.name_zh !== vehicle.name" class="sf-name__en">{{ vehicle.name }}</span>
      </div>
      <div class="vc-card__meta">
        <MfrTag v-if="vehicle.manufacturer_name || vehicle.manufacturer" :name="vehicle.manufacturer_name || vehicle.manufacturer" :code="vehicle.manufacturer_code" />
        <span v-if="shown(vehicleRoleLabel(vehicle.role, vehicle.role_zh))">{{ vehicleRoleLabel(vehicle.role, vehicle.role_zh) }}</span>
        <span v-if="shown(vehicleSizeLabel(vehicle.size_class))">{{ vehicleSizeLabel(vehicle.size_class) }}</span>
        <span v-if="vehicle.cargo_capacity_scu">{{ fmtNum(vehicle.cargo_capacity_scu) }} SCU</span>
      </div>
      <dl v-if="priceRows.length" class="vc-card__prices">
        <div v-for="p in priceRows" :key="p.label"><dt>{{ p.label }}</dt><dd>{{ p.text }}</dd></div>
        <!-- 遊戲幣價格在哪裡買：一格放不下，自己一整列 -->
        <div v-if="!prices && vehicle.uex_price?.buy_at" class="vc-card__place"><dt>遊戲幣購買地點</dt><dd><BuyPlace :at="vehicle.uex_price.buy_at" :cheaper="vehicle.uex_price.cheaper" /></dd></div>
      </dl>
      <slot name="extra" />
    </div>
    <div v-if="$slots.actions" class="vc-card__actions"><slot name="actions" /></div>
  </article>
</template>

<script setup>
import BuyPlace from '@/components/BuyPlace.vue'
import { computed } from 'vue'
import MfrTag from '@/components/MfrTag.vue'
import ShipImage from '@/components/ShipImage.vue'
import { fmtNum } from '@/utils/navFormat'
import { fmtAuec, fmtUsd } from '@/utils/uexCommodity'
import { vehicleRoleLabel, vehicleSizeLabel } from '@/utils/vehicle'

const props = defineProps({
  vehicle: { type: Object, required: true },
  prices: { type: Array, default: null },
  /** 淡一點（例如已登記） */
  dim: { type: Boolean, default: false },
})
// 沒有值的欄位（空字串或「—」）不列
const shown = v => !!v && v !== '—'
const priceRows = computed(() => props.prices || [
  { label: '美金', text: fmtUsd(props.vehicle.msrp) },
  { label: '遊戲幣', text: fmtAuec(props.vehicle.uex_price?.buy_min) },
  { label: '租用', text: fmtAuec(props.vehicle.uex_price?.rent_min) },
])
</script>

<style scoped>
.vc-card { display: flex; flex-direction: column; min-width: 0; padding: .6rem; border-radius: .5rem; }
.vc-card.is-dim .vc-card__img, .vc-card.is-dim .vc-card__body { opacity: .7; }
.vc-card__img { position: relative; }
.vc-card__body { flex: 1 1 auto; margin-top: .5rem; min-width: 0; overflow-wrap: anywhere; }
.vc-card__meta { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .75rem; margin-top: .35rem;
  font-size: var(--sf-fs-sm); color: var(--sf-text-muted); }
.vc-card__prices { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .25rem; margin: .5rem 0 0; }
.vc-card__place { grid-column: 1 / -1; }
.vc-card__prices dt { font-weight: 400; font-size: var(--sf-fs-xs); color: var(--sf-text-muted); }
.vc-card__prices dd { margin: 0; font-weight: 600; color: var(--sf-text-strong); font-size: var(--sf-fs-sm); }
.vc-card__actions { display: flex; flex-wrap: wrap; gap: .4rem; margin-top: .6rem; }
</style>
