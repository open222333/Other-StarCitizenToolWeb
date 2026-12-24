// 部署新版後，還開著的舊分頁第一次點進某個分頁時，要載入的 chunk（檔名帶 hash）已經不在伺服器上（404），
// 畫面就是空的。這裡偵測到「載不到程式檔」就自動重新整理一次換成新版（網址記著目前分頁，重整後會停在同一頁）。
// 三個來源：Vite 的 vite:preloadError（有預載依賴的動態 import，絕大部分）、router.onError（路由頁面）、
// 沒被接住的 Promise 錯誤（沒有依賴、沒包 preload 的動態 import）。
// 同一個分頁 1 分鐘內只重整一次（sessionStorage），避免檔案真的壞掉時一直重整；存不了就不重整。

const KEY = 'sf-chunk-reload-at'
export const RELOAD_GAP_MS = 60_000

// Chrome／Edge、Firefox、Safari 的動態 import 失敗訊息，加上 Vite 預載 CSS 失敗
const CHUNK_ERR = /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS|Failed to load module script/i

export const isChunkError = err => CHUNK_ERR.test(String(err?.message ?? err ?? ''))

// 這次要不要重整（要的話順便記下時間）；storage 拿不到或 1 分鐘內重整過 → false
export function shouldReload(storage, now = Date.now()) {
  try {
    if (now - Number(storage.getItem(KEY) || 0) < RELOAD_GAP_MS) return false
    storage.setItem(KEY, String(now))
    return true
  } catch {
    return false
  }
}

function reloadOnce() {
  let storage = null
  try { storage = window.sessionStorage } catch { /* 無痕模式等 */ }
  if (!storage || !shouldReload(storage)) return false
  window.location.reload()
  return true
}

export function installChunkReload(router) {
  window.addEventListener('vite:preloadError', (e) => {
    if (reloadOnce()) e.preventDefault()
  })
  window.addEventListener('unhandledrejection', (e) => {
    if (isChunkError(e.reason) && reloadOnce()) e.preventDefault()
  })
  router?.onError((err) => {
    if (isChunkError(err)) reloadOnce()
  })
}
