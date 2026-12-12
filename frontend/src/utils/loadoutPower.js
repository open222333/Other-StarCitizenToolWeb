// 配裝模擬的電源分配（pips）與訊號（EM／IR／截面）計算，見 components/LoadoutPowerCard.vue。
//
// 模型（用 scunpacked-data 的預設配裝驗證：281 艘太空船全部格數都開滿時，耗電、EM、IR、冷卻產量都跟資料集一致）：
//   - 每個耗電配件分 p 格電（0，或 Usage.Power 的最小～最大）；效率 f(p) = p / 最大格數 × 倍率(p)，
//     倍率看 power_ranges（分到 Start 格以上用那一段的 Modifier）
//   - 配件的 EM、耗冷卻、護盾回充、冷卻器產量都乘上 f(p)
//   - 武器共用一個電源池（ship.power.weapon_pool 格），實際耗電＝min(分到的格數, 全部武器耗電加總)
//   - 發電機的 EM＝每格 EM（發電機 EM 上限 ÷ 發電格數）× 已用格數
//   - 冷卻需求＝各配件耗冷卻＋已用電量；IR＝冷卻器 IR 上限加總 × 冷卻需求 ÷ 冷卻產量
//   - 最後乘上裝甲的訊號倍率（ship.power.signal）
//   - 護盾跟遊戲的電源畫面一樣只有一欄：運作中的產生器合成一個（格數相加，依上限比例分給每一個）
//   - 量子模式：護盾關閉、量子引擎開啟（量子引擎只算 EM 與冷卻，跟資料集一樣不佔電）
//   - 發電格數：資料集只有預設發電機的總格數，換發電機時依發電量比例換算（估算）
// 其他固定耗電者（飛控、維生…）用船的預設值，可以調格數，EM／冷卻依格數等比例。

import { sectionOf, walk } from './loadoutCalc.js'

/** 這裡自己算的類別；其餘照船的預設值當固定耗電者（MODELED 的類別在掛點樹裡找不到時也用預設值補） */
export const MODELED = new Set(['Shield', 'Cooler', 'Radar', 'WeaponGun', 'TractorBeam', 'WeaponMining', 'SalvageHead',
  'QuantumDrive'])

export const STATIC_LABEL = {
  Shield: '護盾', Cooler: '冷卻', Radar: '雷達', WeaponGun: '武器',
  FlightController: '推進器', LifeSupportGenerator: '維生', QuantumInterdictionGenerator: '量子干擾',
  EMP: 'EMP', TractorBeam: '牽引', TowingBeam: '拖曳', SalvageHead: '打撈', WeaponMining: '採礦',
}

/** 分到 p 格時的倍率 */
export function modifierAt(ranges, p) {
  let mod = 1
  for (const [start, m] of ranges || []) if (p >= start) mod = m
  return ranges?.length && p < ranges[0][0] ? ranges[0][1] : mod
}

/** 分到 p 格時的效率（0～1） */
export function efficiency(max, ranges, p) {
  if (!max) return 1
  if (p <= 0) return 0
  return (Math.min(p, max) / max) * modifierAt(ranges, p)
}

const usage = it => it?.stats?.power_use || [0, 0]

/**
 * 這艘船目前配裝的耗電者清單。
 * kind：shield／weapons／cooler／radar／utility／quantum／static；每個 { key, kind, label, min, max, step, items… }
 * off：關掉電源的武器格（Set，槽位 id）
 */
