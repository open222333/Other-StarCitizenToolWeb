// 礦物 → 哪裡挖得到：礦床成分（/mining/deposits）＋採礦區（/mining/locations）合起來算。
// 資料庫「礦物」（components/MineralDatabase.vue）、「星圖」的礦物產地（StarMapDatabase.vue）共用；資料整站只載一次。
import { ref } from 'vue'
import { getJson } from '@/utils/getJson'
import { onceLoader } from '@/utils/onceLoader'

export const miningDeposits = ref([])
export const miningLocations = ref([])
export const loadMining = onceLoader(async (fetcher) => {
  const [d, l] = await Promise.all([getJson(fetcher, '/mining/deposits'), getJson(fetcher, '/mining/locations')])
  if (!d.ok || !l.ok) return false
  miningDeposits.value = d.data || []
  miningLocations.value = l.data || []
  return true
})

/** 地點的礦床群組 → 採集方式（其餘群組：打撈、殘骸、化石、戰利品箱不列） */
export const MINING_METHODS = [
  { key: 'ship', label: '船載採礦', re: /^spaceship/i },
  { key: 'vehicle', label: '地面載具', re: /^groundvehicle/i },
  { key: 'fps', label: '手持採礦', re: /^fps/i },
  { key: 'harvest', label: '採集', re: /^(ha(r)?vestables?|plants?)$/i },
]
export const miningMethodOf = group => MINING_METHODS.find(m => m.re.test(group || ''))?.key || ''
export const miningMethodLabel = k => MINING_METHODS.find(m => m.key === k)?.label || k

const TYPE_LABEL = { planet: '行星', moon: '衛星', lagrange: '拉格朗日點', belt: '小行星帶', cluster: '小行星群',
  cave: '洞穴', special: '特殊地點' }
export const miningPlaceType = t => (t ? TYPE_LABEL[t] || t : '—')

/** 採礦區實際涵蓋的地點 [{ name, name_zh, type, system, system_key, points }]（後端 src/models/mining_places.py） */
export const placesOf = loc => (loc.places?.length ? loc.places
  : [{ name: loc.location_name, name_zh: loc.location_name_zh, type: loc.location_type, system: loc.system, points: [] }])

// 遊戲資料裡還沒補名稱的會是 <= PLACEHOLDER =>，改用 key
const realName = s => (s && !s.includes('<=') ? s : '')
const mineralOf = (key, p) => ({ key, name: realName(p.resource_name) || key.replace(/_/g, ' '), name_zh: p.resource_name_zh || '',
  uex_code: p.uex?.code || '', uex: p.uex || null, occ: new Map() })

/**
 * 每種礦物一筆 { key, name, name_zh, uex_code, uex, all }；all＝出現的地方（同一個地點、同一種採集方式合成一筆：
 * 含量取最大範圍、出現率取最高）[{ key, system, system_key, name, name_zh, type, points, method, deposits, min, max, chance }]
 */
export function buildMinerals(deposits, locations) {
  const depById = new Map(deposits.map(d => [d._id, d]))
  const byKey = new Map()
  for (const loc of locations) {
    const places = placesOf(loc)
    for (const g of loc.groups || []) {
      const method = miningMethodOf(g.group_name)
      if (!method) continue
      for (const dref of g.deposits || []) {
        const dep = depById.get(dref.resource_uuid)
        if (!dep) continue
        const depName = dep.deposit_name_zh || dep.deposit_name
        for (const p of dep.parts || []) {
          const key = p.resource_key || p.resource_name
          if (!key) continue
          if (!byKey.has(key)) byKey.set(key, mineralOf(key, p))
          const { occ } = byKey.get(key)
          const chance = (dref.relative_probability ?? 0) * (p.probability ?? 1)
          for (const place of places) {
            const okey = `${place.system}|${place.name}|${method}`
            let o = occ.get(okey)
            if (!o) {
              o = { ...place, key: okey, method, deposits: [], min: p.min_percentage, max: p.max_percentage, chance: 0 }
              occ.set(okey, o)
            }
            if (depName && !o.deposits.includes(depName)) o.deposits.push(depName)
            if (p.min_percentage != null && (o.min == null || p.min_percentage < o.min)) o.min = p.min_percentage
            if (p.max_percentage != null && (o.max == null || p.max_percentage > o.max)) o.max = p.max_percentage
            o.chance = Math.max(o.chance, chance)
          }
        }
      }
    }
  }
  // 有礦床、但沒放到任何地點的礦物（Carinite 等）：一樣列出來，產地空白
  for (const dep of deposits) {
    for (const p of dep.parts || []) {
      const key = p.resource_key || p.resource_name
      if (key && !byKey.has(key) && realName(p.resource_name)) byKey.set(key, mineralOf(key, p))
    }
  }
  return [...byKey.values()].map(({ occ, ...m }) => ({ ...m, all: [...occ.values()] }))
}

/** 礦物的產地 → 星圖標記；同一個地點好幾種採集方式合成一個，小行星帶的每個代表點各一個（key 第一個是 placeKey） */
export const placeKey = o => `${o.system_key || o.system}|${o.name}`
export function mineralMarkers(occurrences) {
  const byPlace = new Map()
  for (const o of occurrences) {
    if (!o.points?.length) continue
    const k = placeKey(o)
    if (!byPlace.has(k)) byPlace.set(k, { o, methods: new Set() })
    byPlace.get(k).methods.add(miningMethodLabel(o.method))
  }
  return [...byPlace].flatMap(([k, { o, methods }]) => o.points.map((p, i) => ({
    key: i ? `${k}#${i}` : k, p, system_key: o.system_key, name: o.name, label: o.name_zh || o.name,
    title: o.name_zh && o.name_zh !== o.name ? `${o.name_zh}（${o.name}）` : o.name,
    sub: [miningPlaceType(o.type), [...methods].join('、')].filter(Boolean).join(' · ') })))
}
