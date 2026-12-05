// 資料庫 › 艦船的「加入比較」：最多 COMPARE_MAX 艘，全站共用、記在這台瀏覽器（重新整理後還在）。
// 存的是列表那一筆的顯示欄位快照（名稱、圖、廠商、價格…）；解包數值在比較視窗打開時才查（ShipCompareModal）。
import { computed, ref } from 'vue'
import { persistState, readStored } from '@/composables/useStoredState'

export const COMPARE_MAX = 4
const KEY = 'sc_ship_compare_v1'
const FIELDS = ['_id', 'name', 'name_zh', 'image', 'manufacturer_name', 'manufacturer_code', 'role', 'role_zh',
  'vehicle_type', 'size_class', 'crew_min', 'crew_max', 'cargo_capacity_scu', 'mass_hull', 'msrp', 'uex_price', 'system_note']

const saved = readStored(KEY, {})
const ships = ref(Array.isArray(saved.ships) ? saved.ships.filter(s => s && s._id).slice(0, COMPARE_MAX) : [])
let watching = false

const pick = v => Object.fromEntries(FIELDS.filter(k => v[k] !== undefined).map(k => [k, v[k]]))

export function useShipCompare() {
  if (!watching) {
    watching = true
    persistState(KEY, () => ({ ships: ships.value }))
  }
  const ids = computed(() => new Set(ships.value.map(s => s._id)))
  const has = id => ids.value.has(id)
  const full = computed(() => ships.value.length >= COMPARE_MAX)
  /** 加入或移除；滿了回 false（呼叫端用 toast 提示） */
  function toggle(v) {
    if (has(v._id)) {
      ships.value = ships.value.filter(s => s._id !== v._id)
      return true
    }
    if (full.value) return false
    ships.value = [...ships.value, pick(v)]
    return true
  }
  const remove = id => { ships.value = ships.value.filter(s => s._id !== id) }
  const clear = () => { ships.value = [] }
  return { ships, has, full, toggle, remove, clear }
}
