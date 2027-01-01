// 精煉資料（UEX）的顯示方式：資料庫「精煉站」（components/RefineryDatabase.vue）與礦物的精煉面板
// （composables/useMineralMarket.js）共用。

/** 產量加成：+9%、-3%、0%；沒有資料是「—」 */
export function fmtBonus(v) {
  if (v === null || v === undefined) return '—'
  return `${v > 0 ? '+' : ''}${Number(v.toFixed(1))}%`
}
export const bonusClass = v => (v > 0 ? 'sf-good' : v < 0 ? 'sf-bad' : '')

const LEVELS = ['低', '中', '高']
const SPEEDS = ['慢', '中', '快']
/** 精煉方式的等級（UEX：1–3）：產率、成本是低／中／高，速度是慢／中／快；其他數值照原樣 */
export function fmtRefineLevel(v, kind = 'yield') {
  if (v === null || v === undefined) return '—'
  return (kind === 'speed' ? SPEEDS : LEVELS)[v - 1] || String(v)
}
/** 等級的好壞（1 差 … 3 好）：成本是越低越好 */
export const levelClass = (v, kind) => {
  const good = kind === 'cost' ? 4 - v : v
  return good === 3 ? 'sf-good' : good === 1 ? 'sf-bad' : ''
}

/** 估算容量（UEX 回報的精煉站容量百分比，可以超過 100%） */
export function fmtCapacity(v) {
  return v === null || v === undefined ? '—' : `${Number(v.toFixed(1)).toLocaleString('en-US')}%`
}
