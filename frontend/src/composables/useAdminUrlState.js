// 後台列表的搜尋條件、排序、頁碼記在網址（重新整理、把連結貼給其他管理員是同一個畫面）。
//
// 跟玩家頁的 useUrlSync 分開：後台不存 localStorage（不記住上次的條件），也不跟別的分頁合併寫。
// 每個列表用自己的前綴（例如艦船資料庫 vm_），避開頁面本身的 tab 與同頁其他列表的 key。
//
//   useAdminUrlState('vm_', {
//     active: () => tab.value === 'master',   // 只有顯示中才寫網址（不顯示時網址上的 key 原樣保留）
//     read: q => { nameQuery.value = urlStr(q.q) ... },   // 建立時讀一次（q 的 key 已去掉前綴；網址沒帶就不呼叫）
//     write: () => ({ q: nameQuery.value.trim(), p: page }),   // 目前狀態；空字串／空陣列／null／false 不寫
//   })
//
// 狀態變動停 300ms 後 router.replace 一次（不在瀏覽紀錄堆項目）；只動自己前綴、write 有列出的 key。
// read 要在會觸發查詢的 watch 建立之前呼叫（放在狀態宣告之後、watch 之前），才不會開場多查一次。
import { getCurrentInstance, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

function isEmpty(v) {
  return v === undefined || v === null || v === '' || v === false || (Array.isArray(v) && !v.length)
}

const toUrl = v => (Array.isArray(v) ? v.map(String) : String(v === true ? 1 : v))
const same = (a, b) => JSON.stringify(Array.isArray(a) && a.length === 1 ? a[0] : a)
  === JSON.stringify(Array.isArray(b) && b.length === 1 ? b[0] : b)

export function useAdminUrlState(prefix, { active = () => true, read = null, write, delay = 300 }) {
  const route = useRoute()
  const router = useRouter()
  const own = {}
  for (const [k, v] of Object.entries(route.query)) if (k.startsWith(prefix)) own[k.slice(prefix.length)] = v
  if (read && Object.keys(own).length) read(own)

  let timer = null
  // 回傳 router.replace 的 Promise（沒變動時是已完成的 Promise），呼叫端可以等網址真的更新完（例如「複製連結」）
  function flush() {
    clearTimeout(timer)
    timer = null
    if (!active()) return Promise.resolve()
    const query = { ...route.query }
    let changed = false
    for (const [k, v] of Object.entries(write() || {})) {
      const key = prefix + k
      if (isEmpty(v)) {
        if (key in query) { delete query[key]; changed = true }
        continue
      }
      const val = toUrl(v)
      if (!same(query[key], val)) { query[key] = val; changed = true }
    }
    return changed ? router.replace({ query }) : Promise.resolve()
  }
  const stop = watch(() => [active(), JSON.stringify(write() || {})], ([on]) => {
    if (!on) return
    clearTimeout(timer)
    timer = setTimeout(flush, delay)
  })
  if (getCurrentInstance()) onBeforeUnmount(() => { stop(); clearTimeout(timer) })
  return { flushNow: flush }
}
