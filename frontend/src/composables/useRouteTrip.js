// 航線規劃「這趟的規劃紀錄」（RoutePlanner.vue）：每次規劃、中途重新規劃、調整順序成功都記一筆，
// 結果上方可以切回任一筆（連同當時的已去過、貨物規劃、選的方案）；按「結束」或「終點設為起點」才清空。
// 存在這台瀏覽器（localStorage），重新整理或關掉瀏覽器後還在。
//
//   const trip = useRouteTrip({ result, visited, stopCargo, seedCargo, manualOrder, replannedFrom, planKey, lastReq })
//   成功拿到新結果、把上面這些 ref 都設好之後 → trip.commit('plan' | 'replan' | 'reorder', 說明)
//   開始重新規劃（結果先清掉）或清掉結果 → trip.detach()（之後畫面上的變動不寫回原本那一筆）
//   切換 → trip.select(i)；結束 → trip.clear()
//
// 目前那一筆會跟著畫面同步（勾已去過、改貨物規劃、換方案都會寫回），寫入有 debounce。
// 結果可能很大（40 站、星圖），瀏覽器空間不夠時從最舊的開始丟，至少留目前那一筆。
import { ref, toRaw, watch } from 'vue'

export const TRIP_STORAGE_KEY = 'sc_route_trip_v1'
export const TRIP_MAX = 10
const SAVE_DELAY = 400

const clone = v => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)))

// 存檔時星圖（result.map，常常是最大的一塊）同一份只存一次：各筆的 map 換成 { $ref }，實際內容放 maps
function pack(list) {
  const maps = {}
  const seen = new Map()
  const records = list.map((r) => {
    const map = r.state?.result?.map
    if (!map) return r
    const json = JSON.stringify(map)
    let id = seen.get(json)
    if (!id) {
      id = `m${seen.size}`
      seen.set(json, id)
      maps[id] = map
    }
    return { ...r, state: { ...r.state, result: { ...r.state.result, map: { $ref: id } } } }
  })
  return { records, maps }
}
function unpack(records, maps) {
  return records.map((r) => {
    const ref = r?.state?.result?.map?.$ref
    return ref && maps?.[ref] ? { ...r, state: { ...r.state, result: { ...r.state.result, map: maps[ref] } } } : r
  })
}

function readStorage() {
  try {
    const v = JSON.parse(localStorage.getItem(TRIP_STORAGE_KEY) || 'null')
    if (!v || !Array.isArray(v.records)) return null
    const records = unpack(v.records, v.maps).filter(r => r && r.id && r.state?.result)
    if (!records.length) return null
    const index = Number.isInteger(v.index) && v.index >= 0 && v.index < records.length ? v.index : records.length - 1
    return { records, index, attached: v.attached !== false }
  } catch {
    return null
  }
}

export function useRouteTrip(live) {
  const records = ref([])
  const index = ref(-1)
  // false＝畫面上的結果不是任何一筆（規劃中、規劃失敗、清掉了），變動不寫回
  const attached = ref(false)
  let seq = 0
  let saveTimer = null

  const capture = () => ({
    result: toRaw(live.result.value),
    visited: clone(live.visited.value) || [],
    stopCargo: clone(live.stopCargo.value) || {},
    seedCargo: clone(live.seedCargo.value) ?? null,
    manualOrder: !!live.manualOrder.value,
    replannedFrom: clone(live.replannedFrom.value) ?? null,
    planKey: live.planKey.value,
    lastReq: clone(live.lastReq.value) ?? null,
  })

  function apply(state) {
    live.result.value = state.result
    live.visited.value = clone(state.visited) || []
    live.stopCargo.value = clone(state.stopCargo) || {}
    live.seedCargo.value = clone(state.seedCargo) ?? null
    live.manualOrder.value = !!state.manualOrder
    live.replannedFrom.value = clone(state.replannedFrom) ?? null
    if (state.planKey && state.result?.plans?.some(p => p.key === state.planKey)) live.planKey.value = state.planKey
    live.lastReq.value = clone(state.lastReq) ?? null
  }

  function writeNow() {
    saveTimer = null
    if (!records.value.length) {
      try { localStorage.removeItem(TRIP_STORAGE_KEY) } catch { /* 存不了就算了 */ }
      return
    }
    // 空間不夠：從最舊的開始丟（目前那一筆一定留）
    let list = records.value.slice()
    let idx = index.value
    for (;;) {
      try {
        localStorage.setItem(TRIP_STORAGE_KEY, JSON.stringify({ ...pack(list), index: idx, attached: attached.value }))
        return
      } catch {
        const drop = list.findIndex((_, i) => i !== idx)
        if (drop < 0) return
        list.splice(drop, 1)
        if (drop < idx) idx--
      }
    }
  }
  function save() {
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(writeNow, SAVE_DELAY)
  }

  // 目前那一筆跟著畫面同步
  function sync() {
    if (!attached.value || index.value < 0 || !records.value[index.value]) return
    records.value[index.value] = { ...records.value[index.value], state: capture() }
    save()
  }
  watch([live.result, live.manualOrder, live.replannedFrom, live.planKey, live.lastReq], sync)
  watch([live.visited, live.stopCargo, live.seedCargo], sync, { deep: true })

  function commit(kind, label) {
    sync()
    const rec = { id: `${Date.now().toString(36)}-${++seq}`, at: new Date().toISOString(), kind, label: label || '', state: capture() }
    const list = [...records.value, rec]
    while (list.length > TRIP_MAX) list.shift()
    records.value = list
    index.value = list.length - 1
    attached.value = true
    save()
  }

  function detach() {
    sync()
    attached.value = false
    save()
  }

  function select(i) {
    const rec = records.value[i]
    if (!rec) return
    sync()
    index.value = i
    attached.value = false   // apply 的過程不要寫回
    apply(rec.state)
    attached.value = true
    save()
  }

  function clear() {
    records.value = []
    index.value = -1
    attached.value = false
    if (saveTimer) clearTimeout(saveTimer)
    writeNow()
  }

  // 重新整理後接回上次的紀錄（畫面停在上次看的那一筆；上次是「規劃失敗／清掉了」的狀態就只留列表）
  const stored = readStorage()
  if (stored) {
    records.value = stored.records
    index.value = stored.index
    seq = stored.records.length
    if (stored.attached) {
      apply(stored.records[stored.index].state)
      attached.value = true
    }
  }

  return { records, index, attached, commit, detach, select, clear }
}
