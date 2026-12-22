// 航線規劃「我的路線」：存在這台瀏覽器（localStorage，不用登入；換裝置就沒有）。
// 每筆 { id, name, saved_at（ISO）, data（RoutePlanner.vue 的 routeSnapshot()）}，最多 MAX_SAVED 筆，最新的在前。
import { ref } from 'vue'

export const SAVED_ROUTES_KEY = 'sc_route_saved_v1'
export const MAX_SAVED = 50
export const NAME_MAX = 60

function read() {
  try {
    const v = JSON.parse(localStorage.getItem(SAVED_ROUTES_KEY) || '[]')
    return Array.isArray(v) ? v.filter(r => r && typeof r === 'object' && r.id && r.data) : []
  } catch {
    return []
  }
}

/** 全頁共用一份（多個分頁同時開時，以最後寫入的為準） */
export const savedRoutes = ref(read())

function write(list) {
  savedRoutes.value = list
  try {
    localStorage.setItem(SAVED_ROUTES_KEY, JSON.stringify(list))
    return true
  } catch {
    return false
  }
}

const newId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`
const cleanName = name => String(name || '').trim().slice(0, NAME_MAX)

export const findByName = name => savedRoutes.value.find(r => r.name === cleanName(name)) || null

/** 儲存（同名的覆蓋）；回傳 { ok, overwritten, full } */
export function saveRoute(name, data) {
  const n = cleanName(name)
  if (!n) return { ok: false }
  const old = findByName(n)
  const rest = savedRoutes.value.filter(r => r !== old)
  if (!old && rest.length >= MAX_SAVED) return { ok: false, full: true }
  const row = { id: old?.id || newId(), name: n, saved_at: new Date().toISOString(), data: JSON.parse(JSON.stringify(data)) }
  return { ok: write([row, ...rest]), overwritten: !!old }
}

/** 用目前的表單覆蓋某一筆 */
export function overwriteRoute(id, data) {
  const old = savedRoutes.value.find(r => r.id === id)
  if (!old) return false
  const row = { ...old, saved_at: new Date().toISOString(), data: JSON.parse(JSON.stringify(data)) }
  return write([row, ...savedRoutes.value.filter(r => r.id !== id)])
}

/** 改名；名稱空白或跟別筆重複回 false */
export function renameRoute(id, name) {
  const n = cleanName(name)
  if (!n || savedRoutes.value.some(r => r.id !== id && r.name === n)) return false
  return write(savedRoutes.value.map(r => (r.id === id ? { ...r, name: n } : r)))
}

export function removeRoute(id) {
  return write(savedRoutes.value.filter(r => r.id !== id))
}
