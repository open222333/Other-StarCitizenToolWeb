<!--
  玩家頁「資料庫 › 礦物與精煉」：同一個分頁切換三種看法（唯讀，不用登入）。
    礦物（MineralDatabase.vue）：哪裡挖得到、買賣價格、最佳精煉站…
    精煉站、精煉方式（RefineryDatabase.vue）：各站的產量加成、容量、設施；方式的等級。
  看法記在網址（<urlPrefix>v）；精煉站的條件用 <urlPrefix>r_ 開頭，不跟礦物的條件混在一起。
-->
<template>
  <div>
    <SfChoice id="mhub-view" :model-value="view" :options="VIEWS" label="看法" required class="mb-2" @update:model-value="v => $emit('update:view', v)" />
    <MineralDatabase v-show="view === 'minerals'" :url-prefix="urlPrefix" :find="find" :fetcher="fetcher" :card-class="cardClass"
      :active="active && view === 'minerals'" :refineries="refineries" />
    <RefineryDatabase v-show="view !== 'minerals'" :url-prefix="`${urlPrefix}r_`" :source="refineries" :view="view" :card-class="cardClass"
      :active="active && view !== 'minerals'" />
  </div>
</template>

<script setup>
import { watch } from 'vue'
import MineralDatabase from '@/components/MineralDatabase.vue'
import RefineryDatabase from '@/components/RefineryDatabase.vue'
import SfChoice from '@/components/SfChoice.vue'
import { useRefineries } from '@/composables/useRefineries'
import { urlStr, useUrlSync } from '@/composables/useUrlSync'

const props = defineProps({
  fetcher: { type: Function, required: true },
  active: { type: Boolean, default: true },
  cardClass: { type: String, default: 'card' },
  /** 目前的看法：minerals／stations／methods（v-model:view） */
  view: { type: String, default: 'minerals' },
  /** 站內「到礦物頁找這個」帶進來的名稱：切回「礦物」 */
  find: { type: Object, default: null },
  urlPrefix: { type: String, required: true },
})
const emit = defineEmits(['update:view'])

const VIEWS = [{ value: 'minerals', label: '礦物' }, { value: 'stations', label: '精煉站' }, { value: 'methods', label: '精煉方式' }]
const refineries = useRefineries(props.fetcher)
watch(() => props.active, (on) => { if (on && !refineries.loaded.value) refineries.load() }, { immediate: true })

useUrlSync(props.urlPrefix, {
  active: () => props.active,
  read(q) { if (!props.find?.q && VIEWS.some(v => v.value === urlStr(q.v))) emit('update:view', urlStr(q.v)) },
  write: () => ({ v: props.view === 'minerals' ? '' : props.view }),
})
watch(() => props.find, (v) => { if (v?.q) emit('update:view', 'minerals') })
</script>
