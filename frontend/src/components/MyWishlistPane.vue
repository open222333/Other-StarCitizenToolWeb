<!--
  艦長室 › 願望清單：想買的物品、飛船組件、艦船、商品（貨物／礦物），每筆記數量與備註，
  自動帶遊戲內最低買價（UEX，aUEC；商品是每 SCU）與艦船的官網美金價，最下面加總。
  資料：GET /player/wishlist（src/models/wishlist.py 的 list_for_player）；數量、備註 PUT、移出 DELETE。
  「已購買」：POST /player/wishlist/<id>/purchase。艦船登記進我的艦隊（每艘加標籤、備註，已有這款就加艘數），
  物品登記進我的倉庫（地點預設上次在倉庫用的、沒有就定居點；容器、備註），商品與只在解包資料的組件只扣清單；
  買完全部就移出，否則清單數量扣掉。
  加入是在資料庫各頁的「願望清單」按鈕（components/WishlistButton.vue，狀態見 utils/myWishlist.js）。
  第一次切進來才載；在別頁加入／移出後，下次切進來重新載。
  上方搜尋卡：名稱（中英文）或備註關鍵字、種類、遊戲內價格有沒有、已下架，在前端篩（記在這台瀏覽器）；
  篩選時下面的件數、合計只算符合的項目。
