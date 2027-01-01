// 購買地點 → 航線規劃：各價格列表勾選的地點匯出成 JSON（components/PlaceExportBar.vue），航線規劃匯入後變成站點，
// 每站帶著 offers（在那裡買什麼、多少錢），用 components/BuyPlaceCompare.vue 比價格與航程。
// 檔案是 planFile 的格式，kind＝places，data＝{ stops: [{ text, alt, system, offers: [{ name, price }] }] }。
import { norm, planStr } from './planFile.js'
import { zhEnLabel } from './navFormat.js'

const toPrice = v => (Number(v) > 0 ? Number(v) : null)

/** 手改的檔案、舊存檔都可能不完整：只留有名稱的 */
export const cleanOffers = list => (Array.isArray(list) ? list : [])
  .filter(o => o && typeof o === 'object' && planStr(o.name).trim())
  .map(o => ({ name: planStr(o.name).trim(), price: toPrice(o.price) }))

/** 合併同一個地點的：同名的以 next 為準；lowest＝true 時留便宜的（同一處好幾個終端都有賣） */
export function mergeOffers(prev, next, { lowest = false } = {}) {
  const map = new Map(cleanOffers(prev).map(o => [o.name, o]))
  for (const o of cleanOffers(next)) {
    const old = map.get(o.name)
    if (!lowest || !old || (o.price ?? Infinity) < (old.price ?? Infinity)) map.set(o.name, o)
  }
  return [...map.values()]
}

/** 勾選的 [{ terminal（後端 terminal_summary）, name, price }] → stops（同一個地點合成一站） */
export function buyStops(picks) {
  const out = new Map()
  for (const { terminal: t, name, price } of picks) {
    const path = (t?.location || []).filter(Boolean)
    const text = t?.place || path.at(-1) || t?.name || ''
    if (!text) continue
    const system = t.star_system || path[0] || ''
    const key = `${system}|${text}`
    // alt：地點名稱對不到時再試的名稱（不含星系、行星，不然會對到整顆行星）
    const alt = [...path].reverse().filter(x => ![text, system, t.planet].includes(x))
    const stop = out.get(key) || { text, ...(alt.length ? { alt } : {}), system, offers: [] }
    stop.offers = mergeOffers(stop.offers, [{ name, price }], { lowest: true })
    out.set(key, stop)
  }
  return [...out.values()]
}

/** 匯入：用名稱對到航線的地點（同名的看星系）→ { stops: [{ id, text, offers }], missing: [對不到的名稱] } */
export function resolveBuyStops(data, places) {
  const byName = new Map()
  for (const p of places || []) {
    for (const k of new Set([p.name, p.name_zh, zhEnLabel(p)].map(norm))) {
      if (k) byName.set(k, [...(byName.get(k) || []), p])
    }
  }
  const stops = [], missing = []
  for (const s of Array.isArray(data?.stops) ? data.stops : []) {
    if (!s || typeof s !== 'object') continue
    const names = [s.text, ...(Array.isArray(s.alt) ? s.alt : [])].map(norm).filter(Boolean)
    const system = norm(s.system)
    let hit = null
    for (const n of names) {
      const same = byName.get(n) || []
      hit = same.find(p => system && [p.system, p.system_zh].map(norm).includes(system)) || (system ? null : same[0]) || null
      if (hit) break
    }
    if (hit) stops.push({ id: hit.id, text: zhEnLabel(hit), offers: cleanOffers(s.offers) })
    else if (names.length) missing.push(planStr(s.text) || names[0])
  }
  return { stops, missing: [...new Set(missing)] }
}
