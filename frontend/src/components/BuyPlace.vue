<!--
  價格下面的「這個價格在哪裡買」＋其他地方更便宜時的價格與地點：小字地點（中文（英文）），好幾個地方同價時加「等 n 處」；滑鼠移上去看完整路徑。
  at：後端 uex_price.buy_at（{ location: [星系, 行星, 地點], count }，src/models/buy_area.py 的 cheapest）；沒有就不顯示。
  cheaper：{ buy_min, buy_at }，顯示的是自己選的地點的價格、其他地方更便宜時才有。
-->
<template>
  <span v-if="at?.location?.length" class="buy-place text-muted" :title="locationPathFull(at.location)">
    <i class="bi bi-geo-alt me-1" aria-hidden="true"></i>{{ buyAtLabel(at) }}
  </span>
  <span v-if="cheaper?.buy_min" class="buy-place buy-place--cheaper" :title="locationPathFull(cheaper.buy_at?.location)">
    更低 {{ auecWithPlace(cheaper) }}
  </span>
</template>

<script setup>
import { watch } from 'vue'
import { auecWithPlace, buyAtLabel, loadLocationZh, locationPathFull } from '@/utils/uexCommodity'
import { queueNames } from '@/utils/queueNames'

const props = defineProps({
  at: { type: Object, default: null },
  cheaper: { type: Object, default: null },
})
watch(() => [...(props.at?.location || []), ...(props.cheaper?.buy_at?.location || [])], names => queueNames(loadLocationZh, names), { immediate: true })
</script>

<style scoped>
.buy-place { display: block; white-space: normal; font-weight: 400; font-size: var(--sf-fs-xs); }
.buy-place--cheaper { color: var(--sf-accent-2-text, var(--bs-success-text-emphasis)); }
</style>
