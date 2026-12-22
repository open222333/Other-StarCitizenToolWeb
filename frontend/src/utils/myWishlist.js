// 自己的願望清單（全站共用一份「已加入哪些」）＋加入／移出的共用流程。
// 資料庫各頁（物品、艦船、船價、飛船組件、礦物、商品購買地點）都用 components/WishlistButton.vue，
// 狀態從這裡讀；加入／移出走這裡（POST／DELETE /player/wishlist），艦長室 › 願望清單會重新載入（onWishlistChanged）。
import { ref } from 'vue'
import { toast } from './toast'

/** `${kind}:${ref_id}` → 清單那一筆的 _id */
export const myWishlist = ref(new Map())
export const myWishlistLoaded = ref(false)
let loading = null
const listeners = new Set()

const keyOf = (kind, refId) => `${kind}:${refId}`
export const wishlistEntryId = (kind, refId) => myWishlist.value.get(keyOf(kind, refId)) || ''

/** 艦長室 › 願望清單讀到整份列表時順便寫進來 */
export function setMyWishlist(rows) {
  myWishlist.value = new Map((rows || []).map(r => [keyOf(r.kind, r.ref_id), r._id]))
  myWishlistLoaded.value = true
}

export function clearMyWishlist() {
  myWishlist.value = new Map()
  myWishlistLoaded.value = false
  loading = null
}

/** 還沒載過就載一次（只拿 kind／ref_id，不查價格） */
export function ensureMyWishlist(fetcher) {
  if (myWishlistLoaded.value || !fetcher) return Promise.resolve()
  if (loading) return loading
  loading = (async () => {
    const res = await fetcher('/player/wishlist?keys=1')
    const body = res?.ok ? await res.json().catch(() => null) : null
    if (body?.success) setMyWishlist(body.data)
    loading = null
  })()
  return loading
}

export function onWishlistChanged(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** 加入（kind：item／vehicle／commodity）；成功回 true，結果用 toast 回報 */
export async function addToWishlist(fetcher, kind, refId, name = '') {
  const res = await fetcher('/player/wishlist', { method: 'POST', body: JSON.stringify({ kind, ref_id: refId }) })
  const body = res ? await res.json().catch(() => null) : null
  if (!res?.ok || !body?.success) {
    toast(body?.message || '加入失敗，請稍後再試', 'warning')
    return false
  }
  const next = new Map(myWishlist.value)
  next.set(keyOf(kind, refId), body.data._id)
  myWishlist.value = next
  toast(`已加入願望清單${name ? `：${name}` : ''}`, 'success')
  listeners.forEach(fn => fn())
  return true
}

/** 移出（用清單那一筆的 _id）；成功回 true */
export async function removeFromWishlist(fetcher, entryId, name = '') {
  const res = await fetcher(`/player/wishlist/${encodeURIComponent(entryId)}`, { method: 'DELETE' })
  const body = res ? await res.json().catch(() => null) : null
  if (!res?.ok || !body?.success) {
    toast(body?.message || '移出失敗，請稍後再試', 'warning')
    return false
  }
  myWishlist.value = new Map([...myWishlist.value].filter(([, id]) => id !== entryId))
  toast(`已移出願望清單${name ? `：${name}` : ''}`, 'success')
  listeners.forEach(fn => fn())
  return true
}
