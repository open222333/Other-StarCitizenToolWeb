// 小工具的選船篩選（航線規劃、合約分配、貨艙網格、配裝模擬）：條件跟「資料庫 › 艦船」一樣——
// 類型、尺寸、廠商、角色、價格（美金／遊戲幣／租用）、貨物量，再加「只看我的機庫」。
// 介面是 components/ShipSearchFilter.vue。
//
// 各工具的船清單來源不同（量子航行資料、貨物網格、配裝），類型／尺寸／廠商／角色／價格都從載具主檔
// （GET /item/vehicles/brief，整份只載一次）對過來：先比 uuid（貨物網格比 vehicle_uuids），再比 class_name、名稱。
// 對不到載具主檔的船：工具有給自己的資料（info：{vehicle_type, size_class, manufacturer_code, manufacturer_name,
// role, role_zh}，例如配裝模擬）就用它；都沒有時只有「貨物量」和「只看我的機庫」會套用，其他條件有設時就不列。
// 貨物量用工具自己的數字（cargo 參數）；沒給才用載具主檔的貨艙。
import { reactive, ref, watch } from 'vue'
import { getJson } from '@/utils/getJson'
import { inRange, rangeActive } from '@/utils/rangeScale'
import { PRICE_CURRENCIES, emptyVehicleRange } from '@/utils/uexCommodity'
import { groupRoleOptions, manufacturerLabel, vehicleRoleLabel, vehicleSizeLabel, vehicleTypeLabel } from '@/utils/vehicle'

const vehicles = ref([])
let byId = new Map()
let byClass = new Map()
let byName = new Map()
let pending = null

/** 載入載具主檔精簡資料（整個網站共用一份，只載一次；失敗下次再試） */
export function loadVehicleBrief(fetcher) {
  if (vehicles.value.length || pending) return pending
  pending = getJson(fetcher, '/item/vehicles/brief').then((r) => {
    if (r.ok) {
      const rows = r.data || []
      byId = new Map(rows.map(v => [v.id, v]))
      byClass = new Map(rows.filter(v => v.class_name).map(v => [v.class_name.toLowerCase(), v]))
      byName = new Map(rows.filter(v => v.name).map(v => [v.name.toLowerCase(), v]))
      vehicles.value = rows
    }
    pending = null
  })
  return pending
}

/** 工具的船 → 載具主檔那一筆（對不到回 null）。讀 vehicles 讓 computed 在載入後重算 */
export function vehicleOf(ship) {
  if (!ship || !vehicles.value.length) return null
  if (ship.id && byId.has(ship.id)) return byId.get(ship.id)
  for (const u of ship.vehicle_uuids || []) if (byId.has(u)) return byId.get(u)
  const cls = (ship.class_name || '').toLowerCase()
  if (cls && byClass.has(cls)) return byClass.get(cls)
  const name = (ship.name || '').toLowerCase()
  return (name && byName.get(name)) || null
}

/** 空的條件；minScu＝貨物量預設下限（航線、合約、貨艙網格預設 1，只列有貨艙的船） */
export function emptyShipSearch({ minScu = '' } = {}) {
  const r = emptyVehicleRange()
  return { types: [], sizes: [], mfrs: [], roles: [], priceOn: r.priceOn, price: r.price,
    scu: { min: minScu, max: '' }, fleetOnly: false }
}

/** 記在這台瀏覽器的篩選條件（每個工具一個 key）；legacy＝把舊格式轉成新格式 */
export function useShipSearch(storageKey, defaults = {}, legacy = null) {
  let saved = null
  try {
    saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
  } catch { saved = null }
  if (!saved && legacy) saved = legacy()
  const base = emptyShipSearch(defaults)
  const state = reactive({ ...base, ...(saved && typeof saved === 'object' ? pick(saved, base) : {}) })
  watch(state, () => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(state))
    } catch { /* 存不了就算了 */ }
  }, { deep: true })
  return state
}

