// 礦物的售價（原礦／精煉品各自能賣的終端）、精煉產量加成、精煉方式、精煉試算 —— 工具箱「礦物回波」的礦物卡片
// （components/MiningLookup.vue）與資料庫「礦物」的「售價」「精煉」視窗（components/MineralDatabase.vue）共用一份。
//
//   const market = useMineralMarket(fetcher)   // 在 setup 裡呼叫（用到 useTableSort、effectScope）
//   market.loadRefinery()                       // 精煉資料（UEX：產量加成、方式、估算容量），整份只載一次
//   market.loadSellFor([group])                 // 這幾種礦物的售價（查過的留著）
//   <MineralSellPanel :market="market" :group="g" />    // 售價
//   <MineralRefinePanel :market="market" :group="g" />  // 產量加成＋精煉方式＋精煉試算
//
// group 是一種礦物：{ resource_key, resource_name（英文）, uex: { id, code, raw_id, raw_code, is_raw } }。
// 回傳的是普通物件（不是 reactive）：元件裡解構出來，ref 在範本裡才會自動解開。
import { computed, effectScope, onScopeDispose, reactive, ref } from 'vue'
import { useTableSort } from '@/composables/useTableSort'
import { getJson } from '@/utils/getJson'
import { loadLocationZh } from '@/utils/uexCommodity'
import { mineralBaseName } from '@/utils/miningSignature'

