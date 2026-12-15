import { auecPerUsd, emptyVehicleRange, fmtAuec, fmtAuecPerUsd, fmtUsd, PRICE_CURRENCIES, vehicleInRanges, vehicleRangeCount } from '@/utils/uexCommodity'
import { computed, reactive, ref } from 'vue'
import { groupRoleOptions, manufacturerLabel, scuLabel, vehicleRoleLabel, vehicleSizeLabel, vehicleTypeLabel } from '@/utils/vehicle'
import { toast } from '@/utils/toast'
import { useTableSort } from '@/composables/useTableSort'

/**
 * $p：用到的 MyPlayerView 其他狀態（getter，取用時才讀）：itemsVehActive、vehicleFacets、vehicleSizeOptions、manufacturerOptions、playerAuth、deletingKey、confirmDeleteKey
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
  // 取得方式：只看可用遊戲幣購買／可租船（UEX 價格 vehicle.uex_price，多選取聯集）
  const myFleetAcquire = ref([])
  // 只顯示概念船（資料庫 › 艦船才有這個開關）
  const myFleetConceptOnly = ref(false)
  const myFleetTypes = ref([])
  const myFleetSizes = ref([])
  const myFleetMfrs  = ref([])
  const myFleetRoles = ref([])
  // 價格（美金或遊戲幣）、貨物量（SCU）範圍；空字串＝不限
  const myFleetRange = reactive(emptyVehicleRange())
  const PRICE_CURRENCY_OPTIONS = PRICE_CURRENCIES.map(c => ({ value: c.key, label: c.label }))
  const fleetRangeCount = computed(() => vehicleRangeCount(myFleetRange))
  const fleetSheetCount = computed(() => myFleetAcquire.value.length + myFleetTypes.value.length
    + myFleetSizes.value.length + myFleetMfrs.value.length + myFleetRoles.value.length + fleetRangeCount.value
    + ($p.itemsVehActive.value && myFleetConceptOnly.value ? 1 : 0))
  const myFleetHasFilter = computed(() => !!(myFleetQuery.value.trim() || myFleetAcquire.value.length
    || myFleetTypes.value.length
    || myFleetSizes.value.length || myFleetMfrs.value.length || myFleetRoles.value.length || fleetRangeCount.value
    || ($p.itemsVehActive.value && myFleetConceptOnly.value)))
  const fleetFilters = computed(() => ({
    q: myFleetQuery.value.trim(), types: myFleetTypes.value, sizes: myFleetSizes.value,
    manufacturers: myFleetMfrs.value, roles: myFleetRoles.value, acquire: myFleetAcquire.value,
    conceptOnly: $p.itemsVehActive.value && myFleetConceptOnly.value,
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
      if (myFleetAcquire.value.length && !myFleetAcquire.value.some(a =>
        (a === 'buy' && v.uex_price?.buy_min) || (a === 'rent' && v.uex_price?.rent_min))) return false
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
    auec: r => r.vehicle?.uex_price?.buy_min || null,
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

  function clearMyFleetFilters() {
    myFleetQuery.value = ''
    myFleetAcquire.value = []
    myFleetConceptOnly.value = false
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
      fleetLoaded.value = true
    } else {
      showFleetError(data?.message || '讀取艦隊失敗，請稍後再試')
    }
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
      { label: '遊戲內購買', value: p.buy_min ? `${fmtAuec(p.buy_min)} 起` : '—' },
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
    myFleetConceptOnly,
    myFleetTypes,
    myFleetSizes,
    myFleetMfrs,
    myFleetRoles,
    myFleetRange,
    PRICE_CURRENCY_OPTIONS,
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
