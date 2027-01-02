// 玩家自己存的清單（願望清單 utils/myWishlist.js、關注 utils/myFollows.js）共用：
// 全站一份「已加入哪些」＋加入／移出的流程，按鈕是 components/SavedListButton.vue。
import { ref } from 'vue'
import { toast } from './toast'

const keyOf = (kind, refId) => `${kind}:${refId}`

/**
 * url：API（GET ?keys=1 拿 [{_id, kind, ref_id}]、POST 加入、DELETE /<id> 移出）；
 * addText／removeText：動作名稱（按鈕、訊息：「已加入願望清單：…」「取消關注失敗…」）；
 * addedText：加入後按鈕的文字；shortText：還沒加入時按鈕的文字；icon／addedIcon：圖示；
 * onlyText：列表篩選開關的文字（components/SavedOnlyToggle.vue）。
 */
export function createSavedList({ url, addText, removeText, shortText, addedText, onlyText, icon, addedIcon }) {
  /** `${kind}:${ref_id}` → 清單那一筆的 _id */
  const map = ref(new Map())
  const loaded = ref(false)
  let loading = null
  const listeners = new Set()
  const notify = added => listeners.forEach(fn => fn(added))

  /** 清單分頁讀到整份列表時順便寫進來 */
  function setRows(rows) {
    map.value = new Map((rows || []).map(r => [keyOf(r.kind, r.ref_id), r._id]))
    loaded.value = true
  }

  /** 送出並用 toast 回報；成功回 body */
  async function send(fetcher, path, options, text, name) {
    const res = await fetcher(path, options)
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) {
      toast(body?.message || `${text}失敗，請稍後再試`, 'warning')
      return null
    }
    toast(`已${text}${name ? `：${name}` : ''}`, 'success')
    return body
  }

  return {
    addText, removeText, shortText, addedText, onlyText, icon, addedIcon, setRows,
    entryId: (kind, refId) => map.value.get(keyOf(kind, refId)) || '',
    clear() {
      map.value = new Map()
      loaded.value = false
      loading = null
    },
    /** 還沒載過就載一次（只拿 kind／ref_id） */
    ensure(fetcher) {
      if (loaded.value || !fetcher) return Promise.resolve()
      if (loading) return loading
      loading = (async () => {
        const res = await fetcher(`${url}?keys=1`)
        const body = res?.ok ? await res.json().catch(() => null) : null
        if (body?.success) setRows(body.data)
        loading = null
      })()
      return loading
    },
    /** 加入／移出後呼叫 fn(added)（清單分頁更新用）；回傳取消函式 */
    onChanged(fn) {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
    async add(fetcher, kind, refId, name = '') {
      const body = await send(fetcher, url, { method: 'POST', body: JSON.stringify({ kind, ref_id: refId }) }, addText, name)
      if (!body) return false
      map.value = new Map(map.value).set(keyOf(kind, refId), body.data._id)
      notify(true)
      return true
    },
    /** entryId＝清單那一筆的 _id */
    async remove(fetcher, entryId, name = '') {
      const body = await send(fetcher, `${url}/${encodeURIComponent(entryId)}`, { method: 'DELETE' }, removeText, name)
      if (!body) return false
      map.value = new Map([...map.value].filter(([, id]) => id !== entryId))
      notify(false)
      return true
    },
  }
}
