// 航線規劃、合約分配的設定檔（JSON 匯出／匯入，components/PlanJsonIO.vue 用）。
// 檔案格式：{ format: 'sc-tool-plan', kind: 'route'|'contracts', version: 1, exported_at, data: 表單快照 }
// 匯入也收沒有外層的表單快照（例如自己手改的檔案）；kind 不同（拿合約分配的檔案匯入航線規劃）會擋下。
// 地點、船可以只寫名稱（resolveNames 補 id），「複製範例」（planExample）就是這種寫法。
// data 的欄位不在這裡檢查：交給各自的載入函式（RoutePlanner 的 applyRoute、ContractPlanner 的 applyPlan）照預設值補齊。

import { zhEnLabel } from './navFormat.js'

export const PLAN_FORMAT = 'sc-tool-plan'
export const PLAN_KINDS = { route: '航線規劃', contracts: '合約分配' }
/** 勾選購買地點匯出的檔案（utils/buyPlaces.js）：data 只有 stops，匯入航線規劃時加進站點、不換掉表單 */
export const PLACES_KIND = 'places'
export const PLAN_FILE_MAX = 1024 * 1024 // 1 MB，正常的表單只有幾 KB

export function wrapPlan(kind, data, now = new Date()) {
  return { format: PLAN_FORMAT, kind, version: 1, exported_at: now.toISOString(), data }
}

// 檔名：route-plan-20261224-1530.json（本地時間；用英文，有些瀏覽器下載中文檔名會變成 download）
const FILE_PREFIX = { route: 'route-plan', contracts: 'contract-plan', places: 'buy-places' }
export function planFileName(kind, now = new Date()) {
  const p = n => String(n).padStart(2, '0')
  const stamp = `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}`
  return `${FILE_PREFIX[kind] || kind}-${stamp}.json`
}

const isObj = v => !!v && typeof v === 'object' && !Array.isArray(v)

// 匯入的檔案可能是手改的：null 拿掉（物件裡的 null 欄位刪掉、陣列裡的 null 去掉），
// 讓各頁的建構函式（newPlace(p = {}) 這類）照預設值補，不會讀 null.id 出錯
export function stripNulls(v) {
  if (Array.isArray(v)) return v.filter(e => e !== null && e !== undefined).map(stripNulls)
  if (!isObj(v)) return v
  const out = {}
  for (const [k, x] of Object.entries(v)) if (x !== null && x !== undefined) out[k] = stripNulls(x)
  return out
}
// 文字欄位：只收字串、數字（物件、陣列當空字串）
export const planStr = v => (typeof v === 'string' ? v : typeof v === 'number' && Number.isFinite(v) ? String(v) : '')

// 文字 → { ok: true, data, places?: true（購買地點檔，只有航線規劃收） } 或 { ok: false, error: 給玩家看的訊息 }
export function parsePlanFile(text, kind) {
  let obj
  try {
    obj = JSON.parse(String(text ?? '').replace(/^\uFEFF/, ''))
  } catch {
    return { ok: false, error: '不是有效的 JSON 檔' }
  }
  if (!isObj(obj)) return { ok: false, error: '檔案內容不是設定（要是一個 JSON 物件）' }
  if (obj.format === PLAN_FORMAT || ('kind' in obj && 'data' in obj)) {
    const places = obj.kind === PLACES_KIND
    if (places && kind !== 'route') return { ok: false, error: '這是購買地點的檔案，請到「航線規劃」匯入' }
    if (!places && obj.kind !== kind) {
      const other = PLAN_KINDS[obj.kind]
      return { ok: false, error: other ? `這是「${other}」的設定檔，請到「${other}」匯入` : '不是這個頁面的設定檔' }
    }
    if (!isObj(obj.data)) return { ok: false, error: '設定檔裡沒有表單資料' }
    return { ok: true, data: stripNulls(obj.data), ...(places ? { places } : {}) }
  }
  return { ok: true, data: stripNulls(obj) }
}

