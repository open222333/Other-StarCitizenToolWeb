// 資料庫分頁的搜尋條件、排序、頁碼、展開的那一筆記在網址上（分享連結：貼給別人打開是同一個畫面）。
//
// 每個分頁用自己的前綴（見 DB_URL_PREFIX），不會互相干擾；切到別的分頁時 MyPlayerView 的 syncUrl
// 會把不是目前分頁的前綴拿掉（dbUrlKeysToDrop）。
//
//   useUrlSync('dm_', {
//     active: () => activePane.value === 'missions',      // 只有顯示中才寫網址
//     read: q => { msFilter.q = q.q || '' ... },           // 開場讀一次（q 的 key 已經去掉前綴）
//     write: () => ({ q: msFilter.q, scope: msFilter.scopes }),   // 目前狀態；空字串／空陣列／null 不寫
//   })
//
// 同一個分頁可以有好幾個 useUrlSync（父層的搜尋條件、列表的排序／頁碼），同一個前綴的會合在一起寫；
// 所有變動停 300ms 後一次 router.replace（不會互相蓋掉，也不會在歷史紀錄堆一堆項目）。
//
// 記住上次的條件：同時存一份在這台瀏覽器（localStorage `sc_db_last_<前綴>`，頁碼 p 與展開的那一筆 o 不存）。
// 打開分頁時網址有帶這個前綴的條件就用網址的（分享連結優先），沒有就套用上次的；網址帶 ?find=（站內「到某頁找這個」）
// 時不套用上次的。條件清掉時存的那份也跟著清掉。
// 用分享連結打開的分頁不會覆蓋自己記住的條件：只有自己在那之後手動改了條件，才開始記。
import { getCurrentInstance, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { readStored } from '@/composables/useStoredState'

/** 資料庫各分頁的網址前綴（pane → prefix） */
export const DB_URL_PREFIX = {
  data: 'di_', bpdata: 'db_', vehicles: 'dv_', shipprices: 'dp_', components: 'dc_', missions: 'dm_',
  factions: 'df_', wikelo: 'dw_', minerals: 'dn_', refineries: 'dr_', commodities: 'dk_',
}
const ALL_PREFIXES = Object.values(DB_URL_PREFIX)

/** 切分頁時要拿掉的 key：資料庫前綴的、但不是目前分頁的 */
export function dbUrlKeysToDrop(query, pane) {
  const keep = DB_URL_PREFIX[pane] || null
  return Object.keys(query).filter(k => ALL_PREFIXES.some(p => k.startsWith(p)) && (!keep || !k.startsWith(keep)))
}

const syncers = new Set()
const STORE_PREFIX = 'sc_db_last_'
/** 不記住的 key：頁碼、展開的那一筆（每次打開都停在第 3 頁或自動展開某一筆反而奇怪） */
const NOT_REMEMBERED = new Set(['p', 'o'])

function loadLast(prefix) {
  // composables/useStoredState.js 的共用讀法（AC4）
  const v = readStored(STORE_PREFIX + prefix, null)
  return v && !Array.isArray(v) ? v : null
}

/** 用分享連結（網址帶條件）打開的前綴 → 打開時的條件（JSON）；條件還一樣就不記，自己改了才記 */
const linkOpened = new Map()

function saveLast(prefix, next) {
  const out = {}
  for (const [k, v] of Object.entries(next)) {
    const key = k.slice(prefix.length)
    if (!NOT_REMEMBERED.has(key)) out[key] = v
  }
  if (linkOpened.has(prefix)) {
    const now = JSON.stringify(out)
    const base = linkOpened.get(prefix)
    if (base === null) { linkOpened.set(prefix, now); return }   // 連結打開後第一次寫網址：記下連結的條件當基準
    if (now === base) return
    linkOpened.delete(prefix)   // 自己改了條件：之後照常記
  }
  try {
    if (Object.keys(out).length) localStorage.setItem(STORE_PREFIX + prefix, JSON.stringify(out))
    else localStorage.removeItem(STORE_PREFIX + prefix)
  } catch { /* 存不了（隱私模式、空間滿）就算了 */ }
}
let timer = null
let routerRef = null
let routeRef = null

function isEmpty(v) {
  return v === undefined || v === null || v === '' || v === false || (Array.isArray(v) && !v.length)
}

function flush() {
  timer = null
  if (!routerRef || !routeRef) return
  const query = { ...routeRef.query }
  // 同一個前綴的（父層的搜尋條件＋列表的排序／頁碼）合在一起寫。
  // 只拿掉「有登記的 syncer 管、但現在是空值」的 key：還沒建立的元件（延遲載入的列表）的 key 先留著，
  // 不然父層搜尋卡先寫一次網址，分享連結裡列表的排序／頁碼就在列表讀到之前被清掉了。
  const byPrefix = new Map()
  const owned = new Map()
  for (const s of syncers) {
    if (!s.active()) continue
    const next = byPrefix.get(s.prefix) || {}
    const keys = owned.get(s.prefix) || new Set()
    for (const [k, v] of Object.entries(s.write() || {})) {
      keys.add(s.prefix + k)
      if (isEmpty(v)) continue
      next[s.prefix + k] = Array.isArray(v) ? v.map(String) : String(v === true ? 1 : v)
    }
    byPrefix.set(s.prefix, next)
    owned.set(s.prefix, keys)
  }
  let changed = false
  for (const [prefix, next] of byPrefix) {
    saveLast(prefix, next)
    const keys = owned.get(prefix)
    for (const k of Object.keys(query)) if (keys.has(k) && !(k in next)) { delete query[k]; changed = true }
    for (const [k, v] of Object.entries(next)) {
      if (JSON.stringify(query[k]) !== JSON.stringify(v)) { query[k] = v; changed = true }
    }
  }
  if (changed) routerRef.replace({ query })
}

/** 馬上把還在等的變動寫進網址（複製連結前用），等網址真的換好 */
export async function flushUrlNow() {
  if (timer) { clearTimeout(timer); flush() }
  await new Promise(r => setTimeout(r, 0))
}

function schedule() {
  clearTimeout(timer)
  timer = setTimeout(flush, 300)
}

/** 網址值 → 陣列（重複的 key 是陣列、單一的是字串） */
export const urlArr = v => (v === undefined || v === null ? [] : (Array.isArray(v) ? v : [v]).map(String).filter(Boolean))
/** 網址值 → 字串 */
export const urlStr = v => (Array.isArray(v) ? String(v[0] ?? '') : v === undefined || v === null ? '' : String(v))
/** 網址值 → 布林（'1'＝true、'0'＝false、沒有＝fallback） */
export const urlBool = (v, fallback = false) => { const s = urlStr(v); return s === '1' ? true : s === '0' ? false : fallback }
/** 預設值是 true 的開關：關掉時寫 0、開著不寫 */
export const boolOff = (v, def) => (v === def ? '' : v ? '1' : '0')
/** 範圍 { min, max } ⇄ 'min-max'（兩邊都空＝不寫） */
export const rangeOut = r => (r && (r.min !== '' || r.max !== '') ? `${r.min ?? ''}-${r.max ?? ''}` : '')
export function rangeIn(v) {
  const m = /^(\d*(?:\.\d+)?)-(\d*(?:\.\d+)?)$/.exec(urlStr(v))
  return m ? { min: m[1] === '' ? '' : Number(m[1]), max: m[2] === '' ? '' : Number(m[2]) } : { min: '', max: '' }
}

export function useUrlSync(prefix, { active, read, write }) {
  routerRef = useRouter()
  routeRef = useRoute()
  if (!prefix) return
  const own = {}
  for (const [k, v] of Object.entries(routeRef.query)) if (k.startsWith(prefix)) own[k.slice(prefix.length)] = v
  if (Object.keys(own).length) {
    if (read) read(own)
    if (!linkOpened.has(prefix)) linkOpened.set(prefix, null)
  } else if (read && !routeRef.query.find) {
    // 網址沒帶：套用上次的條件（站內「到某頁找這個」?find= 時不套用，免得蓋掉要找的東西）
    const last = loadLast(prefix)
    if (last) read(last)
  }
  const s = { prefix, active, write }
  syncers.add(s)
  const stop = watch(() => [active(), JSON.stringify(write() || {})], ([on]) => { if (on) schedule() })
  // 開場就顯示中：套用了上次的條件也要寫回網址（watch 只看之後的變動）
  if (active()) schedule()
  if (getCurrentInstance()) onBeforeUnmount(() => { stop(); syncers.delete(s) })
}

/**
 * 後端分頁列表的排序、頁碼、展開的那一筆（s／d／p／o）。
 *   const list = useListUrl(props.urlPrefix, { active: () => props.active, sort, offset, openId, limit })
 *   第一次載入用 reload(list.startOffset())；載入完用 openId.value = list.takeOpen(rows.value) 取代清空
 */
/**
 * 表格排序（useTableSort 的 sort）跟網址 s／d 互轉（AB2：前端自己排序的資料庫分頁、useListUrl 共用）。
 * sortFromUrl：網址有 s 才套用。sortToUrl：預設排序（defaultKey 升冪）不寫網址；沒給 defaultKey 就照寫。
 */
export function sortFromUrl(sort, q) {
  if (sort && q.s) { sort.sortKey.value = urlStr(q.s); sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc' }
}
export function sortToUrl(sort, defaultKey = '') {
  const key = sort?.sortKey.value || ''
  const desc = !!key && sort.sortDir.value === 'desc'
  return { s: defaultKey && key === defaultKey && !desc ? '' : key, d: desc ? 'desc' : '' }
}

export function useListUrl(prefix, { active, sort = null, offset = null, openId = null, limit = 50 }) {
  const st = { offset: 0, open: '' }
  useUrlSync(prefix, {
    active,
    read(q) {
      sortFromUrl(sort, q)
      const p = parseInt(urlStr(q.p), 10)
      if (offset && p > 1) st.offset = (p - 1) * limit
      if (q.o) st.open = urlStr(q.o)
    },
    write: () => ({
      ...sortToUrl(sort),
      p: offset && offset.value > 0 ? Math.floor(offset.value / limit) + 1 : '',
      o: openId ? openId.value : '',
    }),
  })
  return {
    /** 第一次載入的 offset（網址的頁碼），之後回 0 */
    startOffset() { const o = st.offset; st.offset = 0; return o },
    /** 網址要展開的那一筆在這次的資料裡就回它的 id（只用一次），不然回 '' */
    takeOpen(rows, idOf = r => r._id) {
      const want = st.open
      st.open = ''
      return want && (rows || []).some(r => String(idOf(r)) === want) ? want : ''
    },
    /** 還沒用掉的展開 id（自己決定怎麼展開時用） */
    peekOpen: () => st.open,
    clearOpen() { st.open = '' },
  }
}
