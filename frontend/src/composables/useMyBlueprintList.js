import { isUnlockable } from '@/utils/blueprintUnlock'
import { typeMatches } from '@/utils/typeFilter'
import { blueprintTypeLabel } from '@/utils/blueprintOutputType'
import { computed, onBeforeUnmount, ref } from 'vue'
import { loadTranslations } from '@/utils/translations'
import { materialLabel } from '@/utils/blueprintMaterial'
import { onBlueprintsChanged, setMyBlueprints } from '@/utils/myBlueprints'
import { scrollBehavior } from '@/utils/motion'
import { useTableSort } from '@/composables/useTableSort'
import { useLazyComponent } from '@/composables/useLazyComponent'

/**
 * $p：用到的 MyPlayerView 其他狀態（getter，取用時才讀）：playerAuth、isGuest、itemsBpActive、bpDataOpen、fleetDataOpen、itemsVehActive、deletingKey、confirmDeleteKey
 */
export function useMyBlueprintList($p) {
  const myBlueprintUuids = computed(() => blueprints.value.map(bp => bp.blueprint_uuid).filter(Boolean))

  /** 批量登記完成後，把「我的藍圖」那一頁的清單也更新（否則要手動重新整理）。 */
  // 登記完會同時收到元件的 @registered 與 utils/myBlueprints 的通知：同一輪只重新載入一次
  let bpReload = null
  function onBulkRegistered() {
    if (!bpReload) bpReload = Promise.resolve().then(loadBlueprints).finally(() => { bpReload = null })
    return bpReload
  }

  // ── 藍圖（規格書第 5 節，跟 inventory 分開的獨立名冊） ────────────
  // 玩家自助只填藍圖與備註。「狀態」「取得方式」「取得地點」不開放給玩家選，
  // 欄位還留在後端模型跟後台管理頁（BlueprintFormModal.vue）。

  const blueprints           = ref([])
  const loadingBlueprints    = ref(false)

  // 「藍圖」分頁頂端的共用搜尋（名稱關鍵字＋類型可多選、取聯集）：
  // 「我的藍圖」整份已載入，直接在前端篩；「登記藍圖資料」把同一組條件帶去後端查主檔。
  // 類型選項用主檔的全部類型（/blueprint/master/types），三區才會一致。
  const bpFilterQuery = ref('')
  const myBpTypes = ref([])
  const dismantleMaterials = ref([])
  const dismantleOptions = computed(() => dismantleMaterials.value.map(name => ({
    value: name, label: materialLabel({ name, resource_type_uuid: 'x' }),
  })))
  async function loadDismantleMaterials() {
    const res = await $p.playerAuth.playerFetch('/blueprint/master/dismantle-materials')
    const data = res?.ok ? await res.json().catch(() => null) : null
    if (!data?.success) return
    dismantleMaterials.value = data.data || []
    loadTranslations('mining_resource', dismantleMaterials.value)
    loadTranslations('item', dismantleMaterials.value)
  }
  // 「只看需任務解鎖」預設勾選。預設可用的藍圖每個人本來就有，視同已登記：
  // 我的藍圖、登記藍圖資料都不列（登記藍圖資料傳 hideAvailable，後端 available=0）
  const bpHasMissionsOnly = ref(true)
  // 「只顯示未登記」只作用在展開的「登記藍圖資料」，預設勾選（自己已登記的不用再看到）
  const bpUnregisteredOnly = ref(true)
  // 資料庫 › 藍圖：同一張搜尋卡，但是列全部藍圖（含預設可用的、已登記的）；
  // 登入後多一個自己的「只顯示未登記」（預設不勾，跟登記視窗那個分開記）
  const itemsBpUnregisteredOnly = ref(false)
  // 資料庫 › 藍圖的「只看關注」；打開時順便關掉「只看需任務解鎖」，關注的才不會被藏起來
  const itemsBpFollowed = ref(false)
  function setItemsBpFollowed(on) {
    itemsBpFollowed.value = on
    if (on) bpHasMissionsOnly.value = false
  }
  const itemsBpUnregShown = computed(() => !$p.isGuest.value && $p.itemsBpActive.value && !$p.bpDataOpen.value)
  const itemsBpFilters = computed(() => ({ ...bpFilters.value, hideAvailable: false,
    unregistered: !$p.isGuest.value && itemsBpUnregisteredOnly.value, followed: !$p.isGuest.value && itemsBpFollowed.value }))
  // 藍圖、艦隊的共用搜尋卡要移到哪裡：登記視窗開著就進視窗，在「資料庫 › 藍圖／艦船」就進那裡
  const bpCardTarget = computed(() => ($p.bpDataOpen.value ? '#bp-modal-filters' : $p.itemsBpActive.value ? '#items-bp-filters' : null))
  const fleetCardTarget = computed(() => ($p.fleetDataOpen.value ? '#fleet-modal-filters' : $p.itemsVehActive.value ? '#items-veh-filters' : null))
  const bpFilters = computed(() => ({
    q: bpFilterQuery.value.trim(), types: myBpTypes.value,
    hasMissions: bpHasMissionsOnly.value, hideAvailable: true, unregistered: bpUnregisteredOnly.value,
  }))
  // 手機「篩選」按鈕上的數字：收進面板的條件有幾個在作用
  const bpSheetCount = computed(() => myBpTypes.value.length + (bpHasMissionsOnly.value ? 1 : 0)
    + ($p.bpDataOpen.value && bpUnregisteredOnly.value ? 1 : 0)
    + (itemsBpUnregShown.value && itemsBpUnregisteredOnly.value ? 1 : 0) + (itemsBpUnregShown.value && itemsBpFollowed.value ? 1 : 0))
  const bpFilterActive = computed(() => !!(bpFilters.value.q || myBpTypes.value.length || bpHasMissionsOnly.value
    || (itemsBpUnregShown.value && (itemsBpUnregisteredOnly.value || itemsBpFollowed.value))))
  function clearBpFilter() {
    bpFilterQuery.value = ''
    myBpTypes.value = []
    bpHasMissionsOnly.value = false
    if (itemsBpUnregShown.value) { itemsBpUnregisteredOnly.value = false; itemsBpFollowed.value = false }
  }

  // 我的藍圖：預設可用的不列
  const visibleBlueprints = computed(() => blueprints.value.filter(bp => !bp.master?.is_available_by_default))
  // 藍圖名稱的候選用「查詢持有資訊」同一支 searchBlueprintNames（主檔，中英文都比對）；候選右邊顯示英文名與類型
  function blueprintNameMeta(bp) {
    const parts = [bp.name_zh && bp.name !== bp.name_zh ? bp.name : '', bp.output_type ? blueprintTypeLabel(bp.output_type) : '']
    return parts.filter(Boolean).join(' · ')
  }
  const filteredBlueprints = computed(() => {
    const { q: rawQ, types, hasMissions } = bpFilters.value
    const q = rawQ.toLowerCase()
    if (!q && !types.length && !hasMissions) return visibleBlueprints.value
    return visibleBlueprints.value.filter(bp => {
      if (!typeMatches(types, bp.master?.output_type, bp.master?.output_sub_type)) return false
      if (hasMissions && !isUnlockable(bp.master)) return false
      if (!q) return true
      return [bp.name, bp.master?.name, bp.master?.name_zh]
        .some(t => (t || '').toLowerCase().includes(q))
    })
  })
  const myBpSort = useTableSort(filteredBlueprints, { accessors: {
    name: bp => bp.master?.name_zh || bp.name,
    type: bp => (bp.master?.output_type ? blueprintTypeLabel(bp.master.output_type) : bp.master?.output_type_label),
    craft_time: bp => bp.master?.craft_time_seconds,
    ingredients: bp => bp.master?.ingredient_count,
  } })
  // 刪除藍圖的結果訊息（登記一律走「登記藍圖資料」，原本這裡的單張登記表單已拿掉）
  const blueprintError       = ref('')

  async function loadBlueprints() {
    loadingBlueprints.value = true
    const res = await $p.playerAuth.playerFetch('/player/blueprints')
    loadingBlueprints.value = false
    if (!res) return
    const data = await res.json().catch(() => null)
    if (res.ok && data?.success) {
      blueprints.value = data.data || []
      setMyBlueprints(blueprints.value)   // 全站共用的「已登記」狀態（utils/myBlueprints.js）
    }
  }
  // 在別的地方（任務、解鎖任務視窗、藍圖詳細、配裝…）按了「登記」：重新載入我的藍圖
  const offBlueprintsChanged = onBlueprintsChanged(() => { if (!$p.isGuest.value) onBulkRegistered() })
  onBeforeUnmount(offBlueprintsChanged)

  // ── 展開某張藍圖的完整配方（點「N 種」材料時才抓，不預載）──────────
  const recipeFor     = ref(null)
  // 品質試算：跳出視窗（components/BlueprintQualityModal.vue），第一次打開才載入（useLazyComponent）；
  // bpQualityRef 是代理物件，呼叫端照舊 bpQualityRef.open({...})
  const bpQuality     = useLazyComponent(() => import('@/components/BlueprintQualityModal.vue'), ['open'])
  const bpQualityRef  = bpQuality.proxy

  // 從別的分頁點「已登記」跳過來：找到那一張，被目前的條件篩掉就清掉條件，捲過去並標示；電腦順便展開材料
  const focusBpUuid = ref('')
  let focusTimer = null
  async function focusBlueprint(uuid, { expand = false } = {}) {
    const find = list => list.find(b => b.blueprint_uuid === uuid)
    if (!find(blueprints.value)) await loadBlueprints()
    const bp = find(blueprints.value)
    if (!bp) return false
    if (!find(filteredBlueprints.value)) clearBpFilter()
    if (expand) recipeFor.value = bp._id
    focusBpUuid.value = uuid
    clearTimeout(focusTimer)
    focusTimer = setTimeout(() => { focusBpUuid.value = '' }, 3000)
    // 面板第一次打開才載入，等那一列出現（最多約 3 秒）
    for (let i = 0; i < 30; i++) {
      const el = document.querySelector(`#panel-blueprints [data-bp="${CSS.escape(uuid)}"]`)
      if (el?.offsetParent) { el.scrollIntoView({ block: 'center', behavior: scrollBehavior() }); break }
      await new Promise(r => setTimeout(r, 100))
    }
    return true
  }
  onBeforeUnmount(() => clearTimeout(focusTimer))

  function showRecipe(bp) {
    // 再點一次收起來；配方與試算由 BlueprintCalculator 自己載入
    recipeFor.value = recipeFor.value === bp._id ? null : bp._id
  }

  async function removeBlueprint(bp) {
    const key = `bp:${bp._id}`
    if ($p.deletingKey.value) return
    $p.deletingKey.value = key
    blueprintError.value = ''
    const res = await $p.playerAuth.playerFetch(`/player/blueprints/${bp._id}`, { method: 'DELETE' })
    const data = res ? await res.json().catch(() => null) : null
    $p.deletingKey.value = ''
    if (res?.ok && data?.success) {
      if ($p.confirmDeleteKey.value === key) $p.confirmDeleteKey.value = ''
      await loadBlueprints()
    } else {
      blueprintError.value = data?.message || '刪除失敗，請稍後再試'
    }
  }

  return {
    myBlueprintUuids,
    bpReload,
    onBulkRegistered,
    blueprints,
    loadingBlueprints,
    bpFilterQuery,
    myBpTypes,
    dismantleMaterials,
    dismantleOptions,
    loadDismantleMaterials,
    bpHasMissionsOnly,
    bpUnregisteredOnly,
    itemsBpUnregisteredOnly,
    itemsBpFollowed,
    setItemsBpFollowed,
    itemsBpUnregShown,
    itemsBpFilters,
    bpCardTarget,
    fleetCardTarget,
    bpFilters,
    bpSheetCount,
    bpFilterActive,
    clearBpFilter,
    visibleBlueprints,
    blueprintNameMeta,
    filteredBlueprints,
    myBpSort,
    blueprintError,
    loadBlueprints,
    offBlueprintsChanged,
    recipeFor, focusBpUuid, focusBlueprint,
    bpQualityRef, bpQuality,
    showRecipe,
    removeBlueprint,
  }
}