function pick(saved, base) {
  const out = {}
  for (const k of Object.keys(base)) {
    if (!(k in saved)) continue
    const v = saved[k]
    if (Array.isArray(base[k]) ? Array.isArray(v) : typeof v === typeof base[k]) out[k] = v
  }
  if (out.price) out.price = { ...base.price, ...out.price }
  return out
}

/** 把條件換回預設值（清除條件） */
export function resetShipSearch(state, defaults = {}) {
  Object.assign(state, emptyShipSearch(defaults))
}

/** 跟預設值不一樣的條件數（篩選面板的數字、要不要顯示「清除條件」） */
export function shipSearchCount(state, defaults = {}) {
  const base = emptyShipSearch(defaults)
  let n = state.types.length + state.sizes.length + state.mfrs.length + state.roles.length
  n += (state.priceOn || []).filter(k => rangeActive(state.price?.[k])).length
  if (String(state.scu?.min ?? '') !== String(base.scu.min) || String(state.scu?.max ?? '') !== '') n += 1
  if (state.fleetOnly) n += 1
  return n
}

/**
 * 這艘船符不符合條件。
 * cargo：工具自己的貨艙 SCU（沒給用載具主檔的）；inFleet：是不是我的機庫的船；applyFleet＝false 不套「只看我的機庫」
 */
export function shipSearchPasses(ship, state, { cargo, inFleet = false, applyFleet = true, info = null } = {}) {
  if (applyFleet && state.fleetOnly && !inFleet) return false
  const v = vehicleOf(ship) || info
  const scu = cargo ?? v?.cargo_capacity_scu ?? 0
  if (!inRange(Number(scu) || 0, state.scu)) return false
  const needsVehicle = state.types.length || state.sizes.length || state.mfrs.length || state.roles.length
    || (state.priceOn || []).some(k => rangeActive(state.price?.[k]))
  if (!needsVehicle) return true
  if (!v) return false
  if (state.types.length && !state.types.includes(v.vehicle_type)) return false
  if (state.sizes.length && !state.sizes.includes(v.size_class == null ? '' : String(v.size_class))) return false
  if (state.mfrs.length && !state.mfrs.includes(v.manufacturer_code)) return false
  if (state.roles.length && !state.roles.includes(v.role)) return false
  const priceOf = { usd: v.msrp || null, auec: v.buy_min || null, rent: v.rent_min || null }
  for (const k of state.priceOn || []) if (!inRange(priceOf[k], state.price?.[k])) return false
  return true
}

const TYPE_ORDER = ['ship', 'ground', 'gravlev']

/** 篩選選項：只列這個工具的船對得到的值（類型、尺寸、廠商、角色）；infoOf 同 shipSearchPasses 的 info */
export function shipSearchOptions(ships, infoOf = null) {
  const types = new Map(); const sizes = new Map(); const mfrs = new Map(); const roles = new Map()
  for (const s of ships || []) {
    const v = vehicleOf(s) || (infoOf ? infoOf(s) : null)
    if (!v) continue
    if (v.vehicle_type) types.set(v.vehicle_type, vehicleTypeLabel(v.vehicle_type))
    if (v.size_class != null) sizes.set(String(v.size_class), vehicleSizeLabel(v.size_class))
    if (v.manufacturer_code) mfrs.set(v.manufacturer_code, manufacturerLabel(v.manufacturer_name, v.manufacturer_code))
    if (v.role) roles.set(v.role, vehicleRoleLabel(v.role, v.role_zh))
  }
  const list = m => [...m].map(([value, label]) => ({ value, label }))
  return {
    types: list(types).sort((a, b) => TYPE_ORDER.indexOf(a.value) - TYPE_ORDER.indexOf(b.value)),
    sizes: list(sizes).sort((a, b) => Number(a.value) - Number(b.value)),
    mfrs: list(mfrs).sort((a, b) => a.label.localeCompare(b.label, 'zh-Hant')),
    roles: groupRoleOptions(list(roles)),
  }
}

export const SHIP_PRICE_OPTIONS = PRICE_CURRENCIES.map(c => ({ value: c.key, label: c.label }))
