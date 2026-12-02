<!--
  廠商名稱＋船廠代表色色點（待辦 K4；顏色見 utils/manufacturerColors.js，後台「系統設定 › 船廠代表色」可改）。
  文字：有中文顯示中文（manufacturerShort），title 是英文全名。代表色太暗（例如 DRAKE 深煤灰）時色點加淺色外框，深色底上也看得到。
  沒有對應的代表色就只顯示文字。
-->
<template>
  <span class="mfr-tag" :title="title">
    <span v-if="color" class="mfr-tag__dot" :class="{ 'mfr-tag__dot--dark': dark }" :style="{ background: color.hex }"
      aria-hidden="true"></span>{{ text }}
  </span>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { manufacturerShort } from '@/utils/vehicle'
import { hexLuminance, loadManufacturerColors, mfrColor } from '@/utils/manufacturerColors'

const props = defineProps({
  name: { type: String, default: '' },
  code: { type: String, default: '' },
})
onMounted(() => { loadManufacturerColors() })
const color = computed(() => mfrColor(props.name, props.code))
const dark = computed(() => !!color.value && hexLuminance(color.value.hex) < 0.08)
const text = computed(() => manufacturerShort(props.name, props.code))
const title = computed(() => [props.name || props.code, color.value?.label].filter(Boolean).join(' · '))
</script>

<style scoped>
.mfr-tag { display: inline-flex; align-items: center; gap: .4rem; }
.mfr-tag__dot { flex: none; width: .7rem; height: .7rem; border-radius: 50%; box-shadow: 0 0 0 1px rgba(0, 0, 0, .35); }
.mfr-tag__dot--dark { box-shadow: 0 0 0 1.5px rgba(255, 255, 255, .55); }
</style>