// ── 用名稱對應地點、船（手寫的設定檔、「複製範例」只填名稱，不用查 id）──
// 地點：{ text: 'Lorville' }（id 空的）→ 用英文名、中文名或「中文（英文）」找，大小寫、全半形括號不計；
// 船：shipText 有填、shipId 空的 → 同樣用名稱找。找到的補上 id、文字換成標準名稱；找不到的回報在 missing。
// 貨物（合約的 cargo、站點裝卸的 item）：對到商品就換成「中文（英文）」，對不到照原文（貨物本來就能自由填）。
export const norm = s => planStr(s).trim().toLowerCase().replace(/（/g, '(').replace(/）/g, ')').replace(/\s+/g, ' ')
const label = zhEnLabel
function nameIndex(rows) {
  const idx = new Map()
  for (const r of rows || []) {
    for (const k of [r.name, r.name_zh, label(r)]) {
      const n = norm(k)
      if (n && !idx.has(n)) idx.set(n, r)
    }
  }
  return idx
}

export function resolveNames(data, { places = [], ships = [], commodities = [] } = {}) {
  const pIdx = nameIndex(places)
  const sIdx = nameIndex(ships)
  const cIdx = nameIndex(commodities)
  // 貨物（合約的 cargo、站點裝卸的 item）可以自由填：對到商品就換成「中文（英文）」，對不到保留原文、不算 missing
  const goods = (v, key) => {
    if (typeof v[key] !== 'string' || !v[key].trim()) return
    const hit = cIdx.get(norm(v[key]))
    if (hit) v[key] = label(hit)
  }
  const missing = []
  const walk = (v) => {
    if (Array.isArray(v)) return v.forEach(walk)
    if (!isObj(v)) return
    // 地點（貨物裝卸那種 {action, item, scu} 沒有 text，不會進來）
    if (typeof v.text === 'string' && !v.id && v.text.trim()) {
      const hit = pIdx.get(norm(v.text))
      if (hit) Object.assign(v, { id: hit.id, text: label(hit) })
      else missing.push(v.text.trim())
    }
    if (typeof v.shipText === 'string' && !v.shipId && v.shipText.trim()) {
      const hit = sIdx.get(norm(v.shipText))
      if (hit) Object.assign(v, { shipId: hit.id, shipText: label(hit) })
      else missing.push(v.shipText.trim())
    }
    if ('cargo' in v && 'pickups' in v) goods(v, 'cargo')
    if ('action' in v && 'item' in v) goods(v, 'item')
    Object.values(v).forEach(walk)
  }
  walk(data)
  return { data, missing: [...new Set(missing)] }
}

// ── 範例（「複製範例」）：從目前的地點、船清單挑常見的名稱，對不到就拿清單前面的 ──
const PLACE_PICKS = ['Lorville', 'Area18', 'New Babbage', 'Orison', 'Port Tressler', 'Everus Harbor']
const SHIP_PICKS = ['Caterpillar', 'Freelancer MAX', 'C2 Hercules', 'Cutlass Black', 'Constellation Taurus']
function pickNames(rows, picks, n, fallback) {
  const out = []
  for (const want of picks) {
    const w = norm(want)
    const r = (rows || []).find(x => norm(x.name) === w) || (rows || []).find(x => norm(x.name).includes(w))
    if (r && !out.includes(r.name)) out.push(r.name)
  }
  for (const r of rows || []) if (out.length < n && r.name && !out.includes(r.name)) out.push(r.name)
  while (out.length < n) out.push(fallback[out.length % fallback.length])
  return out.slice(0, n)
}

const CARGO_PICKS = ['Gold', 'Agricium', 'Laranite', 'Titanium']
export function planExample(kind, { places = [], ships = [], commodities = [] } = {}) {
  const [a, b, c] = pickNames(places, PLACE_PICKS, 3, PLACE_PICKS)
  const [s1, s2] = pickNames(ships, SHIP_PICKS, 2, SHIP_PICKS)
  const [goods] = pickNames(commodities, CARGO_PICKS, 1, CARGO_PICKS)
  if (kind === 'route') {
    return {
      start: { text: a },
      stops: [{ text: b }, { text: c }],
      endMode: 'start',
      shipText: s1,
      startFuel: { mode: 'pct', value: null },
    }
  }
  return {
    squads: [
      { name: 'Alpha', shipText: s1, start: { text: a }, mine: true },
      { name: 'Bravo', shipText: s2, start: { text: b }, mine: false },
    ],
    contracts: [{
      name: '合約 1',
      items: [{
        cargo: goods,
        maxBox: 32,
        pickups: [{ place: { text: c }, scu: 24 }],
        dropoffs: [{ place: { text: a }, scu: 16 }, { place: { text: b }, scu: 8 }],
      }],
    }],
    commonStart: false,
    commonDrop: false,
    endMode: 'none',
    startFuel: { mode: 'pct', value: null },
  }
}