export function consumers(ship, slots, itemOf, mode = 'scm', off = null) {
  const out = []
  const shields = []
  const radars = []
  const weapons = []
  walk(slots, (n, root) => {
    const it = itemOf(n.item)
    if (!it) return
    if (it.type === 'Missile' || it.type === 'Bomb') return false
    if (it.type === 'WeaponGun') {
      // off：關掉電源的武器格（槽位 id），不耗電、不算進武器電源池
      if (!off?.has(n.id)) weapons.push(it)
      return
    }
    const [min, max] = usage(it)
    const base = { key: n.id, item: it, min: Math.ceil(min || 0), max: Math.round(max || 0) }
    if (it.type === 'Shield') shields.push(base)
    else if (it.type === 'Cooler') out.push({ ...base, kind: 'cooler' })
    // 雷達：不耗電的（例如 MOLE 駕駛艙的假雷達 RADR_S02_Fake）不列；好幾個就合成一欄（同護盾）
    else if (it.type === 'Radar') { if (base.max > 0) radars.push(base) }
    else if (it.type === 'QuantumDrive') out.push({ ...base, kind: 'quantum', min: 0, max: 0, fixed: true })
    else if (['TractorBeam', 'WeaponMining', 'SalvageHead'].includes(it.type) && max) {
      out.push({ ...base, kind: 'utility', section: sectionOf(root, itemOf) })
    }
  })
  // 同時運作的護盾有上限，取最強的幾個（跟 loadoutCalc.summarize 一樣）
  shields.sort((a, b) => (b.item.stats?.hp || 0) - (a.item.stats?.hp || 0))
  const active = ship?.shield_slots > 0 ? shields.slice(0, ship.shield_slots) : shields
  // 遊戲的電源畫面護盾只有一欄：運作中的護盾產生器合成一個耗電者（格數相加，分到的格數依各自上限比例分給每一個，
  // 見 consumerLoad）；parts 是每一個產生器（key＝掛點 id，護盾回充打折用）
  const list = []
  if (active.length) {
    list.push({ key: 'shield', kind: 'shield', item: active.length === 1 ? active[0].item : null,
      items: active.map(s => s.item), parts: active,
      min: active.reduce((a, s) => a + s.min, 0), max: active.reduce((a, s) => a + s.max, 0) })
  }
  if (radars.length === 1) list.push({ ...radars[0], kind: 'radar' })
  else if (radars.length > 1) {
    list.push({ key: 'radar', kind: 'radar', item: null, items: radars.map(r => r.item), parts: radars,
      min: radars.reduce((a, r) => a + r.min, 0), max: radars.reduce((a, r) => a + r.max, 0) })
  }
  const wSum = weapons.reduce((a, it) => a + (usage(it)[1] || 0), 0)
  const pool = ship?.power?.weapon_pool > 0 ? ship.power.weapon_pool : Math.ceil(wSum)
  if (weapons.length) {
    list.push({ key: 'weapons', kind: 'weapons', min: 0, max: Math.min(pool, Math.max(1, Math.ceil(wSum))), items: weapons,
      draw: wSum, em: weapons.reduce((a, it) => a + (it.stats?.em || 0), 0),
      coolant: 0 })
  }
  list.push(...out)
  // 掛點樹裡算得到的類別
  const found = new Set(list.map(c => ({ weapons: 'WeaponGun', shield: 'Shield', radar: 'Radar' })[c.kind] || c.item?.type).filter(Boolean))
  for (const [group, v] of Object.entries(ship?.power?.groups || {})) {
    if (!v.power && !v.em && !v.coolant) continue
    if (MODELED.has(group) && (found.has(group) || group === 'QuantumDrive')) continue
    list.push({ key: `static:${group}`, kind: 'static', group, label: STATIC_LABEL[group] || group,
      min: 0, max: Math.round(v.power), em: v.em, coolant: v.coolant })
  }
  // 戰鬥模式量子引擎關閉；量子模式護盾關閉
  const offKind = mode === 'quantum' ? 'shield' : 'quantum'
  for (const c of list) {
    if (c.kind === offKind) c.off = true
  }
  // 照遊戲電源畫面的順序：武器 → 推進器 → 護盾 → 量子 → 雷達 → 維生 → 冷卻（每個一欄）→ 其他
  return list.map((c, i) => ({ c, i })).sort((a, b) => columnRank(a.c) - columnRank(b.c) || a.i - b.i).map(x => x.c)
}

const COLUMN_ORDER = ['weapons', 'FlightController', 'shield', 'quantum', 'radar', 'LifeSupportGenerator', 'cooler', 'utility']
/** 電源欄的排序位置（遊戲內順序，見 COLUMN_ORDER；其餘固定耗電者排最後） */
export function columnRank(c) {
  const i = COLUMN_ORDER.indexOf(c.kind === 'static' ? c.group : c.kind)
  return i === -1 ? COLUMN_ORDER.length : i
}

