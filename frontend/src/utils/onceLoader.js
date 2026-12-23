// 「整個網站只載一次、失敗下次再試」的共用寫法（J6）：查詢中的共用同一個 Promise，
// 成功後就不再查；失敗（task 回 false 或丟錯）清掉，下一個呼叫者再試。
//   export const loadX = onceLoader(async (fetcher) => { …; return ok })
//   loadX.reset()  // 測試或資料換了要重載時
export function onceLoader(task) {
  let pending = null
  let done = false
  const load = (...args) => {
    if (done) return Promise.resolve(true)
    if (!pending) {
      pending = Promise.resolve().then(() => task(...args)).then((ok) => {
        pending = null
        if (ok !== false) done = true
        return ok !== false
      }, () => { pending = null; return false })
    }
    return pending
  }
  load.reset = () => { pending = null; done = false }
  return load
}
