// 購買地點列表的勾選（UexPriceList、MineralBuyPanel、CommodityBuyFinder 共用），勾好的交給 components/PlaceExportBar.vue 匯出。
// pickable：() => [{ key, picks: [{ terminal, name, price }] }]（可以勾的列；一列可以有好幾樣東西）
import { computed, ref } from 'vue'

export function usePlacePicks(pickable) {
  const keys = ref(new Set())
  const rows = computed(pickable)
  const chosen = computed(() => rows.value.filter(r => keys.value.has(r.key)))
  return {
    picks: computed(() => chosen.value.flatMap(r => r.picks)),
    count: computed(() => chosen.value.length),
    total: computed(() => rows.value.length),
    has: key => keys.value.has(key),
    toggle(key) {
      const next = new Set(keys.value)
      if (!next.delete(key)) next.add(key)
      keys.value = next
    },
    all: () => { keys.value = new Set(rows.value.map(r => r.key)) },
    clear: () => { keys.value = new Set() },
  }
}
