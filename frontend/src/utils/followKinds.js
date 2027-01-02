// 艦長室 › 關注（components/MyFollowsPane.vue）每一種項目怎麼顯示。data 是 GET /player/follows 每列的 data
// （src/models/follow.py 的 _MASTERS）；要多一種就在這裡加一段。
//   types(data)：「類型」欄與類型篩選 [{ value, label }]
//   info(data, ctx)：「內容」欄的各段文字（空的不列）；ctx＝{ registered: 我的藍圖 uuid 的 Set }
import { blueprintTypeLabel } from './blueprintOutputType'
import { eventText } from './blueprintUnlock'
import { cooldownLabel, factionLabel, missionSystemLabel, missionTypeLabel, rewardLabel } from './mission'
import { missionPool, registeredInPool } from './missionBlueprints'
import { loadTranslations } from './translations'
import { fmtAuec } from './uexCommodity'
import { KIND_LABEL as WIKELO_LABEL, rewardKind } from './wikelo'

const uniq = list => [...new Set(list.filter(Boolean))]
const typed = (values, label = v => v) => uniq(values).map(v => ({ value: v, label: label(v) }))
const priceInfo = ({ price: p }) => [
  p?.buy_min ? `最低買價 ${fmtAuec(p.buy_min)}／SCU` : '', p?.sell_max ? `最高收購 ${fmtAuec(p.sell_max)}／SCU` : '']

export const FOLLOW_KINDS = {
  mission: {
    label: '任務',
    types: d => typed([d.reward_scope], missionTypeLabel),
    info(d, { registered }) {
      const pool = missionPool(d).length
      return [
        d.faction_name || d.mission_giver ? factionLabel(d) : '',
        (d.star_systems || []).map(missionSystemLabel).join('、'),
        `報酬 ${rewardLabel(d)}`,
        cooldownLabel(d) ? `冷卻 ${cooldownLabel(d)}` : '',
        pool ? `藍圖已登記 ${registeredInPool(d, registered)} / ${pool}` : '',
      ]
    },
  },
  blueprint: {
    label: '藍圖',
    types: d => (d.output_type ? typed([d.output_type], blueprintTypeLabel) : typed([d.output_type_label])),
    info: d => [d.mission_count ? `解鎖任務 ${d.mission_count} 個` : '', eventText(d)],
  },
  faction: {
    label: '勢力',
    types: d => typed(d.mission_types || [], missionTypeLabel),
    info: d => [
      d.lawful === true ? '合法' : d.lawful === false ? '非法' : '',
      d.scopes?.length ? `聲望 ${d.scopes.map(missionTypeLabel).join('、')}` : '',
      d.mission_count ? `任務 ${d.mission_count} 個` : ''],
  },
  wikelo: {
    label: '維克洛',
    types: d => typed((d.rewards || []).map(rewardKind), k => WIKELO_LABEL[k]),
    info: d => [
      d.rewards?.length ? `獎勵 ${d.rewards.map(r => r.name_zh || r.name).join('、')}` : '',
      d.requirements?.length ? `需要 ${d.requirements.length} 項` : ''],
  },
  mineral: { label: '礦物', types: d => typed([d.kind]), info: priceInfo },
  commodity: { label: '商品', types: d => typed([d.kind]), info: priceInfo },
}

export const followTypes = row => (row.data ? FOLLOW_KINDS[row.kind]?.types(row.data) || [] : [])
export const followInfo = (row, ctx) => (row.data ? (FOLLOW_KINDS[row.kind]?.info(row.data, ctx) || []).filter(Boolean).join(' · ') : '')

/** 列表會用到的翻譯（任務類型、聲望種類、星系） */
export function loadFollowZh(rows) {
  const of = kind => rows.filter(r => r.kind === kind && r.data).map(r => r.data)
  loadTranslations('mission_type', uniq([...of('mission').map(m => m.reward_scope),
    ...of('faction').flatMap(f => [...(f.scopes || []), ...(f.mission_types || [])])]))
  loadTranslations('location', uniq(of('mission').flatMap(m => m.star_systems || [])))
}