-->
<template>
  <div v-show="!isGuest && activePane === 'wishlist'" role="tabpanel" id="panel-my-wishlist" aria-labelledby="subtab-my-wishlist">
    <div class="sf-toolbar">
      <button type="button" class="btn btn-sm btn-primary" :disabled="loading" aria-label="重新整理" @click="load">
        <i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span>
      </button>
    </div>

    <!-- 篩選（前端；手機把名稱以外的條件收進「篩選」面板） -->
    <div v-if="rows.length" class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <div class="row g-2 g-md-3 align-items-start">
          <div class="col-12 col-md-6 col-lg-4">
            <label class="form-label small mb-1" for="wl-q">名稱或備註</label>
            <input id="wl-q" v-model="filter.q" type="search" class="form-control form-control-sm"
              placeholder="搜尋名稱（中英文皆可）或備註" autocomplete="off">
          </div>
          <SfFilterSheet :count="sheetCount" @clear="clearFilters">
            <div class="col-12 col-md-6 col-lg-auto">
              <span class="form-label small mb-1 d-block">種類</span>
              <SfChoice id="wl-kind" v-model="filter.kind" :options="kindOptions" label="種類" />
            </div>
            <div class="col-12 col-md-6 col-lg-auto">
              <span class="form-label small mb-1 d-block">遊戲內價格</span>
              <SfChoice id="wl-price" v-model="filter.price" :options="PRICE_OPTIONS" label="遊戲內價格" />
            </div>
            <div v-if="missingCount" class="col-12 col-md-6 col-lg-auto">
              <span class="form-label small mb-1 d-block">已下架</span>
              <SfChoice id="wl-missing" v-model="filter.missing" :options="MISSING_OPTIONS" label="已下架" />
            </div>
          </SfFilterSheet>
        </div>
        <div v-if="hasFilter" class="d-flex flex-wrap align-items-center gap-2 mt-2">
          <span class="small text-muted">符合 {{ shown.length }} 項 · 共 {{ rows.length }} 項</span>
          <button v-if="!isPhone" type="button" class="btn btn-sm btn-warning ms-auto" @click="clearFilters">清除篩選</button>
        </div>
      </div>
    </div>

    <SfState :loading="loading && !rows.length" :skeleton="4" :error="error" :empty="loaded && !shown.length"
      :empty-text="rows.length ? '沒有符合篩選條件的項目。' : '願望清單是空的，到資料庫的物品、艦船、飛船組件、礦物或商品購買地點按「願望清單」加入。'" @retry="load">
      <div class="card scifi-card">
        <div class="card-body p-0">
          <div style="overflow-x: auto">
            <table class="table table-hover align-middle mb-0 sf-stack wl-table">
              <thead class="table-light">
                <tr>
                  <th class="ps-3">名稱</th>
                  <th>種類</th>
                  <th class="text-end">遊戲內最低買價</th>
                  <th class="text-end">美金</th>
                  <th class="text-end">數量</th>
                  <th class="text-end">小計</th>
                  <th>備註</th>
                  <th class="pe-3"></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in shown" :key="row._id">
                  <td class="ps-3 sf-stack__title">
                    <span class="fw-semibold">{{ row.name_zh || row.name }}</span>
                    <span v-if="row.name_zh" class="sf-name__en">{{ row.name }}</span>
                    <span v-if="row.missing" class="sf-tree-chip ms-1" title="目前遊戲版本的資料裡已經沒有這個">已下架</span>
                  </td>
                  <td data-label="種類"><span class="sf-chip mb-0">{{ row.kind_label }}</span></td>
                  <td class="text-end text-nowrap" data-label="最低買價">
                    <template v-if="row.price">
                      {{ fmtAuec(row.price.buy_min) }}<span v-if="row.kind === 'commodity'" class="text-muted">／SCU</span>
                      <BuyPlace :at="row.price.buy_at" />
                      <span class="d-block small text-muted">{{ row.price.buy_count }} 處販售</span>
                    </template>
                    <span v-else class="text-muted">—</span>
                  </td>
                  <td class="text-end text-nowrap" data-label="美金">{{ row.kind === 'vehicle' ? fmtUsd(row.usd) : '—' }}</td>
                  <td class="text-end" data-label="數量">
                    <input type="number" class="form-control form-control-sm wl-qty" min="1" :max="MAX_QUANTITY" step="1"
                      :value="row.quantity" :disabled="savingId === row._id" :aria-label="`${row.name_zh || row.name} 的數量`"
                      @change="e => saveQuantity(row, e.target)">
                    <span v-if="row.kind === 'commodity'" class="small text-muted ms-1">SCU</span>
                  </td>
                  <td class="text-end text-nowrap" data-label="小計">
                    <span v-if="row.subtotal_auec != null" class="d-block">{{ fmtAuec(row.subtotal_auec) }}</span>
                    <span v-if="row.subtotal_usd != null" class="d-block">{{ fmtUsd(row.subtotal_usd) }}</span>
                    <span v-if="row.subtotal_auec == null && row.subtotal_usd == null" class="text-muted">—</span>
                  </td>
                  <td data-label="備註">
                    <input type="text" class="form-control form-control-sm wl-note" :maxlength="NOTE_MAX" :value="row.note"
                      :disabled="savingId === row._id" placeholder="備註" :aria-label="`${row.name_zh || row.name} 的備註`"
                      @change="e => saveNote(row, e.target)" @keydown.enter="e => e.target.blur()">
                  </td>
                  <td class="text-end pe-3 sf-stack__actions">
                    <RowActions :label="row.name_zh || row.name">
                      <button type="button" class="btn btn-sm btn-info" aria-haspopup="dialog" :disabled="row.missing"
                        @click="openBuy(row)"><i class="bi bi-cart3 me-1"></i>購買地點</button>
                      <button type="button" class="btn btn-sm btn-success" aria-haspopup="dialog"
                        @click="openBought(row)"><i class="bi bi-bag-check me-1"></i>已購買</button>
                      <button type="button" class="btn btn-sm btn-danger" :disabled="removingId === row._id"
                        :aria-label="`從願望清單移出 ${row.name_zh || row.name}`" @click="remove(row)">
                        <i class="bi bi-trash me-1"></i>移出
                      </button>
                    </RowActions>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <!-- 加總：沒有價格資料的項目不算進去，旁邊標幾項沒算 -->
        <div class="card-footer wl-totals" aria-live="polite">
          <span>{{ hasFilter ? '符合' : '共' }} {{ shown.length }} 項</span>
          <span>遊戲幣合計 <strong>{{ fmtAuec(totals.auec) }}</strong>
            <span v-if="totals.auec_missing" class="text-muted small ms-1">（{{ totals.auec_missing }} 項沒有價格，未計入）</span></span>
          <span v-if="hasVehicles">美金合計 <strong>{{ fmtUsd(totals.usd) }}</strong>
            <span v-if="totals.usd_missing" class="text-muted small ms-1">（{{ totals.usd_missing }} 艘沒有官網價，未計入）</span></span>
        </div>
      </div>
    </SfState>

    <Teleport to="body">
      <div class="scifi-page wl-host">
        <SfModal :id="modalId" v-model:open="buyOpen" :title="`${buyRow ? (buyRow.name_zh || buyRow.name) : ''} · 購買地點`"
          icon="bi bi-cart3" width="900px">
          <template v-if="buyOpen && buyRow">
            <ItemPriceDetail v-if="buyRow.kind === 'item'" :key="buyRow._id" :item-uuid="buyRow.ref_id" :fetcher="playerAuth.playerFetch" player buy-only :name="zhEnLabel(buyRow)" />
            <VehiclePriceDetail v-else-if="buyRow.kind === 'vehicle'" :key="buyRow._id" :vehicle-uuid="buyRow.ref_id" :fetcher="playerAuth.playerFetch" player :name="zhEnLabel(buyRow)" />
            <MineralBuyPanel v-else :key="buyRow._id" :uex="{ id: buyRow.ref_id, label: buyRow.name_zh ? `${buyRow.name_zh}（${buyRow.name}）` : buyRow.name }"
              :fetcher="playerAuth.playerFetch" />
          </template>
        </SfModal>
        <!-- 已購買：艦船登記進艦隊（標籤、備註）、物品登記進倉庫（地點、容器、備註）；清單扣掉買到的數量，買完就移出 -->
        <SfModal :id="`${modalId}-bought`" v-model:open="boughtOpen" :title="`${boughtRow ? (boughtRow.name_zh || boughtRow.name) : ''} · 已購買`"
          icon="bi bi-bag-check" width="560px">
          <form v-if="boughtRow" class="wl-bought" @submit.prevent="submitBought">
            <div class="mb-3">
              <label class="form-label small fw-semibold mb-1" for="wl-b-qty">買到{{ boughtRow.kind === 'vehicle' ? '幾艘' : '多少' }}</label>
              <div class="d-flex align-items-center gap-2">
                <input id="wl-b-qty" v-model.number="bought.quantity" type="number" class="form-control form-control-sm wl-qty"
                  min="1" :max="boughtRow.quantity" step="1" required>
                <span class="small text-muted">/ {{ boughtRow.quantity }}{{ boughtRow.kind === 'commodity' ? ' SCU' : '' }}</span>
              </div>
            </div>
            <div v-if="boughtRow.register" class="mb-3 sf-pills">
              <SfToggle v-model="bought.register">{{ boughtRow.register === 'fleet' ? '登記到我的艦隊' : '登記到我的倉庫' }}</SfToggle>
            </div>
            <template v-if="boughtRow.register === 'fleet' && bought.register">
              <div class="mb-3">
                <span class="form-label small fw-semibold d-block mb-1">標籤（每一艘都加上）</span>
                <div class="sf-pills" role="group" aria-label="標籤">
                  <SfToggle v-for="o in boughtTagOptions" :key="o.value" class="sf-tag" :style="tagStyle(o.value)"
                    :model-value="bought.tags.includes(o.value)" @update:model-value="v => toggleBoughtTag(o.value, v)">{{ o.label }}</SfToggle>
                  <input v-model="tagDraft" type="text" class="form-control form-control-sm wl-tag-input" :maxlength="fleetTagMaxLen"
                    placeholder="自訂標籤" aria-label="自訂標籤" @keydown.enter.prevent="addBoughtTag">
                  <button type="button" class="btn btn-sm btn-success text-nowrap" :disabled="!tagDraft.trim()" @click="addBoughtTag">
                    <i class="bi bi-plus-lg me-1"></i>加入</button>
                </div>
              </div>
            </template>
            <template v-if="boughtRow.register === 'inventory' && bought.register">
              <div class="row g-2 mb-3">
                <div class="col-12 col-sm-7">
                  <label class="form-label small fw-semibold mb-1" for="wl-b-loc">地點</label>
                  <input id="wl-b-loc" v-model="bought.location" type="text" class="form-control form-control-sm" list="wl-b-locs"
                    placeholder="輸入或選擇地點" autocomplete="off" required>
                  <datalist id="wl-b-locs">
                    <option v-for="loc in locations" :key="loc" :value="loc">{{ locLabel(loc) }}</option>
                  </datalist>
                </div>
                <div class="col-12 col-sm-5">
                  <label class="form-label small fw-semibold mb-1" for="wl-b-box">容器</label>
                  <input id="wl-b-box" v-model="bought.container" type="text" class="form-control form-control-sm" maxlength="100"
                    placeholder="選填" autocomplete="off">
                </div>
              </div>
            </template>
            <div v-if="boughtRow.register && bought.register" class="mb-1">
              <label class="form-label small fw-semibold mb-1" for="wl-b-note">備註</label>
              <input id="wl-b-note" v-model="bought.note" type="text" class="form-control form-control-sm" :maxlength="NOTE_MAX"
                placeholder="選填" autocomplete="off">
            </div>
            <div class="d-flex justify-content-end gap-2 mt-3">
              <button type="button" class="btn btn-secondary" @click="boughtOpen = false">取消</button>
              <button type="submit" class="btn btn-success" :disabled="boughtSaving">
                <span v-if="boughtSaving" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                <i v-else class="bi bi-check-lg me-1"></i>確定</button>
            </div>
          </form>
        </SfModal>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { zhEnLabel } from '@/utils/navFormat'
