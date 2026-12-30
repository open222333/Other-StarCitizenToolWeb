import { typeMatches } from '@/utils/typeFilter'
import { computed, reactive, ref, watch } from 'vue'
import { matchArea } from '@/utils/locationArea'
import { useTableSort } from '@/composables/useTableSort'

/**
 * $p：用到的 MyPlayerView 其他狀態（getter，取用時才讀）：playerAuth、locLabel、historyOpen、loadHistory
 */
export function useMyInventory($p) {
  const stockFilter   = reactive({ q: '', types: [], systems: [], planets: [], locations: [], buyable: false, dismantlable: false, dismantle: [] })

  // 拆解材料：拆解後會回收所選材料的物品 {物品 uuid: [符合的拆解回收]}（後端從藍圖的拆解回收反查）。
  // 物品庫存、庫存紀錄在前端篩，物品資料把條件帶去後端
  const dismantleMap = ref({})
  let dismantleSeq = 0
  watch(() => [...stockFilter.dismantle], async (names) => {
    const mine = ++dismantleSeq
    if (!names.length) { dismantleMap.value = {}; return }
    const qs = names.map(n => `material=${encodeURIComponent(n)}`).join('&')
    const res = await $p.playerAuth.playerFetch(`/blueprint/master/dismantle-items?${qs}`)
    const data = res?.ok ? await res.json().catch(() => null) : null
    if (mine === dismantleSeq) dismantleMap.value = data?.success ? (data.data || {}) : {}
  })

  function applyFilter(rows, f) {
    const q = f.q.trim().toLowerCase()
    return rows.filter(r =>
      (!q || [r.item_name, r.item_name_zh].some(t => (t || '').toLowerCase().includes(q)))
      && typeMatches(f.types, r.item_type, r.item_sub_type)
      && (!f.dismantle?.length || !!dismantleMap.value[r.item_id])
      && matchArea(r.location, f))
  }

  // ── 我的個人庫 ────────────────────────────────────────────────
  const myInventory      = ref([])
  const loadingInventory = ref(false)
  const filteredInventory = computed(() => applyFilter(myInventory.value, stockFilter))
  const itemNameOf = r => r.item_name_zh || r.item_name
  const inventorySort = useTableSort(filteredInventory, { accessors: {
    item: itemNameOf, location: r => $p.locLabel(r.location) + (r.container ? ` / ${r.container}` : ''),
  } })

  async function loadMyInventory() {
    loadingInventory.value = true
    const res = await $p.playerAuth.playerFetch('/player/inventory')
    loadingInventory.value = false
    if (!res) return
    const data = await res.json().catch(() => null)
    if (res.ok && data?.success) myInventory.value = data.data || []
  }

  // ── 庫存紀錄（增加／減少歷史） ────────────────────────────────
  const history        = ref([])
  const loadingHistory  = ref(false)
  const historyLoaded   = ref(false)   // 載過一次就不在切分頁時重抓（loadForTab）
  const filteredHistory = computed(() => applyFilter(history.value, stockFilter))
  const historySort = useTableSort(filteredHistory, { accessors: {
    ts: r => new Date(r.ts).getTime(), action: r => (r.delta > 0 ? 1 : 0), item: itemNameOf,
    location: r => $p.locLabel(r.location) + (r.container ? ` / ${r.container}` : ''),
  } })
  // 共用篩選的選項涵蓋兩份清單；紀錄區塊收起時只顯示庫存的筆數
  const warehouseFilterRows = computed(() => [...myInventory.value, ...history.value])
  const warehouseFilterCounts = computed(() => [
    { label: '物品庫存', matched: filteredInventory.value.length, total: myInventory.value.length },
    ...($p.historyOpen.value
      ? [{ label: '庫存紀錄', matched: filteredHistory.value.length, total: history.value.length }]
      : []),
  ])

  // 倉庫工具列的「重新整理」：庫存一定重抓，紀錄有展開才一起重抓
  function refreshWarehouse() {
    loadMyInventory()
    if ($p.historyOpen.value) $p.loadHistory()
  }

  return {
    stockFilter,
    dismantleMap,
    dismantleSeq,
    applyFilter,
    myInventory,
    loadingInventory,
    filteredInventory,
    itemNameOf,
    inventorySort,
    loadMyInventory,
    history,
    loadingHistory,
    historyLoaded,
    filteredHistory,
    historySort,
    warehouseFilterRows,
    warehouseFilterCounts,
    refreshWarehouse,
  }
}