export function useMineralMarket(fetcher) {
  // 精煉站產量加成（UEX）：[{base, commodity, terminal, place, system, value, week, month}]，base＝去掉 (Ore)／(Raw) 的小寫名稱
  const refineryYields = ref([])
  // 精煉方式清單（UEX）：[{id, name, code, ratings: {yield, cost, speed}}]，ratings 是等級不是實際數值
  const refineryMethodList = ref([])
  // 精煉站估算容量（UEX）：[{terminal, place, system, capacity_pct}]
  const refineryCapacities = ref([])
  // 精煉方式（玩家回報紀錄彙整）：[{base, commodity, method, samples, yield_pct, cost_per_scu, minutes_per_scu}]
  const refineryMethodRows = ref([])
  const refineryVersion = ref('')
  const refineryLoading = ref(false)
  let refineryPromise = null

  /** 精煉資料（產量加成、方式、估算容量）整份只載一次；回傳 promise。 */
  function loadRefinery() {
    if (refineryPromise) return refineryPromise
    refineryLoading.value = true
    refineryPromise = (async () => {
      try {
        const [yieldRes, methodRes, capRes] = await Promise.all([
          fetcher('/mining/refinery-yields'),
          fetcher('/mining/refinery-methods'),
          fetcher('/mining/refinery-capacities'),
        ])
        const methodData = methodRes ? await methodRes.json().catch(() => null) : null
        refineryMethodRows.value = methodData?.success ? (methodData.data?.rows || []) : []
        refineryMethodList.value = methodData?.success ? (methodData.data?.methods || []) : []
        refineryVersion.value = methodData?.success ? (methodData.data?.version || '') : ''
        const capData = capRes ? await capRes.json().catch(() => null) : null
        refineryCapacities.value = capData?.success ? (capData.data || []) : []
        const yieldData = yieldRes ? await yieldRes.json().catch(() => null) : null
        refineryYields.value = yieldData?.success ? (yieldData.data || []) : []
        loadLocationZh(refineryYields.value.flatMap(y => [y.terminal, y.place, y.system]))
      } finally {
        refineryLoading.value = false
      }
    })()
    return refineryPromise
  }

  // ── 精煉產量加成：用礦物英文名去掉 (Ore)／(Raw)／Raw 前綴後對 UEX 商品名稱（後端 base 欄位同規則）──
  // ── 售價（UEX）：礦物關聯到的精煉品（uex.id）與原礦（uex.raw_id）在各終端的賣價 ──────────
  //    要顯示時才查（loadSellFor；GET /mining/sell-prices，一次最多 20 種），查過的留著
  const SELL_PREVIEW = 5
  const SELL_BATCH = 20
  const sellPrices = reactive({})      // commodity id → rows（undefined＝還沒查、null＝查詢中）
  const sellOpen = reactive({})
  const sellSort = useTableSort(null, { key: 'price', dir: 'desc' })
  function sellSections(group) {
    const u = group.uex
    if (!u) return []
    const out = []
    if (u.id) out.push({ id: String(u.id), label: u.is_raw ? '原礦' : '精煉品', code: u.code })
    if (u.raw_id && String(u.raw_id) !== String(u.id)) out.push({ id: String(u.raw_id), label: '原礦', code: u.raw_code })
    return out.map(s => ({ ...s, loading: !Array.isArray(sellPrices[s.id]), rows: sellPrices[s.id] || [] }))
  }
  function sellRows(section) {
    const rows = sellSort.sortList(section.rows)
    return sellOpen[section.id] ? rows : rows.slice(0, SELL_PREVIEW)
  }
  async function loadSellPrices(ids) {
    const todo = ids.filter(id => sellPrices[id] === undefined)
    if (!todo.length) return
    todo.forEach(id => { sellPrices[id] = null })
    for (let i = 0; i < todo.length; i += SELL_BATCH) {
      const chunk = todo.slice(i, i + SELL_BATCH)
      const { ok, data } = await getJson(fetcher, `/mining/sell-prices?${chunk.map(id => `id=${encodeURIComponent(id)}`).join('&')}`)
      for (const id of chunk) {
        sellPrices[id] = (ok ? (data?.[id] || []) : []).map(r => ({
          key: r.terminal?.id || r.terminal?.name, name: r.terminal?.name || '—', place: r.terminal?.place,
          system: r.terminal?.star_system, price: r.price_sell, date: r.date_modified,
        }))
        loadLocationZh(sellPrices[id].flatMap(r => [r.name, r.place, r.system]))
      }
    }
  }
  function fmtPrice(v) {
    return v === null || v === undefined ? '—' : Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 })
  }
  function fmtDate(ts) {
    const n = Number(ts)
    if (!n) return '—'
    const d = new Date(n * 1000)
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  }

  const REFINERY_PREVIEW = 5
  const refineryOpen = reactive({})
  // 估算容量用終端名稱（不分大小寫）對上精煉站
  const capacityByTerminal = computed(() => {
    const map = new Map()
    for (const c of refineryCapacities.value) if (c.terminal) map.set(c.terminal.toLowerCase(), c.capacity_pct)
    return map
  })
  const refineryByBase = computed(() => {
    const map = new Map()
    for (const y of refineryYields.value) {
      if (!map.has(y.base)) map.set(y.base, [])
      map.get(y.base).push({
        ...y, week: y.week ?? null, month: y.month ?? null,
        capacity: capacityByTerminal.value.get((y.terminal || '').toLowerCase()) ?? null,
      })
    }
    return map
  })
  // 近 7／30 天、估算容量：整份資料都沒有就整欄不顯示
  const refineryHasTrend = computed(() => refineryYields.value.some(y => (y.week ?? null) !== null || (y.month ?? null) !== null))
  const refineryHasCapacity = computed(() => refineryCapacities.value.length > 0)
  function refineryFor(group) {
    return refineryByBase.value.get(mineralBaseName(group.resource_name)) || []
  }
  const refinerySort = useTableSort(null, { key: 'value', dir: 'desc' })
  function refineryRows(group) {
    const rows = refinerySort.sortList(refineryFor(group))
    return refineryOpen[group.resource_key] ? rows : rows.slice(0, REFINERY_PREVIEW)
  }
  function toggleRefinery(group) {
    refineryOpen[group.resource_key] = !refineryOpen[group.resource_key]
  }
  const methodByBase = computed(() => {
    const map = new Map()
    for (const m of refineryMethodRows.value) {
      if (!map.has(m.base)) map.set(m.base, [])
      map.get(m.base).push(m)
    }
    return map
  })
  function methodsFor(group) {
    return methodByBase.value.get(mineralBaseName(group.resource_name)) || []
  }
  // 方式評等：方式名稱（小寫）→ {yield, cost, speed}
  const methodRatings = computed(() => {
    const map = new Map()
    for (const m of refineryMethodList.value) map.set(m.name.toLowerCase(), m.ratings || {})
    return map
  })
  // 卡片的精煉方式表：UEX 全部方式（含等級）＋這種礦物的玩家紀錄（有就帶數值，沒有就 —）
  function methodTable(group) {
    const stats = new Map(methodsFor(group).map(m => [m.method.toLowerCase(), m]))
    const names = [...refineryMethodList.value.map(m => m.name), ...methodsFor(group).map(m => m.method)]
    const seen = new Set()
    const rows = []
    for (const name of names) {
      const k = name.toLowerCase()
      if (seen.has(k)) continue
      seen.add(k)
      const r = methodRatings.value.get(k) || {}
      const st = stats.get(k)
      rows.push({
        method: name, r_yield: r.yield ?? null, r_cost: r.cost ?? null, r_speed: r.speed ?? null,
        yield_pct: st?.yield_pct ?? null, cost_per_scu: st?.cost_per_scu ?? null,
        minutes_per_scu: st?.minutes_per_scu ?? null, samples: st?.samples ?? 0,
      })
    }
    return rows
  }
  const methodSort = useTableSort(null, { key: 'r_yield', dir: 'desc' })
  // 等級顯示：整份方式資料的等級都是 1–5 的整數就用 ★，否則一律顯示數字
  const levelAsStars = computed(() => {
    const vals = refineryMethodList.value.flatMap(m => Object.values(m.ratings || {}))
    return vals.length > 0 && vals.every(v => Number.isInteger(v) && v >= 1 && v <= 5)
  })
  function fmtLevel(v) {
    if (v === null || v === undefined) return '—'
    return levelAsStars.value ? '★'.repeat(v) : Number(v).toLocaleString('en-US')
  }

  // ── 精煉試算（每張礦物卡片各自一組）：選精煉站、方式，輸入原礦量 ──────────────
  //    產出 = 原礦量 × 方式產出率 ×（1 + 站點加成）；成本、時間 = 原礦量 × 每 SCU 平均（站點不影響）
  //    沒選過就用「產出率最高的方式」＋「加成最高的站」；選過的存在 refineState[base]
  //    預估收入＝產出 × 精煉品最高賣價、利潤＝收入 − 成本，對照「直接賣原礦」＝原礦量 × 原礦最高賣價
  //    這種礦沒有玩家紀錄的產出率時（mode 'ranked'），只列站點 × 方式的推薦排序，不算 SCU
  const REFINE_SLIDER_MAX = 1000
  const REFINE_QTY_MAX = 100000
  const COMBO_PREVIEW = 10
  const REFINE_DEFAULT_QTY = 100
  const refineState = reactive({})
  function setRefine(base, patch) {
    refineState[base] = { ...(refineState[base] || {}), ...patch }
  }
  const comboSort = useTableSort(null, { key: 'output', dir: 'desc' })

  function calcRefine(qty, method, bonus) {
    return {
      output: qty * (method.yield_pct / 100) * (1 + (bonus || 0) / 100),
      cost: method.cost_per_scu !== null ? qty * method.cost_per_scu : null,
      minutes: method.minutes_per_scu !== null ? qty * method.minutes_per_scu : null,
    }
  }
  // 推薦組合（沒有玩家紀錄時）：站點加成高 → 產率等級高 → 成本等級低 → 速度等級高
  function rankCombos(stations, methods) {
    const desc = (a, b) => (b ?? -Infinity) - (a ?? -Infinity)
    const asc = (a, b) => (a ?? Infinity) - (b ?? Infinity)
    const out = []
    for (const s of (stations.length ? stations : [{ terminal: '', value: null }])) {
      for (const m of (methods.length ? methods : [{ method: '', r_yield: null, r_cost: null, r_speed: null }])) {
        out.push({ station: s.terminal, bonus: s.value, method: m.method, r_yield: m.r_yield, r_cost: m.r_cost, r_speed: m.r_speed })
      }
    }
    return out.sort((a, b) => desc(a.bonus, b.bonus) || desc(a.r_yield, b.r_yield) || asc(a.r_cost, b.r_cost)
      || desc(a.r_speed, b.r_speed) || a.station.localeCompare(b.station) || a.method.localeCompare(b.method))
  }
  // 某個 UEX 商品 id 的最高賣價（還沒查到或沒有就是 null）
  function bestSellPrice(id) {
    const rows = id ? sellPrices[String(id)] : null
    if (!Array.isArray(rows)) return null
    const prices = rows.map(r => Number(r.price)).filter(v => Number.isFinite(v) && v > 0)
    return prices.length ? Math.max(...prices) : null
  }
  // 收入／利潤（精煉後賣最高價）vs 直接賣原礦（最高價），較多的標出來
  function calcProfit(group, qty, result) {
    const u = group.uex || {}
    const refinedPrice = u.id && !u.is_raw ? bestSellPrice(u.id) : null
    const rawPrice = bestSellPrice(u.is_raw ? u.id : u.raw_id)
    const income = refinedPrice !== null ? result.output * refinedPrice : null
    const profit = income !== null && result.cost !== null ? income - result.cost : null
    const raw = rawPrice !== null ? qty * rawPrice : null
    const refineNet = profit ?? income
    let better = ''
    if (refineNet !== null && raw !== null) better = refineNet >= raw ? 'refine' : 'raw'
    return { income, profit, raw, better }
  }
  // base＝mineralBaseName；methods／stations 是排好序的靜態資料、allMethods＝methodTable（都由 card() 快取傳進來）
  function refineView(group, { base, methods, stations, allMethods }) {
    const st = refineState[base] || {}
    const method = methods.some(m => m.method === st.method) ? st.method : (methods[0]?.method || '')
    const station = st.station === '' || stations.some(y => y.terminal === st.station) ? st.station : (stations[0]?.terminal || '')
    const qty = st.qty ?? REFINE_DEFAULT_QTY
    const picked = methods.find(m => m.method === method)
    const result = picked ? calcRefine(qty, picked, stations.find(y => y.terminal === station)?.value) : null
    const combos = []
    for (const s of (stations.length ? stations : [{ terminal: '', value: 0 }])) {
      for (const m of methods) combos.push({ station: s.terminal, bonus: s.value, method: m.method, ...calcRefine(qty, m, s.value) })
    }
    const sortedCombos = comboSort.sortList(combos)
    const open = !!st.open
    const mode = methods.length ? 'numeric' : (stations.length || allMethods.length ? 'ranked' : '')
    const ranked = mode === 'ranked' ? rankCombos(stations, allMethods) : []
    return { base, mode, methods, stations, method, station, qty, result, combos, open,
      profit: result ? calcProfit(group, qty, result) : null,
      comboRows: open ? sortedCombos : sortedCombos.slice(0, COMBO_PREVIEW),
      ranked, rankedRows: open ? ranked : ranked.slice(0, COMBO_PREVIEW) }
  }


  /** 這幾種礦物的售價（原礦＋精煉品；查過的不重查） */
  function loadSellFor(groups) {
    return loadSellPrices((groups || []).flatMap(g => sellSections(g).map(s => s.id)))
  }

  // ── 每種礦物一組 computed（只在自己的依賴變了才重算：拉原礦量的拉條只重算那一種的試算）──
  const cardScope = effectScope()
  onScopeDispose(() => cardScope.stop())
  const cardCache = new Map()   // resource_key → { group, view }
  function card(group) {
    const hit = cardCache.get(group.resource_key)
    if (hit && hit.group === group) return hit.view
    const view = cardScope.run(() => {
      const base = mineralBaseName(group.resource_name)
      const methods = computed(() => methodsFor(group))
      const refinery = computed(() => refineryFor(group))
      const table = computed(() => methodTable(group))
      const yieldMethods = computed(() => methods.value.filter(m => m.yield_pct !== null).slice().sort((a, b) => b.yield_pct - a.yield_pct))
      const stations = computed(() => refinery.value.slice().sort((a, b) => b.value - a.value))
      return reactive({
        base,
        sell: computed(() => sellSections(group)),
        refinery,
        refineryRows: computed(() => refineryRows(group)),
        methods,
        methodTable: table,
        methodRows: computed(() => methodSort.sortList(table.value)),
        refine: computed(() => refineView(group, { base, methods: yieldMethods.value, stations: stations.value, allMethods: table.value })),
      })
    })
    cardCache.set(group.resource_key, { group, view })
    return view
  }

  function clampRefineQty(value) {
    const v = Number(value)
    if (Number.isNaN(v) || v < 0) return 0
    return Math.min(REFINE_QTY_MAX, v)
  }
  function fmtScu(v) {
    if (v === null || v === undefined) return '—'
    return Number(v.toFixed(2)).toLocaleString('en-US')
  }
  function fmtDuration(minutes) {
    if (minutes === null || minutes === undefined) return '—'
    if (minutes < 1) return `${Math.round(minutes * 60)} 秒`
    if (minutes < 60) return `${Math.round(minutes)} 分`
    const h = Math.floor(minutes / 60)
    return `${h} 時 ${Math.round(minutes - h * 60)} 分`
  }
  function fmtMinutes(m) {
    if (m === null || m === undefined) return '—'
    return m < 1 ? `${Math.round(m * 60)} 秒` : `${Number(m.toFixed(1))} 分`
  }

  function fmtYield(v) {
    if (v === null || v === undefined) return '—'
    return `${v > 0 ? '+' : ''}${Number(v.toFixed(1))}%`
  }


  function fmtInt(v) {
    if (v === null || v === undefined) return '—'
    return Math.round(v).toLocaleString('en-US')
  }

  return {
    loadRefinery, refineryLoading, refineryVersion, refineryHasTrend, refineryHasCapacity,
    loadSellFor, sellOpen, sellSort, sellRows, SELL_PREVIEW,
    refineryOpen, refinerySort, toggleRefinery, REFINERY_PREVIEW,
    methodSort, fmtLevel,
    refineState, setRefine, comboSort, clampRefineQty, REFINE_SLIDER_MAX, REFINE_QTY_MAX, COMBO_PREVIEW,
    card, fmtPrice, fmtDate, fmtInt, fmtYield, fmtScu, fmtDuration, fmtMinutes,
  }
}