import BuyPlace from '@/components/BuyPlace.vue'
import { lastStockLocation, rememberStockLocation } from '@/utils/stockLocation'
import { computed, inject, onBeforeUnmount, reactive, ref, useId, watch } from 'vue'
import SfState from '@/components/SfState.vue'
import SfModal from '@/components/SfModal.vue'
import RowActions from '@/components/RowActions.vue'
import ItemPriceDetail from '@/components/ItemPriceDetail.vue'
import VehiclePriceDetail from '@/components/VehiclePriceDetail.vue'
import MineralBuyPanel from '@/components/MineralBuyPanel.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SfToggle from '@/components/SfToggle.vue'
import { normTag, tagStyle, toggleTagLimited } from '@/utils/tagColor'
import { persistState, readStored } from '@/composables/useStoredState'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { toast } from '@/utils/toast'
import { wishlist } from '@/utils/myWishlist'

const MAX_QUANTITY = 9999
const NOTE_MAX = 200

const { activePane, isGuest, fmtAuec, fmtUsd, playerAuth, locations, locLabel, homeLocation, ensureLocations,
  afterWishlistStock } = inject('myPlayerPage')
const { fleetTagOptions, fleetLoaded, loadFleet, fleetTagsPerUnit, fleetTagMaxLen } = inject('myFleet')
const modalId = `wl-buy-${useId()}`

