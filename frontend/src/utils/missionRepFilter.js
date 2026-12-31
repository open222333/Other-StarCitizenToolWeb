// 任務的聲望篩選（玩家頁資料庫 › 任務、後台任務資料庫共用）：聲望種類、聲望門檻、得到的聲望範圍。
// 選項來自 GET /mission/facets 的 rep_scopes／standings／standing_none／rep_by_faction／rep_amount_max
// （src/models/mission.py 的 Mission.facets）；選了勢力時只列那幾個勢力的任務有的，數字也只算那幾個勢力。
import { translate } from '@/utils/translations'

/** 聲望門檻的「沒有門檻」（跟後端 STANDING_NONE 一致） */
export const STANDING_NONE = '__none__'
/** 得到的聲望範圍的級距 */
export const REP_PRESETS = [{ label: '有聲望', min: 1, max: '' }, { label: '500 以下', min: '', max: 500 },
  { label: '500–2,000', min: 500, max: 2000 }, { label: '2,000 以上', min: 2000, max: '' }]

/** 拉條上限 */
export const repMaxOf = facets => Math.max(1000, Math.ceil(facets?.rep_amount_max || 0))

/** 依勾選的勢力算 { scopes: {種類: 任務數}, standings: {門檻: 任務數}, none: 沒門檻的任務數 } */
export function repFacetFor(facets, pickedFactions = []) {
  const f = facets || {}
  if (!pickedFactions.length || !f.rep_by_faction) {
    return {
      scopes: Object.fromEntries((f.rep_scopes || []).map(r => [r.scope, r.count])),
      standings: Object.fromEntries((f.standings || []).map(r => [r.name, r.count])),
      none: f.standing_none || 0,
    }
  }
  const out = { scopes: {}, standings: {}, none: 0 }
  for (const uuid of pickedFactions) {
    const b = f.rep_by_faction[uuid]
    if (!b) continue
    for (const [k, n] of Object.entries(b.scopes || {})) out.scopes[k] = (out.scopes[k] || 0) + n
    for (const [k, n] of Object.entries(b.standings || {})) out.standings[k] = (out.standings[k] || 0) + n
    out.none += b.none || 0
  }
  return out
}

const byName = (a, b) => a[0].toLowerCase().localeCompare(b[0].toLowerCase())
const zhLabel = (domain, en, count) => {
  const zh = translate(domain, en)
  return `${zh ? `${zh}（${en}）` : en} · ${count}`
}

/** 聲望種類的選項（中文從 mission_type 翻譯查） */
export const repScopeOptions = rf => Object.entries(rf.scopes).sort(byName)
  .map(([scope, count]) => ({ value: scope, label: zhLabel('mission_type', scope, count) }))

/** 聲望門檻的選項（「沒有門檻」在最前面；中文從 rep_rank 翻譯查） */
export const standingOptions = rf => [
  ...(rf.none ? [{ value: STANDING_NONE, label: `沒有門檻 · ${rf.none}` }] : []),
  ...Object.entries(rf.standings).sort(byName).map(([name, count]) => ({ value: name, label: zhLabel('rep_rank', name, count) })),
]

/** 選項換了以後，已選但不在選項裡的拿掉；沒變回 null */
export function keepIn(selected, options) {
  const ok = new Set(options.map(o => o.value))
  return selected.some(v => !ok.has(v)) ? selected.filter(v => ok.has(v)) : null
}

/** 任務板的合約範圍、公會選項（GET /mission/facets 的 contract_scopes／guilds）；中文從 contract_scope 翻譯查，公會後端給 */
export const contractScopeOptions = facets => (facets?.contract_scopes || []).map((v) => {
  const zh = translate('contract_scope', v)
  return { value: v, label: zh && zh !== v ? `${zh}（${v}）` : v }
})
export const guildOptions = facets => (facets?.guilds || []).map(g => ({
  value: g.uuid, label: g.name_zh ? `${g.name_zh}（${g.name}）` : g.name }))

/** /mission/facets 的預設值（沒回的欄位補空，AB3：後台任務、玩家頁任務共用） */
export const EMPTY_MISSION_FACETS = Object.freeze({ reward_scopes: [], star_systems: [], factions: [], rep_scopes: [],
  contract_scopes: [], guilds: [],
  standings: [], standing_none: 0, rep_amount_max: 0 })
export const withFacetDefaults = data => ({ ...EMPTY_MISSION_FACETS, ...(data || {}) })

/**
 * 換勢力時，已選但新勢力沒有的聲望種類／門檻拿掉（選項還沒載入時不動：分享連結帶進來的條件不會被清掉）。
 * 回傳 { repScopes, standings }：要換的才有值（null＝不用改）。
 */
export function pruneRepSelection(facets, repScopes, standings, repScopeOpts, standingOpts) {
  if (!facets?.rep_by_faction) return { repScopes: null, standings: null }
  return { repScopes: keepIn(repScopes, repScopeOpts), standings: keepIn(standings, standingOpts) }
}