/** 一個耗電者分 p 格時的耗電、EM、耗冷卻、效率 */
export function consumerLoad(c, p) {
  if (c.off) return { power: 0, em: 0, coolant: 0, eff: 0 }
  if (c.kind === 'quantum') {
    // 量子引擎：只算 EM 與冷卻（不佔電，跟資料集一致）
    return { power: 0, em: c.item.stats?.em || 0, coolant: c.item.stats?.coolant_use?.[1] || 0, eff: 1 }
  }
  if (c.kind === 'weapons') {
    const draw = Math.min(p, c.draw)
    const ratio = c.draw ? draw / c.draw : 0
    return { power: draw, em: c.em * ratio, coolant: 0, eff: ratio }
  }
  if (c.parts) {          // 合成的一欄（護盾、雷達）
    const out = { power: Math.min(p, c.max), em: 0, coolant: 0, eff: 0 }
    for (const part of partShares(c, p)) {
      const s = part.item.stats || {}
      out.em += (s.em || 0) * part.eff
      out.coolant += (s.coolant_use?.[1] || 0) * part.eff
      out.eff += part.eff * (c.max ? part.max / c.max : 1 / c.parts.length)
    }
    return out
  }
  if (c.kind === 'static') {
    const ratio = c.max ? Math.min(p, c.max) / c.max : 1
    return { power: Math.min(p, c.max), em: c.em * ratio, coolant: c.coolant * ratio, eff: ratio }
  }
  const s = c.item.stats || {}
  const eff = efficiency(c.max, s.power_ranges, p)
  const coolant = c.kind === 'cooler' ? 0 : (s.coolant_use?.[1] || 0) * eff
  return { power: Math.min(p, c.max), em: (s.em || 0) * eff, coolant, eff }
}

/** 合成的一欄（護盾、雷達）分到 p 格時，每個產生器分到的格數（依各自上限的比例）與效率：[{ key, item, max, pips, eff }] */
export function partShares(c, p) {
  return (c.parts || []).map(part => {
    const share = c.max ? Math.min(p, c.max) * part.max / c.max : 0
    return { key: part.key, item: part.item, max: part.max, pips: share,
      eff: efficiency(part.max, part.item.stats?.power_ranges, share) }
  })
}

/** 合法的格數：0，或最小～最大之間 */
export function clampPips(c, p) {
  if (c.fixed || c.off) return 0
  if (p <= 0) return 0
  return Math.max(c.min || 1, Math.min(c.max, Math.round(p)))
}

/** 發電格數：預設發電機的總格數 × 目前發電量 ÷ 預設發電量。
 *  發電機的物品資料查不到時退回船的預設格數：預設發電機都查不到就直接用 ship.power.gen；
 *  某一格換上的發電機查不到，那一格當成還是預設發電機（不會因為資料缺漏變成 0 格）。 */
export function generation(ship, slots, defaults, itemOf) {
  const gen = ship?.power?.gen || 0
  const genOf = id => {
    const it = id ? itemOf(id) : null
    return it?.type === 'PowerPlant' ? it.stats?.power_gen || 0 : 0
  }
  const base = Object.values(defaults || {}).reduce((a, id) => a + genOf(id), 0)
  if (!base) return gen
  let cur = 0
  walk(slots, n => {
    if (!n.item) return
    const def = defaults?.[n.id]
    // 查不到的物品：如果這一格預設是發電機，用預設發電機的發電量
    cur += itemOf(n.item) ? genOf(n.item) : genOf(def)
  })
  return Math.round(gen * cur / base)
}

/** 自動分配：固定耗電者開滿，其餘先給最小值，剩下的格數輪流加（護盾 → 武器 → 冷卻 → 雷達 → 其他） */
export function autoAllocate(list, gen, keep = {}) {
  // keep：要保留的格數（例如換配件時沒動到的那幾個），其餘重新分
  const pips = {}
  const ORDER = ['shield', 'weapons', 'cooler', 'radar', 'utility']
  let used = 0
  for (const c of list) {
    if (c.off || c.fixed) { pips[c.key] = 0; continue }
    if (c.key in keep) pips[c.key] = clampPips(c, keep[c.key])
    else if (c.kind === 'static') pips[c.key] = c.max
    // 武器先給到全部武器的耗電量（再多也用不到），其餘先給最小值
    else if (c.kind === 'weapons') pips[c.key] = Math.min(c.max, Math.ceil(c.draw))
    else pips[c.key] = c.min || 0
    used += consumerLoad(c, pips[c.key]).power
  }
  const growable = list.filter(c => !c.off && !c.fixed && c.kind !== 'static' && !(c.key in keep))
    .sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind))
  let changed = true
  while (changed) {
    changed = false
    for (const c of growable) {
      const p = pips[c.key]
      if (p >= c.max) continue
      const next = clampPips(c, p + 1)
      const extra = consumerLoad(c, next).power - consumerLoad(c, p).power
      if (used + extra > gen + 1e-9) continue
      pips[c.key] = next
      used += extra
      changed = true
    }
  }
  // 固定耗電者開滿、保留的格數加起來就可能超過（例如換了發電量較小的發電機）：從優先度低的往下扣
  return fitToGen(list, pips, gen)
}

/** 已用電量（格數換算成實際耗電，武器池等規則見 consumerLoad） */
export function usedPower(list, pips) {
  return list.reduce((a, c) => a + consumerLoad(c, pips[c.key] ?? 0).power, 0)
}

