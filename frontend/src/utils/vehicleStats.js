// 解包船體數值（GET /item/vehicles/<uuid>/stats）的共用讀取＋格式小工具：
// 艦船詳細（components/VehicleStatsPanel.vue）與比較視窗（components/ShipCompareModal.vue）共用同一份快取，
// 同一艘在詳細、收起再展開、比較之間只查一次；查詢中的也共用同一個請求。讀取失敗不記，下次再試。
import { getJson } from '@/utils/getJson'

const cache = new Map()     // uuid → data（null＝這艘沒有數值）
const pending = new Map()   // uuid → Promise

export const FACE_LABEL = { Quadrant: '四面護盾', Bubble: '單面護盾', FrontBack: '前後護盾' }
export const hasValue = v => v !== null && v !== undefined && v !== '' && !(typeof v === 'number' && Number.isNaN(v))

/** 已經查過就直接回（沒查過回 undefined） */
export const cachedVehicleStats = uuid => cache.get(uuid)

/** 查一艘的數值；回傳 data 或 null */
export function loadVehicleStats(fetcher, uuid) {
  if (!uuid) return Promise.resolve(null)
  if (cache.has(uuid)) return Promise.resolve(cache.get(uuid))
  if (pending.has(uuid)) return pending.get(uuid)
  const p = getJson(fetcher, `/item/vehicles/${encodeURIComponent(uuid)}/stats`).then((r) => {
    pending.delete(uuid)
    // 404（這艘沒有解包數值）記成 null；網路錯誤之類不記，下次再查
    if (r.ok || r.status === 404) cache.set(uuid, r.ok ? r.data : null)
    return r.ok ? r.data : null
  })
  pending.set(uuid, p)
  return p
}