const rows = ref([])
const loading = ref(false)
const loaded = ref(false)
const error = ref('')
let stale = false
const savingId = ref('')
const removingId = ref('')
const buyOpen = ref(false)
const buyRow = ref(null)

// ── 篩選（前端，記在這台瀏覽器）──
const PRICE_OPTIONS = [{ value: 'yes', label: '有' }, { value: 'no', label: '沒有' }]
const FILTER_KEY = 'sc_wishlist_filter_v1'
const FILTER_DEFAULTS = { q: '', kind: '', price: '', missing: '' }
const savedFilter = readStored(FILTER_KEY)
const filter = reactive(Object.fromEntries(Object.entries(FILTER_DEFAULTS)
  .map(([k, d]) => [k, typeof savedFilter[k] === 'string' ? savedFilter[k] : d])))
persistState(FILTER_KEY, () => ({ ...filter }))
const { isPhone } = useBreakpoint()
const countOf = pred => rows.value.filter(pred).length
// 種類只列清單裡有的（名稱用後端的 kind_label），旁邊帶件數
const kindOptions = computed(() => {
  const m = new Map()
  for (const r of rows.value) {
    const o = m.get(r.kind) || { value: r.kind, label: r.kind_label || r.kind, count: 0 }
    o.count += 1
    m.set(r.kind, o)
  }
  return [...m.values()]
})
const missingCount = computed(() => countOf(r => r.missing))
const MISSING_OPTIONS = [{ value: 'yes', label: '只看已下架' }, { value: 'no', label: '排除已下架' }]
const norm = s => String(s || '').toLowerCase()
const shown = computed(() => {
  const q = norm(filter.q).trim()
  return rows.value.filter(r => (!q || [r.name, r.name_zh, r.note].some(t => norm(t).includes(q)))
    && (!filter.kind || r.kind === filter.kind)
    && (!filter.price || !!r.price === (filter.price === 'yes'))
    && (!filter.missing || !missingCount.value || !!r.missing === (filter.missing === 'yes')))
})
const sheetCount = computed(() => [filter.kind, filter.price, missingCount.value ? filter.missing : ''].filter(Boolean).length)
const hasFilter = computed(() => !!filter.q.trim() || sheetCount.value > 0)
function clearFilters() { Object.assign(filter, FILTER_DEFAULTS) }