/** 超過發電量時從優先度低的往下扣（其他 → 雷達 → 冷卻 → 武器 → 護盾 → 固定耗電者），一次扣一格，
 *  扣到最小值以下就整個關掉，直到不超過發電量。電力永遠不會超出。 */
export function fitToGen(list, pips, gen) {
  const out = { ...pips }
  const CUT = ['utility', 'quantum', 'radar', 'cooler', 'weapons', 'shield', 'static']
  const order = list.filter(c => !c.off && !c.fixed)
    .sort((a, b) => CUT.indexOf(a.kind) - CUT.indexOf(b.kind))
  let used = usedPower(list, out)
  while (used > gen + 1e-9) {
    const c = order.find(x => (out[x.key] ?? 0) > 0)
    if (!c) break
    const p = out[c.key]
    out[c.key] = p - 1 < (c.min || 1) ? 0 : p - 1
    used = usedPower(list, out)
  }
  return out
}

/** 手動設定某一格：超過剩下的電力就自動降到放得下的最大格數（放不下最小值就維持原本的格數） */
export function setWithinGen(list, pips, key, want, gen) {
  const c = list.find(x => x.key === key)
  if (!c) return pips
  const others = usedPower(list.filter(x => x.key !== key), pips)
  let p = clampPips(c, want)
  while (p > 0 && others + consumerLoad(c, p).power > gen + 1e-9) {
    p = p - 1 < (c.min || 1) ? 0 : p - 1
  }
  if (p === 0 && want > 0) return pips   // 連最小值都放不下：不動
  return { ...pips, [key]: p }
}

/** 盡量開滿：依優先度（固定耗電者 → 護盾 → 武器 → 冷卻 → 雷達 → 其他）一個一個開到最大，
 *  電力不夠的開到放得下的格數為止；不會超出發電量 */
export function maxAllocate(list, gen = Infinity) {
  const ORDER = ['static', 'shield', 'weapons', 'cooler', 'radar', 'utility', 'quantum']
  const pips = Object.fromEntries(list.map(c => [c.key, 0]))
  const order = list.filter(c => !c.off && !c.fixed).sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind))
  for (const c of order) {
    let p = c.max
    const others = usedPower(list, pips)
    while (p > 0 && others + consumerLoad(c, p).power > gen + 1e-9) p = p - 1 < (c.min || 1) ? 0 : p - 1
    pips[c.key] = p
  }
  return pips
}

/** 依目前的格數算出電力、冷卻、訊號 */
export function powerSummary(ship, list, pips, gen, ppEmMax) {
  let used = 0
  let em = 0
  let coolUsed = 0
  let coolGen = 0
  let irMax = 0
  const loads = {}
  const emBy = {}
  for (const c of list) {
    const p = pips[c.key] ?? 0
    const l = consumerLoad(c, p)
    loads[c.key] = { ...l, pips: p }
    used += l.power
    em += l.em
    coolUsed += l.coolant
    const g = c.kind === 'static' ? c.label : c.kind
    emBy[g] = (emBy[g] || 0) + l.em
    if (c.kind === 'cooler' && !c.off) {
      coolGen += (c.item.stats?.coolant_gen || 0) * l.eff
      irMax += c.item.stats?.ir || 0
    }
  }
  // 發電機：每格 EM（發電機 EM 上限 ÷ 發電格數）× 已用格數
  const ppEm = gen ? (ppEmMax || 0) / gen * used : 0
  em += ppEm
  emBy.power = ppEm
  coolUsed += used                          // 發電機本身的冷卻需求＝已用電量
  const sig = ship?.power?.signal || { em: 1, ir: 1, cs: 1 }
  const ir = coolGen ? irMax * coolUsed / coolGen : 0
  const cs = Math.max(...(ship?.cross_section || [0]).map(v => v || 0)) * (sig.cs ?? 1)
  return {
    gen, used, free: gen - used, over: used > gen + 1e-9, loads,
    coolUsed, coolGen, coolPct: coolGen ? coolUsed / coolGen : 0, coolShort: coolUsed > coolGen + 1e-9,
    em: em * (sig.em ?? 1), ir: ir * (sig.ir ?? 1), cs, emBy,
  }
}

/** 發電機 EM 上限加總（目前配裝） */
export function powerPlantEm(slots, itemOf) {
  let sum = 0
  walk(slots, n => { const it = itemOf(n.item); if (it?.type === 'PowerPlant') sum += it.stats?.em || 0 })
  return sum
}
