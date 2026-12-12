// 列表「要顯示哪些欄位」（資料庫各子分頁共用）。
//
//   const cols = useColumns(props.urlPrefix, [
//     { key: 'name', label: '名稱', locked: true },      // locked：一定顯示，不列在選單
//     { key: 'size', label: '尺寸' },
//     { key: 'notes', label: '備註', hidden: true },     // hidden：預設不顯示
//   ])
//   <SortTh v-if="cols.show('size')" …>  <td v-if="cols.show('size')" …>
//
// 選擇存在這台瀏覽器（localStorage `sc_cols_<key>`，存的是「藏起來的欄位」，之後新增的欄位預設照樣顯示）。
// key 用資料庫分頁的網址前綴（di_、dv_…）：同一個元件在別處用（沒給前綴，例如登記視窗）就不套用、全部顯示。
// 登記進 columnRegistry 後，玩家頁工具列的「欄位」按鈕（components/ColumnPicker.vue）就能控制目前分頁的列表。
// defs 可以是 ref／computed（例如飛船組件的欄位跟著種類變）。
import { computed, isRef, markRaw, onBeforeUnmount, reactive, ref } from 'vue'

const STORE = 'sc_cols_'
/** key → { defs, hidden, show, setShown, reset }（只放有登記的列表） */
export const columnRegistry = reactive({})

function loadHidden(key) {
  try {
    const v = JSON.parse(localStorage.getItem(STORE + key) || 'null')
    return Array.isArray(v) ? v : null
  } catch {
    return null
  }
}
function saveHidden(key, set) {
  try { localStorage.setItem(STORE + key, JSON.stringify([...set])) } catch { /* 無痕模式等存不了：只在這次有效 */ }
}

export function useColumns(key, defs) {
  const defsRef = computed(() => (isRef(defs) ? defs.value : defs) || [])
  if (!key) {
    return { defs: defsRef, show: () => true, hidden: ref(new Set()), setShown() {}, reset() {}, enabled: false }
  }
  const saved = loadHidden(key)
  const hidden = ref(new Set(saved ?? defsRef.value.filter(d => d.hidden).map(d => d.key)))
  const lockedKeys = computed(() => new Set(defsRef.value.filter(d => d.locked).map(d => d.key)))
  const show = k => lockedKeys.value.has(k) || !hidden.value.has(k)
  function setShown(k, on) {
    const next = new Set(hidden.value)
    if (on) next.delete(k)
    else next.add(k)
    hidden.value = next
    saveHidden(key, next)
  }
  function reset() {
    hidden.value = new Set(defsRef.value.filter(d => d.hidden).map(d => d.key))
    try { localStorage.removeItem(STORE + key) } catch { /* 同上 */ }
  }
  // markRaw：放進 reactive 的登記表時不要把裡面的 ref 自動拆開（ColumnPicker 要讀 defs.value、hidden.value）
  const entry = markRaw({ defs: defsRef, hidden, show, setShown, reset, enabled: true })
  columnRegistry[key] = entry
  onBeforeUnmount(() => { if (columnRegistry[key] === entry) delete columnRegistry[key] })
  return entry
}
