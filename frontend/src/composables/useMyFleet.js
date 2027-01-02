import { buyAreaCount, emptyBuyArea } from '@/utils/buyArea'
import { auecPerUsd, emptyVehicleRange, auecWithPlace, fmtAuec, fmtAuecPerUsd, fmtUsd, loadLocationZh, locationLabel, vehicleHasAny, vehicleInRanges, vehicleRangeCount } from '@/utils/uexCommodity'
import { computed, reactive, ref } from 'vue'
import { groupRoleOptions, manufacturerLabel, scuLabel, vehicleRoleLabel, vehicleSizeLabel, vehicleTypeLabel } from '@/utils/vehicle'
import { toast } from '@/utils/toast'
import { normTag } from '@/utils/tagColor'
import { useTableSort } from '@/composables/useTableSort'

/**
 * $p：用到的 MyPlayerView 其他狀態（getter，取用時才讀）：itemsVehActive、fleetDataOpen、isGuest、vehicleFacets、vehicleSizeOptions、manufacturerOptions、playerAuth、deletingKey、confirmDeleteKey
 */
export function useMyFleet($p) {
  const fleet            = ref([])
  const loadingFleet     = ref(false)
  const fleetLoaded      = ref(false)
  const fleetMaxQuantity = ref(99)
  const savingFleetId    = ref('')
  // 已經在我的艦隊裡的載具（登記船艦資料標「已登記」、不能再勾）
  const fleetVehicleUuids = computed(() => fleet.value.map(r => r.vehicle_uuid).filter(Boolean))
  const fleetShipCount   = computed(() => fleet.value.reduce((n, r) => n + (r.quantity || 0), 0))

  // 「艦隊」分頁頂端的共用搜尋（同一欄位取聯集、欄位之間 AND）：
  // 「我的艦隊」整份已載入，直接在前端篩；「批量登記」把同一組條件帶去後端查載具主檔。
  // 選項＝載具主檔的 facets（批量登記查得到的）再補上自己艦隊裡有、但主檔已下架的值。
  // 尺寸統一用字串比對（facets 跟後端 size_class 參數都是字串）。
  const myFleetQuery = ref('')
  // 取得方式：遊戲幣可買／可租（UEX 價格 vehicle.uex_price）、維克洛可換、官網商店販售中（vehicle.features），多選取聯集
  const myFleetAcquire = ref([])
  // 其他資料：有借用船／貨物網格／配裝資料（vehicle.features，多選取聯集）
  const myFleetFeatures = ref([])
  // 持有：'1' 已擁有、'0' 未擁有、'' 不限。資料庫 › 艦船、艦長室的「登記船艦資料」各記各的，
  // 都預設「未擁有」（已經登記的不用再看到；要看全部清掉就好）
  const myFleetOwned = ref('0')
  const fleetDataOwned = ref('0')
  // 搜尋卡上「持有」綁哪一個：登記視窗開著就是視窗的
  const fleetOwnedModel = computed({
    get: () => ($p.fleetDataOpen.value ? fleetDataOwned.value : myFleetOwned.value),
    set: (v) => { if ($p.fleetDataOpen.value) fleetDataOwned.value = v; else myFleetOwned.value = v },
  })
  // 每艘的標籤（只在我的艦隊）：有任一艘帶選到的任一個標籤就列出
  const myFleetTags = ref([])
  const fleetTagPresets = ref(['遊戲幣', '現金'])
  const fleetTagsPerUnit = ref(8)
  const fleetTagMaxLen = ref(20)
  // 勾選設定標籤（下面 batchFleetTag）：模式開關、勾選的登記 _id
  const fleetPicking = ref(false)
  const fleetPicked = ref(new Set())
  // 只顯示概念船（資料庫 › 艦船才有這個開關）
  const myFleetConceptOnly = ref(false)
  // 只看願望清單（資料庫 › 艦船、登記船艦資料）；打開時「持有」改成不限，已經有一艘、想再買的才不會被藏起來
  const myFleetWished = ref(false)
  function setFleetWished(on) {
    myFleetWished.value = on
    if (on) fleetOwnedModel.value = ''
  }
  // 購買地點（資料庫 › 艦船、登記船艦資料才有）：遊戲幣買得到的星系／行星／地點
  const myFleetBuy = ref(emptyBuyArea())
  const myFleetTypes = ref([])
  const myFleetSizes = ref([])
  const myFleetMfrs  = ref([])
  const myFleetRoles = ref([])
  // 價格（美金或遊戲幣）、貨物量（SCU）範圍；空字串＝不限
  const myFleetRange = reactive(emptyVehicleRange())
  const fleetRangeCount = computed(() => vehicleRangeCount(myFleetRange))
  // 只在其中一邊才有的條件：持有、概念船（資料庫 › 艦船）、標籤（我的艦隊）
  // 登記視窗跟資料庫 › 艦船一樣有「持有」「概念船」（視窗開著時以視窗為準）
  const dbMode = () => $p.fleetDataOpen.value || $p.itemsVehActive.value
  const ownedNow = () => ($p.isGuest.value ? '' : fleetOwnedModel.value)
  const wishedNow = () => !$p.isGuest.value && myFleetWished.value
  const modeCount = computed(() => (dbMode()
    ? (myFleetConceptOnly.value ? 1 : 0) + (ownedNow() ? 1 : 0) + (wishedNow() ? 1 : 0) + buyAreaCount(myFleetBuy.value)
    : myFleetTags.value.length))
  const fleetSheetCount = computed(() => myFleetAcquire.value.length + myFleetFeatures.value.length + myFleetTypes.value.length
    + myFleetSizes.value.length + myFleetMfrs.value.length + myFleetRoles.value.length + fleetRangeCount.value
    + modeCount.value)
  const myFleetHasFilter = computed(() => !!(myFleetQuery.value.trim() || myFleetAcquire.value.length
    || myFleetFeatures.value.length || modeCount.value
    || myFleetTypes.value.length
    || myFleetSizes.value.length || myFleetMfrs.value.length || myFleetRoles.value.length || fleetRangeCount.value
    || (dbMode() && myFleetConceptOnly.value)))
  const fleetFilters = computed(() => ({
    q: myFleetQuery.value.trim(), types: myFleetTypes.value, sizes: myFleetSizes.value,
    manufacturers: myFleetMfrs.value, roles: myFleetRoles.value, acquire: myFleetAcquire.value,
    features: myFleetFeatures.value,
    owned: dbMode() ? ownedNow() : '',
    wishlisted: dbMode() && wishedNow(),
    conceptOnly: dbMode() && myFleetConceptOnly.value,
    buyArea: dbMode() ? myFleetBuy.value : null,
    // 範圍條件整份複製（讀到每一層，拉條改了才會重新查）
    priceOn: [...myFleetRange.priceOn],
    price: Object.fromEntries(Object.entries(myFleetRange.price).map(([k, r]) => [k, { ...r }])),
    scu: { ...myFleetRange.scu },
  }))

  function fleetOptions(pick, label, sortKey = o => o.label, base = []) {
    const seen = new Map(base.map(o => [o.value, o]))
    for (const row of fleet.value) {
      const v = row.vehicle
      if (!v) continue
      const value = pick(v)
      if (value === null || value === undefined || value === '' || seen.has(value)) continue
      seen.set(value, { value, label: label(v) })
    }
    return [...seen.values()].sort((a, b) => {
      const x = sortKey(a), y = sortKey(b)
      return typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'zh-Hant')
    })
  }
  const TYPE_ORDER = ['ship', 'ground', 'gravlev']
  const myFleetTypeOptions = computed(() => fleetOptions(
    v => v.vehicle_type, v => vehicleTypeLabel(v.vehicle_type), o => TYPE_ORDER.indexOf(o.value),
    $p.vehicleFacets.value.types))
  const myFleetSizeOptions = computed(() => fleetOptions(
    v => (v.size_class === null || v.size_class === undefined ? '' : String(v.size_class)),
    v => vehicleSizeLabel(v.size_class), o => Number(o.value), $p.vehicleSizeOptions.value))
  const myFleetMfrOptions = computed(() => fleetOptions(
    v => v.manufacturer_code, v => manufacturerLabel(v.manufacturer_name, v.manufacturer_code),
    undefined, $p.manufacturerOptions.value))
  const myFleetRoleOptions = computed(() => groupRoleOptions(fleetOptions(
    v => v.role, v => vehicleRoleLabel(v.role, v.role_zh), undefined, $p.vehicleFacets.value.roles)))

  const filteredFleet = computed(() => {
    if (!myFleetHasFilter.value) return fleet.value
    const match = (selected, value) => !selected.length || selected.includes(value)
    const q = myFleetQuery.value.trim().toLowerCase()
    return fleet.value.filter(row => {
      const v = row.vehicle || {}
      if (q && ![row.name, v.name, v.name_zh, ...(row.unit_names || [])]
        .some(t => (t || '').toLowerCase().includes(q))) return false
      if (!vehicleHasAny(v, myFleetAcquire.value) || !vehicleHasAny(v, myFleetFeatures.value)) return false
      if (myFleetTags.value.length && !(row.unit_tags || []).some(tags => (tags || []).some(t => myFleetTags.value.includes(t)))) return false
      if (!vehicleInRanges(v, myFleetRange)) return false
      return match(myFleetTypes.value, v.vehicle_type)
        && match(myFleetSizes.value, v.size_class === null || v.size_class === undefined ? '' : String(v.size_class))
        && match(myFleetMfrs.value, v.manufacturer_code)
        && match(myFleetRoles.value, v.role)
    })
  })
  const myFleetSort = useTableSort(filteredFleet, { accessors: {
    name: r => r.vehicle?.name_zh || r.name,
    type: r => vehicleTypeLabel(r.vehicle?.vehicle_type) || null, size: r => r.vehicle?.size_class,
    manufacturer: r => manufacturerLabel(r.vehicle?.manufacturer_name, r.vehicle?.manufacturer_code) || null,
    role: r => vehicleRoleLabel(r.vehicle?.role, r.vehicle?.role_zh) || null,
    loadouts: r => r.loadout_links?.length || 0,
    cargo: r => r.vehicle?.cargo_capacity_scu || 0,
    usd: r => r.vehicle?.msrp || null,
    auec: r => fleetAuecPrice(r),
    rent: r => r.vehicle?.uex_price?.rent_min || null,
    ratio: r => auecPerUsd(r.vehicle),
  } })
  const filteredFleetShipCount = computed(() =>
    filteredFleet.value.reduce((n, r) => n + (r.quantity || 0), 0))
  // 載貨量合計（每款的貨艙 × 艘數）
  const fleetScuOf = rows => rows.reduce((n, r) => n + (r.vehicle?.cargo_capacity_scu || 0) * (r.quantity || 0), 0)
  // 官網現金價合計（vehicle_master.msrp × 艘數）；沒有官網價的款數另外標（概念船、遊戲內才買得到的…）
  function fleetUsdLabel(rows) {
    let total = 0
    let missing = 0
    for (const r of rows) {
      const usd = Number(r.vehicle?.msrp)
      if (usd > 0) total += usd * (r.quantity || 0)
      else missing += 1
    }
    return `官網價 ${fmtUsd(total)}${missing ? `（${missing} 款無官網價）` : ''}`
  }

  /** 這款算遊戲幣總價用的單價：自己選的購買地點（auec_price，後端照 auec_terminal 查）優先，否則最低價 */
  const fleetAuecPrice = r => Number(r.auec_price) || Number(r.vehicle?.uex_price?.buy_min) || null
  /** 上面那個價格是哪個地點的（components/BuyPlace.vue） */
  const fleetAuecAt = r => (Number(r.auec_price) ? r.auec_at : r.vehicle?.uex_price?.buy_at) || null
  /** 選的購買地點不是最便宜的：最低價與地點 */
  const fleetAuecCheaper = (r) => {
    const low = r.vehicle?.uex_price
    return low?.buy_min && Number(r.auec_price) > low.buy_min ? low : null
  }

  /**
   * 依每艘的標籤分開算總價（標籤預設「遊戲幣」「現金」，見 src/models/fleet.py TAG_PRESETS）：
   * 現金＝官網價（msrp）合計、遊戲幣＝UEX 目前最低買價合計（不是當初買的價錢）；兩個都標的兩邊都算。
   * 回傳 [{key, label, ships, text, missing}]，沒標的艘數另列 untagged；一艘都沒標這兩個標籤時回傳空陣列。
   */
  function fleetPriceTotals(rows) {
    const [gameTag, cashTag] = fleetTagPresets.value
    const cash = { ships: 0, total: 0, missing: 0 }
    const game = { ships: 0, total: 0, missing: 0 }
    let untagged = 0
    for (const r of rows) {
      const usd = Number(r.vehicle?.msrp) || 0
      const auec = fleetAuecPrice(r) || 0
      for (let i = 0; i < (Number(r.quantity) || 0); i += 1) {
        const tags = r.unit_tags?.[i] || []
        const isCash = tags.includes(cashTag), isGame = tags.includes(gameTag)
        if (isCash) { cash.ships += 1; if (usd > 0) cash.total += usd; else cash.missing += 1 }
        if (isGame) { game.ships += 1; if (auec > 0) game.total += auec; else game.missing += 1 }
        if (!isCash && !isGame) untagged += 1
      }
    }
    if (!cash.ships && !game.ships) return []
    const out = []
    if (cash.ships) {
      out.push({ key: 'cash', label: cashTag, ships: cash.ships, text: fmtUsd(cash.total),
        missing: cash.missing ? `${cash.missing} 艘無官網價` : '' })
    }
    if (game.ships) {
      out.push({ key: 'game', label: gameTag, ships: game.ships, text: game.total ? fmtAuec(game.total) : '—',
        missing: game.missing ? `${game.missing} 艘無遊戲幣價` : '', note: '以目前最低買價計算' })
    }
    if (untagged) out.push({ key: 'none', label: '未標', ships: untagged, text: '', missing: '' })
    return out
  }

  // keepOwned：資料庫 › 艦船／艦隊之間切換時換條件用（「持有」本來就各記各的，不清）；按「清除篩選」才清成不限
  function clearMyFleetFilters({ keepOwned = false } = {}) {
    myFleetQuery.value = ''
    myFleetAcquire.value = []
    myFleetFeatures.value = []
    if (!keepOwned) {
      if ($p.fleetDataOpen.value) fleetDataOwned.value = ''
      else myFleetOwned.value = ''
    }
    myFleetTags.value = []
    myFleetConceptOnly.value = false
    myFleetWished.value = false
    myFleetBuy.value = emptyBuyArea()
    myFleetTypes.value = []
    myFleetSizes.value = []
    myFleetMfrs.value = []
    myFleetRoles.value = []
    Object.assign(myFleetRange, emptyVehicleRange())
  }

  // 艦隊操作失敗：一律走 toast（CLAUDE.md「結果訊息走 toast」）
  const showFleetError = text => toast(text, 'danger')

  async function loadFleet() {
    loadingFleet.value = true
    const res = await $p.playerAuth.playerFetch('/player/fleet')
    loadingFleet.value = false
    if (!res) return
    const data = await res.json().catch(() => null)
    if (res.ok && data?.success) {
      fleet.value = data.data || []
      fleetMaxQuantity.value = data.max_quantity || 99
      if (data.tag_presets?.length) fleetTagPresets.value = data.tag_presets
      if (data.tags_per_unit) fleetTagsPerUnit.value = data.tags_per_unit
      if (data.tag_max_len) fleetTagMaxLen.value = data.tag_max_len
      // 勾選中重新整理：刪掉的那幾筆拿掉
      if (fleetPicked.value.size) fleetPicked.value = new Set(fleet.value.map(r => r._id).filter(id => fleetPicked.value.has(id)))
      fleetLoaded.value = true
    } else {
      showFleetError(data?.message || '讀取艦隊失敗，請稍後再試')
    }
  }

  // ── 每艘的標籤（遊戲幣／現金／自訂；只有自己看得到，src/models/fleet.py 的 unit_tags）──
  /** 選項：內建的＋自己用過的（依使用次數多到少），標籤篩選與編輯視窗共用 */
  /** 每個標籤幾艘：rows 的 unit_tags 數一次（同一艘重複的只算一次） */
  function countTags(rows, seed = []) {
    const count = new Map(seed.map(t => [t, 0]))
    for (const row of rows) for (const tags of row.unit_tags || []) for (const t of new Set(tags || [])) count.set(t, (count.get(t) || 0) + 1)
    return count
  }
  /** 選項 { value, label, count（幾艘有） }：內建的＋自己用過的（依使用次數多到少），標籤篩選、編輯視窗、快速篩選共用 */
  const fleetTagOptions = computed(() => {
    const presets = fleetTagPresets.value
    return [...countTags(fleet.value, presets).entries()]
      .sort((a, b) => (presets.includes(b[0]) - presets.includes(a[0])) || b[1] - a[1] || a[0].localeCompare(b[0], 'zh-Hant'))
      .map(([t, n]) => ({ value: t, label: t, count: n }))
  })
  /** 列上顯示：每個標籤幾艘，例如 [{tag: '遊戲幣', n: 2}] */
  function fleetTagSummary(row) {
    return [...countTags([row]).entries()].map(([tag, n]) => ({ tag, n }))
  }
  const tagDraft = reactive({})   // 「登記 id:第幾艘」→ 輸入中的自訂標籤
  /** 第 n 艘（1 起算）加上或拿掉一個標籤，整份送出 */
  async function toggleUnitTag(row, n, tag) {
    tag = normTag(tag)
    if (!tag) return
    const tags = Array.from({ length: row.quantity }, (_, i) => [...(row.unit_tags?.[i] || [])])
    const cur = tags[n - 1]
    const idx = cur.indexOf(tag)
    if (idx >= 0) cur.splice(idx, 1)
    else cur.push(tag)
    return saveUnitTags(row, tags)
  }
  async function addUnitTag(row, n) {
    const key = `${row._id}:${n}`
    const tag = normTag(tagDraft[key])
    if (!tag) return
    if ((row.unit_tags?.[n - 1] || []).includes(tag)) { tagDraft[key] = ''; return }
    if (await toggleUnitTag(row, n, tag)) tagDraft[key] = ''
  }
  async function saveUnitTags(row, tags) {
    savingFleetId.value = row._id
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}`, {
      method: 'PUT', body: JSON.stringify({ unit_tags: tags }),
    })
    savingFleetId.value = ''
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success) {
      while (tags.length && !tags[tags.length - 1].length) tags.pop()
      row.unit_tags = tags
      return true
    }
    showFleetError(data?.message || '儲存標籤失敗，請稍後再試')
    return false
  }

  // ── 勾選設定標籤：勾幾款，每一艘都加上／移除同一個標籤（POST /player/fleet/tags，其他標籤不動）──
  const fleetPickedRows = computed(() => fleet.value.filter(r => fleetPicked.value.has(r._id)))
  const fleetPickedShips = computed(() => fleetPickedRows.value.reduce((n, r) => n + (Number(r.quantity) || 0), 0))
  const fleetTagBusy = ref(false)
  function setFleetPicked(ids) { fleetPicked.value = new Set(ids) }
  function toggleFleetPick(id) {
    const next = new Set(fleetPicked.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    fleetPicked.value = next
  }
  function startFleetPicking() {
    fleetPicked.value = new Set()
    fleetPicking.value = true
  }
  function stopFleetPicking() {
    fleetPicking.value = false
    fleetPicked.value = new Set()
  }
  /** action：add／remove；成功回 true（勾選保留，方便再加別的標籤） */
  async function batchFleetTag(tag, action) {
    tag = normTag(tag)
    const ids = fleetPickedRows.value.map(r => r._id)
    if (!tag || !ids.length || fleetTagBusy.value) return false
    fleetTagBusy.value = true
    const res = await $p.playerAuth.playerFetch('/player/fleet/tags', {
      method: 'POST', body: JSON.stringify({ ids, tag, action }),
    })
    fleetTagBusy.value = false
    const data = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !data?.success) {
      showFleetError(data?.message || '設定標籤失敗，請稍後再試')
      return false
    }
    const { updated, full, unit_tags: unitTags } = data.data
    for (const row of fleet.value) if (unitTags[row._id]) row.unit_tags = unitTags[row._id]
    const verb = action === 'add' ? '加上' : '移除'
    if (!updated) toast(action === 'add' ? `勾選的船都已經有「${tag}」` : `勾選的船都沒有「${tag}」`, 'info')
    else toast(`已在 ${updated} 款${verb}「${tag}」`)
    if (full) toast(`${full} 艘已經有 ${fleetTagsPerUnit.value} 個標籤，沒有加上`, 'warning')
    return true
  }

  async function updateFleetQuantity(row, event) {
    const input = event.target
    const qty = Math.trunc(Number(input.value))
    if (!Number.isFinite(qty) || qty < 1 || qty > fleetMaxQuantity.value) {
      input.value = row.quantity   // 不合法就還原，不送出
      showFleetError(`數量要介於 1 到 ${fleetMaxQuantity.value} 之間。`)
      return
    }
    await setFleetQuantity(row, qty, input)
  }

  /** 改數量（－／＋ 按鈕或輸入框）；改少時多出來那幾艘的區別名稱／配件網址後端會一起截掉 */
  async function setFleetQuantity(row, qty, input = null) {
    if (qty < 1 || qty > fleetMaxQuantity.value || qty === row.quantity) return
    savingFleetId.value = row._id
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}`, {
      method: 'PUT', body: JSON.stringify({ quantity: qty }),
    })
    savingFleetId.value = ''
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success) {
      row.quantity = qty
      if (row.unit_names?.length > qty) row.unit_names = row.unit_names.slice(0, qty)   // 後端也一起截掉
      if (row.unit_tags?.length > qty) row.unit_tags = row.unit_tags.slice(0, qty)
      if (row.unit_loadouts?.length > qty) await loadFleet()   // 配件網址合併要重算，直接重抓
    } else {
      if (input) input.value = row.quantity
      showFleetError(data?.message || '更新數量失敗，請稍後再試')
    }
  }

  /** 好幾艘時刪掉其中一艘（後面的往前補） */
  async function removeFleetUnit(row, n) {
    const key = `unit:${row._id}:${n}`
    if ($p.deletingKey.value) return
    $p.deletingKey.value = key
    savingFleetId.value = row._id
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}/units/${n}`, { method: 'DELETE' })
    savingFleetId.value = ''
    $p.deletingKey.value = ''
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success) {
      loadoutEditId.value = ''
      if ($p.confirmDeleteKey.value === key) $p.confirmDeleteKey.value = ''
      await loadFleet()
    } else {
      showFleetError(data?.message || '刪除失敗，請稍後再試')
    }
  }

  /** 展開後的船艦資訊格子 */

  function fleetInfoFields(v) {
    if (!v) return []
    const p = v.uex_price || {}
    return [
      { label: '類型', value: vehicleTypeLabel(v.vehicle_type) || '—' },
      { label: '尺寸', value: vehicleSizeLabel(v.size_class) || '—' },
      { label: '廠商', value: manufacturerLabel(v.manufacturer_name, v.manufacturer_code) || '—' },
      { label: '角色', value: vehicleRoleLabel(v.role, v.role_zh) || '—' },
      { label: '載貨', value: scuLabel(v.cargo_capacity_scu) },
      { label: '官網售價', value: fmtUsd(v.msrp) },
      { label: '遊戲內購買', value: p.buy_min ? auecWithPlace(p) : '—' },
      { label: 'aUEC／美金', value: fmtAuecPerUsd(auecPerUsd(v)) },
      { label: '租船', value: p.rent_min ? `${fmtAuec(p.rent_min)} 起` : '—' },
    ]
  }

  // ── 我的艦隊：列上直接顯示每一艘的配件網址；「編輯」跳出視窗設數量、每艘識別名稱與配件網址 ──
  /** 列上要顯示的配件網址：每艘一組，好幾艘時按鈕前面標「識別名稱」或「第 n 艘」（舊資料只有 loadout_links 的算第 1 艘） */
  function fleetUnitLoadouts(row) {
    const units = row.unit_loadouts?.length ? row.unit_loadouts : (row.loadout_links?.length ? [row.loadout_links] : [])
    return units.map((links, i) => ({
      n: i + 1, links: links || [],
      prefix: row.quantity > 1 ? (row.unit_names?.[i] || `第 ${i + 1} 艘`) : '',
    })).filter(u => u.links.length)
  }
  const fleetEditId = ref('')
  const fleetEditRow = computed(() => fleet.value.find(r => r._id === fleetEditId.value) || null)
  const fleetEditOpen = computed({
    get: () => !!fleetEditRow.value,
    set: (v) => { if (!v) { fleetEditId.value = ''; loadoutEditId.value = '' } },
  })
  function openFleetEdit(row) {
    loadoutEditId.value = ''
    $p.confirmDeleteKey.value = ''
    fleetEditId.value = row._id
    if ((row.vehicle?.uex_price?.buy_count || 0) > 1 || row.auec_terminal) loadAuecOptions(row)
  }

  // ── 遊戲幣總價用哪個購買地點的價格（有好幾個地點賣、價格不同時在「編輯」選；存在 auec_terminal）──
  const auecOptions = reactive({})   // {vehicle_uuid: [{value: 終端 id, label, price}] | 'loading'}
  async function loadAuecOptions(row) {
    const uuid = row.vehicle_uuid
    if (!uuid || auecOptions[uuid]) return
    auecOptions[uuid] = 'loading'
    const res = await $p.playerAuth.playerFetch(`/item/vehicles/${encodeURIComponent(uuid)}/prices`)
    const data = res?.ok ? await res.json().catch(() => null) : null
    const rows = (data?.data?.purchase || []).filter(p => p.price > 0 && p.terminal?.id)
    await loadLocationZh(rows.map(p => p.terminal.name))
    auecOptions[uuid] = rows.map(p => ({ value: String(p.terminal.id), price: p.price, at: { location: p.terminal.location, count: 1 },
      label: `${locationLabel(p.terminal.name)} · ${fmtAuec(p.price)}` }))
  }
  async function setAuecTerminal(row, value) {
    const id = value || ''
    savingFleetId.value = row._id
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}`, {
      method: 'PUT', body: JSON.stringify({ auec_terminal: id }),
    })
    savingFleetId.value = ''
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success) {
      const opts = Array.isArray(auecOptions[row.vehicle_uuid]) ? auecOptions[row.vehicle_uuid] : []
      row.auec_terminal = id || null
      row.auec_price = id ? (opts.find(o => o.value === id)?.price ?? null) : null
      row.auec_at = id ? (opts.find(o => o.value === id)?.at ?? null) : null
      toast(id ? '遊戲幣總價改用這個地點的價格' : '遊戲幣總價改用最低價', 'success')
    } else {
      showFleetError(data?.message || '儲存失敗，請稍後再試')
    }
  }

  // 「詳細」展開的列（船艦資訊）
  const openMyFleet = reactive(new Set())
  function toggleMyFleet(id) {
    if (openMyFleet.has(id)) openMyFleet.delete(id)
    else openMyFleet.add(id)
  }

  function saveUnitNameFromInput(row, n) {
    const input = document.getElementById(`unit-name-${row._id}-${n}`)
    if (input) saveUnitName(row, n - 1, { target: input })
  }

  async function saveUnitName(row, index, event) {
    const input = event.target
    const value = input.value.trim()
    const names = Array.from({ length: row.quantity }, (_, i) => row.unit_names?.[i] || '')
    if (names[index] === value) { input.value = value; return }
    names[index] = value
    savingFleetId.value = row._id
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}`, {
      method: 'PUT', body: JSON.stringify({ unit_names: names }),
    })
    savingFleetId.value = ''
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success) {
      while (names.length && !names[names.length - 1]) names.pop()
      row.unit_names = names
    } else {
      input.value = row.unit_names?.[index] || ''
      showFleetError(data?.message || '儲存區別名稱失敗，請稍後再試')
    }
  }

  // ── 我的艦隊：配件網址（設在每一艘上，公開給其他玩家，見 src/models/fleet.py 的 unit_loadouts）──
  // loadoutEditId＝「登記 id:第幾艘」
  const loadoutEditId = ref('')
  const loadoutDraft = ref([])

  function toggleLoadoutEdit(row, n) {
    const key = `${row._id}:${n}`
    if (loadoutEditId.value === key) {
      loadoutEditId.value = ''
      return
    }
    loadoutEditId.value = key
    loadoutDraft.value = (row.unit_loadouts?.[n - 1] || []).map(l => ({ label: l.label || '', url: l.url, public: !l.private }))
    if (!loadoutDraft.value.length) loadoutDraft.value.push({ label: '', url: '', public: true })
  }

  async function saveLoadouts(row, n) {
    // 整列都空白的直接略過
    const links = loadoutDraft.value
      .map(l => ({ label: (l.label || '').trim(), url: (l.url || '').trim(), private: l.public === false }))
      .filter(l => l.url || l.label)
    savingFleetId.value = row._id
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}`, {
      method: 'PUT', body: JSON.stringify({ unit_loadout: { unit: n, links } }),
    })
    savingFleetId.value = ''
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success) {
      loadoutEditId.value = ''
      await loadFleet()
    } else {
      showFleetError(data?.message || '儲存配件網址失敗，請稍後再試')
    }
  }

  async function onFleetImported() {
    await loadFleet()   // 登記船艦資料的「已登記」標記跟著 fleetVehicleUuids 更新
  }

  async function removeFleet(row) {
    const key = `fleet:${row._id}`
    if ($p.deletingKey.value) return
    $p.deletingKey.value = key
    const res = await $p.playerAuth.playerFetch(`/player/fleet/${row._id}`, { method: 'DELETE' })
    const data = res ? await res.json().catch(() => null) : null
    $p.deletingKey.value = ''
    if (res?.ok && data?.success) {
      if ($p.confirmDeleteKey.value === key) $p.confirmDeleteKey.value = ''
      await loadFleet()   // 登記船艦資料的「已登記」標記跟著解除
    } else {
      showFleetError(data?.message || '刪除失敗，請稍後再試')
    }
  }

  return {
    fleet,
    loadingFleet,
    fleetLoaded,
    fleetMaxQuantity,
    savingFleetId,
    fleetVehicleUuids,
    fleetShipCount,
    myFleetQuery,
    myFleetAcquire,
    myFleetFeatures,
    myFleetBuy,
    myFleetOwned,
    fleetDataOwned,
    fleetOwnedModel,
    myFleetTags,
    fleetTagPresets,
    fleetTagOptions,
    fleetTagSummary,
    tagDraft,
    fleetTagMaxLen,
    fleetTagsPerUnit,
    fleetPicking,
    fleetPriceTotals,
    fleetPicked,
    fleetPickedRows,
    fleetPickedShips,
    fleetTagBusy,
    setFleetPicked,
    toggleFleetPick,
    startFleetPicking,
    stopFleetPicking,
    batchFleetTag,
    toggleUnitTag,
    addUnitTag,
    myFleetConceptOnly,
    myFleetWished,
    setFleetWished,
    myFleetTypes,
    myFleetSizes,
    myFleetMfrs,
    myFleetRoles,
    myFleetRange,
    fleetRangeCount,
    fleetSheetCount,
    myFleetHasFilter,
    fleetFilters,
    fleetOptions,
    TYPE_ORDER,
    myFleetTypeOptions,
    myFleetSizeOptions,
    myFleetMfrOptions,
    myFleetRoleOptions,
    filteredFleet,
    myFleetSort,
    filteredFleetShipCount,
    fleetScuOf,
    fleetUsdLabel,
    clearMyFleetFilters,
    showFleetError,
    loadFleet,
    updateFleetQuantity,
    setFleetQuantity,
    removeFleetUnit,
    fleetInfoFields,
    fleetUnitLoadouts,
    fleetEditId,
    fleetEditRow,
    fleetEditOpen,
    openFleetEdit,
    auecOptions,
    setAuecTerminal,
    fleetAuecPrice,
    fleetAuecAt,
    fleetAuecCheaper,
    openMyFleet,
    toggleMyFleet,
    saveUnitNameFromInput,
    saveUnitName,
    loadoutEditId,
    loadoutDraft,
    toggleLoadoutEdit,
    saveLoadouts,
    onFleetImported,
    removeFleet,
  }
}
