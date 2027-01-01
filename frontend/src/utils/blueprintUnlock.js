// 藍圖怎麼解鎖：任務（mission_count）或限時活動的進度獎勵（event：{ name, name_zh, progress }，
// 後端 src/models/blueprint_event.py 的 attach_unlocks）。各列表共用同一種寫法。
import { zhPair } from './mission.js'

/** 「活動 異種威脅回歸（Return of XenoThreat）進度 85%」；不是活動獎勵回空字串 */
export function eventText(bp) {
  const e = bp?.event
  return e ? `活動 ${zhPair(e.name, e.name_zh)} 進度 ${e.progress}%` : ''
}
/** 表格欄用的短版：「活動 85%」 */
export const eventShort = bp => (bp?.event ? `活動 ${bp.event.progress}%` : '')
export const isUnlockable = bp => !!(bp?.mission_count || bp?.event)
