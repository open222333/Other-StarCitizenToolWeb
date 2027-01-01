// 精煉站清單與精煉方式（UEX，同步項目「UEX 精煉」），整份只載一次。資料庫「礦物」分頁的三個看法共用
// （components/MineralHub.vue 建立，傳給 MineralDatabase 的「最佳精煉站」欄與 RefineryDatabase）。
//   stations：GET /mining/refineries（src/models/uex_refinery_yield.py 的 list_stations）
//   methods： GET /mining/refinery-methods 的方式等級 [{ name, code, yield, cost, speed }]
//   bestByBase：礦物（去掉 (Ore)／(Raw) 的小寫名稱）→ { value, places }，加成最高的精煉站
import { computed, markRaw, ref } from 'vue'
import { getJson } from '@/utils/getJson'
import { loadCommodityZh, loadLocationZh } from '@/utils/uexCommodity'

export function useRefineries(fetcher) {
  const stations = ref([])
  const methods = ref([])
  const loading = ref(false)
  const loaded = ref(false)
  const error = ref('')

  async function load() {
    if (loading.value) return
    loading.value = true
    error.value = ''
    const [s, m] = await Promise.all([getJson(fetcher, '/mining/refineries'), getJson(fetcher, '/mining/refinery-methods')])
    loading.value = false
    if (!s.ok || !m.ok) { error.value = '讀取失敗。'; return }
    stations.value = s.data || []
    methods.value = (m.data?.methods || []).map(x => ({ name: x.name, code: x.code, ...x.ratings }))
    loaded.value = true
    loadLocationZh(stations.value.flatMap(x => [x.place, ...(x.location || [])]))
    loadCommodityZh([...new Set(stations.value.flatMap(x => x.yields.map(y => y.commodity)))])
  }

  const bestByBase = computed(() => {
    const map = new Map()
    for (const s of stations.value) {
      for (const y of s.yields) {
        const b = map.get(y.base)
        if (!b || y.value > b.value) map.set(y.base, { value: y.value, places: [s.place] })
        else if (y.value === b.value) b.places.push(s.place)
      }
    }
    return map
  })

  return markRaw({ stations, methods, loading, loaded, error, load, bestByBase })
}
