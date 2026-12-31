// 任務／勢力資料的顯示格式（後台任務、勢力資料庫與玩家頁「解鎖任務」共用）。
// 中文多半是後端同步時從 sc_translations 查好的 *_zh 欄位；任務類型、星系、聲望的勢力名稱在前端查翻譯
// （呼叫端先 loadTranslations('mission_type'／'location'／'faction', …)）。
import { translate } from '@/utils/translations'
import { repFactionLabel, repFactionPair } from '@/utils/repLabel'

/** 中文（英文）；沒有中文就只有英文 */
export function zhPair(en, zh) {
  if (!en) return zh || ''
  return zh ? `${zh}（${en}）` : en
}

export function fmtInt(v) {
  if (v === null || v === undefined || v === '') return '—'
  return Math.round(Number(v)).toLocaleString('en-US')
}

/** 0~1 的機率 → 百分比字串 */
export function fmtChance(v) {
  if (v === null || v === undefined) return '—'
  const pct = Number(v) * 100
  if (!Number.isFinite(pct)) return '—'
  return `${pct >= 10 || pct === 0 ? Math.round(pct) : pct.toFixed(1)}%`
}

/** 報酬（含幣別）：上游 reward_max 常是 0（代表固定金額），大於 min 才顯示區間 */
/** 沒有報酬金額時的顯示：上游（Star Citizen Wiki API）沒給金額，不代表遊戲裡是浮動的（遊戲內多數合約是固定報酬） */
export const REWARD_NONE = '沒有資料'

/** 報酬文字；沒有金額顯示「沒有資料」（解包補上的任務，報酬是遊戲依情況計算的顯示「依情況計算」） */
export function rewardLabel(m) {
  const min = m?.reward_min
  const max = m?.reward_max
  if (!min && !max) return m?.reward_calculated ? '依情況計算' : REWARD_NONE
  const cur = ` ${m?.reward_currency || 'UEC'}`
  if (max && min && max > min) return `${fmtInt(min)}–${fmtInt(max)}${cur}`
  return `${fmtInt(min || max)}${cur}`
}

/** 聲望：+1,000（華萊士・克林）、…（勢力名稱有中文用中文；pair＝後台用「中文（英文）」） */
export function reputationLabel(m, { pair = false } = {}) {
  const reps = m?.reputation_gained || []
  if (!reps.length) return ''
  return reps.map(r => {
    return `${fmtRep(r.amount)}${r.faction ? `（${pair ? repFactionPair(r.faction) : repFactionLabel(r.faction)}）` : ''}`
  }).join('、')
}

/** 任務類型（Hauling → 貨運）、星系：有中文顯示中文，沒有顯示原文（玩家頁） */
export const missionTypeLabel = s => translate('mission_type', s) || s
export const missionSystemLabel = s => translate('location', s) || s
/** 任務板的合約範圍（Local → 當地…）：有中文顯示中文 */
export const contractScopeLabel = s => translate('contract_scope', s) || s
/** 公會名稱（中文優先） */
export const guildLabel = m => m?.guild_name_zh || m?.guild_name || ''
/** 後台用「中文（英文）」 */
const pairOf = (domain, s) => { const zh = translate(domain, s); return zhPair(s, zh && zh !== s ? zh : '') }
export const missionTypePair = s => pairOf('mission_type', s)
export const contractScopePair = s => pairOf('contract_scope', s)
export const missionSystemPair = s => pairOf('location', s)

/** 冷卻：上游的文字標籤優先，沒有就把秒數換成中文（補充任務只有秒數）；都沒有回空字串 */
export function cooldownLabel(m) {
  if (m?.cooldown_label) return m.cooldown_label
  return Number(m?.cooldown_seconds) > 0 ? fmtCooldown(m.cooldown_seconds) : ''
}

export function factionLabel(m) {
  return zhPair(m?.faction_name, m?.faction_name_zh) || zhPair(m?.mission_giver, m?.mission_giver_zh) || '—'
}

/** 聲望異動數字：+1,500／-250 */
export function fmtRep(v) {
  if (v === null || v === undefined || v === '') return '—'   // 來源沒給數字，不要寫成 0
  const n = Number(v)
  return Number.isFinite(n) ? `${n > 0 ? '+' : ''}${fmtInt(n)}` : '—'
}

/** 冷卻秒數 → 「45 秒」「10 分」「2 時 30 分」「1 天 4 時」 */
export function fmtCooldown(sec) {
  const s = Number(sec)
  if (!Number.isFinite(s) || s <= 0) return '—'
  if (s < 60) return `${Math.round(s)} 秒`
  const m = Math.round(s / 60)
  if (m < 60) return `${m} 分`
  const h = Math.floor(m / 60), rm = m % 60
  if (h < 24) return rm ? `${h} 時 ${rm} 分` : `${h} 時`
  const d = Math.floor(h / 24), rh = h % 24
  return rh ? `${d} 天 ${rh} 時` : `${d} 天`
}

/** 任務條件一行（玩家頁）：可分享、可重複接、戰鬥、任務鏈… */
export function missionConditions(m) {
  const parts = []
  if (m.shareable) parts.push('可分享')
  parts.push(m.once_only ? '只能接一次' : '可重複接')
  if (m.has_combat) {
    const lo = m.enemy_count_min, hi = m.enemy_count_max
    parts.push(lo || hi ? `戰鬥（敵人 ${lo ?? '?'}–${hi ?? '?'}）` : '戰鬥')
  }
  if (m.has_chain) parts.push('任務鏈')
  if (m.has_prerequisites || m.reputation_prerequisite) parts.push('有前置條件')
  if (m.max_players_per_instance > 1) parts.push(`最多 ${m.max_players_per_instance} 人`)
  return parts.join(' · ')
}

/** Wiki 標記未發佈的任務（released=false；補充任務沒有 released 時看 not_for_release）：照樣顯示，標紅色「未發佈」 */
export function isUnreleased(m) {
  if (!m) return false
  return m.released === false || (m.released == null && m.not_for_release === true)
}

/** 上游標記開發中（work_in_progress）：照樣顯示，標紅色「開發中」 */
export const isWorkInProgress = m => m?.work_in_progress === true

/** 任務名稱旁的紅色狀態標籤：[{label, title}]（未發佈、開發中；兩個都有就兩個都列） */
export function missionFlags(m) {
  const out = []
  if (isUnreleased(m)) out.push({ label: '未發佈', title: 'Wiki 標記為未發佈，遊戲裡不一定接得到' })
  if (isWorkInProgress(m)) out.push({ label: '開發中', title: '上游標記為開發中，遊戲裡不一定接得到' })
  return out
}

/** 「發佈狀態」篩選（玩家頁、後台任務共用；'' 全部，後端 GET /mission/?released=） */
export const RELEASE_OPTIONS = [{ value: '1', label: '已發佈' }, { value: '0', label: '未發佈' }]
export const releaseFromUrl = v => (RELEASE_OPTIONS.some(o => o.value === v) ? v : '')