const hasVehicles = computed(() => shown.value.some(r => r.kind === 'vehicle'))
const visible = computed(() => !isGuest.value && activePane.value === 'wishlist')

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await playerAuth.playerFetch('/player/wishlist')
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) throw new Error(body?.message || '讀取失敗')
    rows.value = body.data || []
    wishlist.setRows(rows.value)
    loaded.value = true
    stale = false
  } catch (e) {
    error.value = e.message || '讀取失敗'
  } finally {
    loading.value = false
  }
}

watch(visible, v => { if (v && (!loaded.value || stale)) load() }, { immediate: true })
// 在資料庫各頁加入／移出：正在看就馬上重載，不然下次切進來再載
// 這裡自己移出的不用重載（下面 remove 直接從列表拿掉）
let selfChange = false
const off = wishlist.onChanged(() => {
  if (selfChange) return
  if (visible.value) load()
  else stale = true
})
onBeforeUnmount(off)
watch(isGuest, g => { if (g) { rows.value = []; loaded.value = false } })

async function update(row, patch) {
  savingId.value = row._id
  const res = await playerAuth.playerFetch(`/player/wishlist/${encodeURIComponent(row._id)}`, { method: 'PUT', body: JSON.stringify(patch) })
  const body = res ? await res.json().catch(() => null) : null
  savingId.value = ''
  if (!res?.ok || !body?.success) {
    toast(body?.message || '儲存失敗，請稍後再試', 'warning')
    return null
  }
  return body.data
}

async function saveQuantity(row, input) {
  const q = Math.min(MAX_QUANTITY, Math.max(1, Math.round(Number(input.value) || 1)))
  if (q === row.quantity) { input.value = q; return }
  const data = await update(row, { quantity: q })
  if (!data) { input.value = row.quantity; return }
  // 小計在前端重算（規則同後端 list_for_player），合計是 computed，不用整份重載
  row.quantity = data.quantity
  row.subtotal_auec = row.price ? row.price.buy_min * row.quantity : null
  row.subtotal_usd = row.usd ? row.usd * row.quantity : null
  toast('已更新數量', 'success')
}

// 合計：只算目前顯示（符合篩選）的項目；數量改了、移出了也跟著變
const totals = computed(() => {
  const t = { auec: 0, auec_missing: 0, usd: 0, usd_missing: 0 }
  for (const r of shown.value) {
    if (r.subtotal_auec != null) t.auec += r.subtotal_auec
    else t.auec_missing += 1
    if (r.kind === 'vehicle') {
      if (r.subtotal_usd != null) t.usd += r.subtotal_usd
      else t.usd_missing += 1
    }
  }
  return { ...t, auec: Math.round(t.auec * 100) / 100, usd: Math.round(t.usd * 100) / 100 }
})

async function saveNote(row, input) {
  const note = input.value.trim()
  if (note === row.note) return
  const data = await update(row, { note })
  if (!data) { input.value = row.note; return }
  row.note = data.note
  input.value = data.note
  toast('已儲存備註', 'success')
}

async function remove(row) {
  removingId.value = row._id
  selfChange = true
  const ok = await wishlist.remove(playerAuth.playerFetch, row._id, row.name_zh || row.name)
  selfChange = false
  removingId.value = ''
  if (ok) {
    rows.value = rows.value.filter(r => r._id !== row._id)
  }
}

