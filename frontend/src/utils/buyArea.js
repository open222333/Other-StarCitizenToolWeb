/**
 * 購買地點（星系／行星／地點）篩選條件的共用處理：物品、艦船的玩家頁與後台列表都用這份。
 * 條件是 { systems, planets, places }（多選，空陣列＝不限）；畫面用 components/BuyAreaFilter.vue，
 * 後端規則見 src/models/buy_area.py。
 */
const KEYS = [
  // [條件欄位, API 參數, 網址參數]
  ['systems', 'buy_system', 'bs'],
  ['planets', 'buy_planet', 'bp'],
  ['places', 'buy_place', 'bl'],
]
const pick = (area, i) => Object.fromEntries(KEYS.map(k => [k[i], area?.[k[0]] || []]))

export const emptyBuyArea = () => pick(null, 0)

/** 選了幾個（篩選數字、有沒有條件） */
export const buyAreaCount = area => KEYS.reduce((n, [key]) => n + (area?.[key]?.length || 0), 0)

/** 列表 API 的參數：{ buy_system, buy_planet, buy_place } */
export const buyAreaParams = area => pick(area, 1)

/** 網址參數（接在各列表的前綴後面）：{ bs, bp, bl } */
export const buyAreaToUrl = area => pick(area, 2)

/** 從網址參數讀回來；toArr＝useUrlSync 的 urlArr */
export const buyAreaFromUrl = (q, toArr) => Object.fromEntries(KEYS.map(([key, , url]) => [key, toArr(q[url])]))
