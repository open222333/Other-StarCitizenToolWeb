/** 列表裡每一列的小元件各自要載翻譯時用：同一輪的名稱集合起來，只呼叫一次 load（一頁只打一次 API） */
const queues = new Map()

export function queueNames(load, names) {
  const list = (names || []).filter(Boolean)
  if (!list.length) return
  if (!queues.has(load)) {
    queues.set(load, new Set())
    queueMicrotask(() => {
      const all = [...queues.get(load)]
      queues.delete(load)
      load(all)
    })
  }
  list.forEach(n => queues.get(load).add(n))
}