// ── 已購買 ──
const boughtOpen = ref(false)
const boughtRow = ref(null)
const boughtSaving = ref(false)
const bought = reactive({ quantity: 1, register: true, tags: [], note: '', location: '', container: '' })
const tagDraft = ref('')
const boughtTagOptions = computed(() => [...fleetTagOptions.value,
  ...bought.tags.filter(t => !fleetTagOptions.value.some(o => o.value === t)).map(t => ({ value: t, label: t }))])
function toggleBoughtTag(tag, on) {
  const next = toggleTagLimited(bought.tags, tag, on, fleetTagsPerUnit.value)
  if (!next) return toast(`每艘最多 ${fleetTagsPerUnit.value} 個標籤`, 'warning')
  bought.tags = next
  return true
}
function addBoughtTag() {
  const tag = normTag(tagDraft.value)
  if (!tag) return
  if (toggleBoughtTag(tag, true)) tagDraft.value = ''
}
function openBought(row) {
  boughtRow.value = row
  Object.assign(bought, { quantity: row.quantity, register: true, tags: [], note: row.note || '',
    location: row.register === 'inventory' ? (lastStockLocation() || homeLocation.value || '') : '', container: '' })
  tagDraft.value = ''
  if (row.register === 'fleet' && !fleetLoaded.value) loadFleet()
  if (row.register === 'inventory') ensureLocations()
  boughtOpen.value = true
}
async function submitBought() {
  const row = boughtRow.value
  if (!row || boughtSaving.value) return
  const qty = Math.round(Number(bought.quantity))
  if (!(qty >= 1 && qty <= row.quantity)) return toast(`數量要在 1～${row.quantity} 之間`, 'warning')
  const reg = !!row.register && bought.register
  const payload = { quantity: qty, register: reg }
  if (reg) payload.note = bought.note.trim()
  if (reg && row.register === 'fleet') payload.tags = bought.tags
  if (reg && row.register === 'inventory') {
    if (!bought.location.trim()) return toast('請選擇要放在哪個地點', 'warning')
    Object.assign(payload, { location: bought.location.trim(), container: bought.container.trim() })
  }
  boughtSaving.value = true
  const res = await playerAuth.playerFetch(`/player/wishlist/${encodeURIComponent(row._id)}/purchase`,
    { method: 'POST', body: JSON.stringify(payload) })
  const body = res ? await res.json().catch(() => null) : null
  boughtSaving.value = false
  if (!res?.ok || !body?.success) return toast(body?.message || '登記失敗，請稍後再試', 'warning')
  const d = body.data
  boughtOpen.value = false
  if (d.removed) {
    rows.value = rows.value.filter(r => r._id !== row._id)
    wishlist.setRows(rows.value)
  } else {
    row.quantity = d.remaining
    row.subtotal_auec = row.price ? row.price.buy_min * row.quantity : null
    row.subtotal_usd = row.usd ? row.usd * row.quantity : null
  }
  const name = row.name_zh || row.name
  let msg = `${name}：已購買 ${d.quantity}`
  if (d.registered === 'fleet') {
    msg += ` 艘，已登記到艦隊（共 ${d.fleet.quantity} 艘）`
    loadFleet()
  } else if (d.registered === 'inventory') {
    msg += ` 個，已放進倉庫 ${locLabel(d.inventory.location)}`
    rememberStockLocation(d.inventory.location)
    afterWishlistStock()
  }
  toast(d.removed ? `${msg}，已移出願望清單` : `${msg}，清單還剩 ${d.remaining}`, 'success')
}

function openBuy(row) {
  buyRow.value = row
  buyOpen.value = true
}
</script>

<style scoped>
.wl-qty { width: 5.5rem; display: inline-block; text-align: right; }
.wl-note { min-width: 10rem; }
.wl-tag-input { width: 9rem; }
.wl-totals { display: flex; flex-wrap: wrap; gap: .5rem 1.5rem; align-items: baseline; font-size: var(--sf-fs-base); }
@media (max-width: 767.98px) {
  .wl-note { min-width: 0; width: 100%; }
  .wl-table td[data-label="備註"] { flex-basis: 100% !important; margin-top: .35rem; }
}
</style>
