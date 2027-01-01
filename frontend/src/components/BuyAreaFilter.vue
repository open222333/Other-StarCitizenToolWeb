<!--
  「購買星系／購買行星／購買地點」三欄＋「只有這裡買得到」開關（有選地點才出現；物品、艦船的玩家頁與後台列表共用）。
  v-model 是一個條件 { systems, planets, places, only }（utils/buyArea.js）；areas＝選項 [{ system, planet, place }]，中文在這裡載。
-->
<template>
  <LocationAreaFilter :areas="areas" :col-class="colClass"
    system-title="購買星系" planet-title="購買行星" location-title="購買地點"
    :systems="modelValue.systems" :planets="modelValue.planets" :locations="modelValue.places"
    @update:systems="v => set('systems', v)" @update:planets="v => set('planets', v)" @update:locations="v => set('places', v)" />
  <BuyOnlyToggle v-if="buyAreaPicked(modelValue)" :class="colClass" :model-value="!!modelValue.only" @update:model-value="v => set('only', v)" />
</template>

<script setup>
import { watch } from 'vue'
import BuyOnlyToggle from '@/components/BuyOnlyToggle.vue'
import LocationAreaFilter from '@/components/LocationAreaFilter.vue'
import { buyAreaPicked } from '@/utils/buyArea'
import { loadTranslations } from '@/utils/translations'

const props = defineProps({
  modelValue: { type: Object, required: true },
  areas:      { type: Array, default: () => [] },
  colClass:   { type: String, default: 'col-12 col-md-4' },
})
const emit = defineEmits(['update:modelValue'])

// 換星系時 LocationAreaFilter 會連著送「拿掉不合的行星、地點」，那時 props 還沒更新，要接著上一次的值改；
// 同一輪的改動合成一次送出，列表只查一次
let pending = null
function set(key, value) {
  if (!pending) {
    queueMicrotask(() => {
      const next = pending
      pending = null
      if (!buyAreaPicked(next)) next.only = false
      emit('update:modelValue', next)
    })
  }
  pending = { ...(pending || props.modelValue), [key]: value }
}

watch(() => props.areas, areas => {
  loadTranslations('location', [...new Set(areas.flatMap(a => [a.system, a.planet, a.place]).filter(Boolean))])
}, { immediate: true })
</script>
