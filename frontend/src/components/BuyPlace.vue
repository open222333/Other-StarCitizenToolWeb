<!--
  價格下面的「這個價格在哪裡買」：小字地點（中文（英文）），好幾個地方同價時加「等 n 處」；滑鼠移上去看完整路徑。
  at：後端 uex_price.buy_at（{ location: [星系, 行星, 地點], count }，src/models/buy_area.py 的 cheapest）；沒有就不顯示。
-->
<template>
  <span v-if="at?.location?.length" class="buy-place text-muted" :title="locationPathFull(at.location)">
    <i class="bi bi-geo-alt me-1" aria-hidden="true"></i>{{ buyAtLabel(at) }}
  </span>
</template>

<script setup>
import { watch } from 'vue'
import { buyAtLabel, loadLocationZh, locationPathFull } from '@/utils/uexCommodity'
import { queueNames } from '@/utils/queueNames'

const props = defineProps({ at: { type: Object, default: null } })
watch(() => props.at, at => queueNames(loadLocationZh, at?.location), { immediate: true })
</script>

<style scoped>
.buy-place { display: block; white-space: normal; font-weight: 400; font-size: var(--sf-fs-xs); }
</style>
