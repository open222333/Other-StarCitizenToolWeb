// 倉庫「新增／異動」跟願望清單「已購買放進倉庫」共用的「上次用的地點」（記在這台瀏覽器）
const KEY = 'sc_stock_last_location_v1'

/** 上次用的倉庫地點 id；沒有或讀不到回 '' */
export function lastStockLocation() {
  try { return localStorage.getItem(KEY) || '' } catch { return '' }
}

/** 記住這次用的倉庫地點（無痕模式等存不了就算了） */
export function rememberStockLocation(loc) {
  if (!loc) return
  try { localStorage.setItem(KEY, loc) } catch { /* 存不了就算了 */ }
}
