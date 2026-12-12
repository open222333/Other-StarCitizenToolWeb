// 自己已登記的藍圖（全站共用一份）＋登記的共用流程。
// 任何顯示藍圖的地方（藍圖資料庫、任務細節、解鎖任務視窗、藍圖詳細視窗、配裝與飛船組件的藍圖）
// 都用 components/BlueprintRegisterButton.vue，狀態從這裡讀，登記也走這裡（POST /player/blueprints/bulk），
// 登記完每個地方的「已登記」標記一起更新，艦長室 › 藍圖的列表也會重新載入（onBlueprintsChanged）。
import { ref } from 'vue'
import { toast } from './toast'

/** 已登記藍圖的 blueprint_uuid（預設可用的不在這裡，由各筆資料的 is_available_by_default 判斷） */
export const myBlueprintUuids = ref(new Set())
export const myBlueprintsLoaded = ref(false)
let loading = null
const listeners = new Set()

/** 艦長室 › 藍圖讀到整份列表時順便寫進來，不用再打一次 API */
export function setMyBlueprints(rows) {
  myBlueprintUuids.value = new Set((rows || []).map(b => b.blueprint_uuid).filter(Boolean))
  myBlueprintsLoaded.value = true
}

/** 登出時清掉 */
export function clearMyBlueprints() {
  myBlueprintUuids.value = new Set()
  myBlueprintsLoaded.value = false
  loading = null
}

/** 還沒載過就載一次（沒在艦長室的頁面打開藍圖視窗時用） */
export function ensureMyBlueprints(fetcher) {
  if (myBlueprintsLoaded.value || !fetcher) return Promise.resolve()
  if (loading) return loading
  loading = (async () => {
    const res = await fetcher('/player/blueprints')
    const body = res?.ok ? await res.json().catch(() => null) : null
    if (body?.success) setMyBlueprints(body.data)
    loading = null
  })()
  return loading
}

/** 登記成功後要做的事（例如艦長室重新載入藍圖列表）；回傳取消函式 */
export function onBlueprintsChanged(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/**
 * 登記藍圖（可以一次好幾張）。method＝取得方式（任務、活動…，空白＝不填）。
 * 結果用 toast 回報（跳過、主檔查不到的也講）；成功回傳後端的 data，失敗回傳 null。
 */
export async function registerBlueprints(fetcher, uuids, method = '') {
  const ids = [...new Set((uuids || []).filter(Boolean))]
  if (!ids.length || !fetcher) return null
  const res = await fetcher('/player/blueprints/bulk', {
    method: 'POST',
    body: JSON.stringify({ blueprint_uuids: ids, acquisition_method: (method || '').trim() }),
  })
  if (!res) { toast('網路錯誤，請稍後再試', 'warning'); return null }
  const data = await res.json().catch(() => null)
  if (!res.ok || !data?.success) {
    toast(data?.message || '登記失敗，請稍後再試', 'warning')
    return null
  }
  const parts = [`已登記 ${data.added} 張`]
  if (data.skipped) parts.push(`跳過 ${data.skipped} 張（已登記過）`)
  if (data.not_found) parts.push(`${data.not_found} 張在主檔查不到`)
  toast(parts.join('，'), data.added ? 'success' : 'warning')
  // 跳過的也是已登記；查不到的不知道是哪幾張，等重新載入列表再對
  const next = new Set(myBlueprintUuids.value)
  ids.forEach(id => next.add(id))
  myBlueprintUuids.value = next
  listeners.forEach(fn => fn(data))
  return data
}
