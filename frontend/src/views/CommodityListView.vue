<!--
  後台「商品資料庫」（唯讀）：UEX Corp API 的商品清單（uex_commodities）。

  資料由「資料同步排程」的 UEX 項目同步（需要 UEX token，見 src/models/app_setting.py），
  API 是 GET /mining/uex-commodities/detail（src/models/uex_commodity.py 的 list_detail）。
  約兩三百筆，一次載入、篩選排序都在前端做，比照礦物資料庫（MiningView.vue）。

  每筆附上「關聯礦物」：礦物資料庫依英文名稱自動對應到的（或在礦物資料庫手動指定的）
  礦物；精煉品與原礦兩筆都看得到關聯。要改關聯到 後台 › 礦物 › 礦物分頁。

  中文名稱：UEX 只有英文，用 utils/translations.js 查資料庫 sc_translations
  （先查礦物，再查物品），查不到顯示「—」。

  另外兩個分頁直接列出資料庫內容，方便檢查同步下來的資料：
    - 商品價格：uex_commodities_prices（components/UexCommodityPriceTable.vue，後端分頁）
    - 交易終端：uex_terminals（components/UexTerminalTable.vue）
  分頁記在網址 ?tab=prices|terminals。
  「玩家頁面」欄：PlayerVisibleToggle（dataset commodities，src/models/visibility.py）；不顯示的商品不出現在
  玩家頁的貨物選單（合約分配、航線）與「商品購買地點」的商品清單。
-->
<template>
  <div>
    <h5 class="mb-3 fw-bold"><i class="bi bi-boxes me-2 text-primary"></i>商品資料庫</h5>

    <ul class="nav nav-tabs mb-3">
      <li v-for="t in TABS" :key="t.key" class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === t.key }" @click="tab = t.key">
          {{ t.label }}
        </button>
      </li>
    </ul>

    <UexCommodityPriceTable v-if="tab === 'prices'" />
    <UexTerminalTable v-else-if="tab === 'terminals'" />

    <template v-else>
    <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；篩選在前端做，打字即篩 -->
    <AdminSearchCard :active="hasActiveFilters" @clear="resetFilters">
      <AdminSearchField label="縮寫／商品（英文／中文）" for-id="commodity-q" col="col-12 col-md-6 col-xl-3">
        <input id="commodity-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="輸入縮寫或商品名稱">
      </AdminSearchField>
      <AdminSearchField label="類別" for-id="commodity-kind">
        <MultiSelectFilter id="commodity-kind" v-model="kinds" label="類別" :options="kindOptions" block placeholder="全部" />
      </AdminSearchField>
      <AdminSearchField label="屬性" for-id="commodity-flag" col="col-6 col-md-3 col-xl">
        <select id="commodity-flag" v-model="flag" class="form-select form-select-sm">
          <option value="">全部</option>
          <option v-for="f in FLAGS" :key="f.key" :value="f.key">{{ f.label }}</option>
        </select>
      </AdminSearchField>
      <AdminSearchField label="關聯礦物" for-id="commodity-linked" col="col-6 col-md-3 col-xl">
        <SfChoice id="commodity-linked" v-model="linked" :options="[{ value: '1', label: '有' }, { value: '0', label: '無' }]" label="關聯礦物" />
      </AdminSearchField>
      <AdminSearchField label="玩家頁面" for-id="commodity-visible" col="col-6 col-md-3 col-xl">
        <SfChoice id="commodity-visible" v-model="playerVisible" :options="VISIBLE_CHOICES" label="玩家頁面" />
      </AdminSearchField>
      <template #summary>
        <template v-if="hasActiveFilters">符合 {{ filtered.length }} 筆 · </template>共 {{ rows.length }} 筆
      </template>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <th class="ps-3 sortable" @click="setSort('code')">縮寫<SortIcon k="code" /></th>
                <th class="sortable" @click="setSort('name')">商品（英文）<SortIcon k="name" /></th>
                <th>中文</th>
                <th class="sortable" @click="setSort('kind')">類別<SortIcon k="kind" /></th>
                <th class="text-end sortable" @click="setSort('price_buy')">參考買價<SortIcon k="price_buy" /></th>
                <th class="text-end sortable" @click="setSort('price_sell')">參考賣價<SortIcon k="price_sell" /></th>
                <th>屬性</th>
                <th>關聯礦物</th>
                <th class="pe-3 sortable" @click="setSort('player_visible')">玩家頁面<SortIcon k="player_visible" /></th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="9" :loading="loading" :error="loadFailed ? '讀取商品資料失敗。' : ''"
                :empty="!filtered.length" :empty-text="rows.length ? '沒有符合條件的商品' : '還沒有商品資料'" @retry="load">
              <tr v-for="r in filtered" :key="r.id">
                <td class="ps-3">
                  <span v-if="r.code" class="badge bg-primary-subtle text-primary-emphasis font-monospace code-badge">{{ r.code }}</span>
                  <span v-else class="text-muted">—</span>
                </td>
                <td class="fw-semibold">{{ r.name }}</td>
                <td><span v-if="r.zh">{{ r.zh }}</span><span v-else class="text-muted">—</span></td>
                <td class="small">{{ r.kind || '—' }}</td>
                <td class="small text-end text-nowrap">{{ fmtPrice(r.price_buy) }}</td>
                <td class="small text-end text-nowrap">{{ fmtPrice(r.price_sell) }}</td>
                <td class="small">
                  <span v-for="f in flagsOf(r)" :key="f.key" class="badge me-1" :class="f.cls">{{ f.label }}</span>
                  <span v-if="!flagsOf(r).length" class="text-muted">—</span>
                </td>
                <td class="small">
                  <span v-if="!r.minerals.length" class="text-muted">—</span>
                  <div v-for="m in r.minerals" :key="m.resource_key + (m.as_raw ? '/raw' : '')">
                    {{ m.zh ? `${m.zh}（${m.resource_name}）` : m.resource_name }}
                    <span v-if="m.as_raw" class="text-muted">· 原礦</span>
                    <span v-if="m.source === 'manual'" class="badge bg-secondary-subtle text-secondary-emphasis ms-1">手動</span>
                  </div>
                </td>
                <td class="pe-3">
                  <PlayerVisibleToggle v-if="r._id" dataset="commodities" :doc-id="String(r._id)" :row="r" />
                </td>
              </tr>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>
    </template>
  </div>
</template>

<script setup>
import SfChoice from '@/components/SfChoice.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import PlayerVisibleToggle from '@/components/PlayerVisibleToggle.vue'
import { VISIBLE_CHOICES } from '@/utils/adminChoices'
import { computed, h, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { miningApi } from '@/api'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import UexCommodityPriceTable from '@/components/UexCommodityPriceTable.vue'
import UexTerminalTable from '@/components/UexTerminalTable.vue'

const TABS = [
  { key: 'commodities', label: '商品' },
  { key: 'prices', label: '商品價格' },
  { key: 'terminals', label: '交易終端' },
]
const route = useRoute()
const router = useRouter()
const tab = ref(TABS.some(t => t.key === route.query.tab) ? route.query.tab : 'commodities')
watch(tab, (t) => {
  router.replace({ query: { ...route.query, tab: t === 'commodities' ? undefined : t } })
})
import { loadTranslations, translate } from '@/utils/translations'

// 屬性篩選與標籤（UEX 的 is_* 欄位，1／0）
const FLAGS = [
  { key: 'is_mineral',     label: '礦物',   cls: 'bg-info-subtle text-info-emphasis' },
  { key: 'is_raw',         label: '原礦',   cls: 'bg-secondary-subtle text-secondary-emphasis' },
  { key: 'is_refined',     label: '精煉',   cls: 'bg-success-subtle text-success-emphasis' },
  { key: 'is_harvestable', label: '可採集', cls: 'bg-success-subtle text-success-emphasis' },
  { key: 'is_buyable',     label: '可買',   cls: 'bg-primary-subtle text-primary-emphasis' },
  { key: 'is_sellable',    label: '可賣',   cls: 'bg-primary-subtle text-primary-emphasis' },
  { key: 'is_illegal',     label: '違禁',   cls: 'bg-danger-subtle text-danger-emphasis' },
  { key: 'is_explosive',   label: '易爆',   cls: 'bg-warning-subtle text-warning-emphasis' },
  { key: 'is_volatile_qt', label: '量子不穩定', cls: 'bg-warning-subtle text-warning-emphasis' },
  { key: 'is_volatile_time', label: '會變質', cls: 'bg-warning-subtle text-warning-emphasis' },
]

const rawRows = ref([])
const loading = ref(false)
const loadFailed = ref(false)

const query = ref('')
const kinds = ref([])
const flag = ref('')
const linked = ref('')
const playerVisible = ref('')   // '' 全部／'1' 顯示／'0' 不顯示   // '' 全部／'1' 有關聯礦物／'0' 沒有
const sortKey = ref('code')
const sortAsc = ref(true)

async function load() {
  loading.value = true
  loadFailed.value = false
  try {
    const res = await miningApi.uexCommodityDetail()
    const body = res?.ok ? await res.json().catch(() => null) : null
    if (!body?.success) {
      loadFailed.value = true
      return
    }
    rawRows.value = body.data || []
    const names = rawRows.value.map(r => r.name).filter(Boolean)
    loadTranslations('mining_resource', names)
    loadTranslations('item', names)
  } finally {
    loading.value = false
  }
}

const zhOf = name => (name ? translate('mining_resource', name) || translate('item', name) || '' : '')

const rows = computed(() => rawRows.value.map(r => ({
  ...r,
  zh: zhOf(r.name),
  minerals: (r.minerals || []).map(m => ({
    ...m, zh: translate('mining_resource', m.resource_name) || m.resource_name_zh || '',
  })),
})))

const kindOptions = computed(() =>
  [...new Set(rawRows.value.map(r => r.kind).filter(Boolean))].sort().map(k => ({ value: k, label: k })))

const flagsOf = r => FLAGS.filter(f => r[f.key])

const hasActiveFilters = computed(() => !!(query.value.trim() || kinds.value.length || flag.value || linked.value
  || playerVisible.value))

function resetFilters() {
  query.value = ''
  kinds.value = []
  flag.value = ''
  linked.value = ''
  playerVisible.value = ''
}

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  const out = rows.value.filter(r =>
    (!q || [r.code, r.name, r.zh, ...r.minerals.flatMap(m => [m.resource_name, m.zh])]
      .some(t => (t || '').toLowerCase().includes(q)))
    && (!kinds.value.length || kinds.value.includes(r.kind))
    && (!flag.value || r[flag.value])
    && (!linked.value || (r.minerals.length > 0) === (linked.value === '1'))
    && (!playerVisible.value || (r.player_visible !== false) === (playerVisible.value === '1')))
  const key = sortKey.value
  const dir = sortAsc.value ? 1 : -1
  return out.sort((a, b) => {
    const x = a[key], y = b[key]
    // 空值一律排最後
    if (x === null || x === undefined || x === '') return 1
    if (y === null || y === undefined || y === '') return -1
    return (typeof x === 'number' ? x - y : String(x).localeCompare(String(y))) * dir
  })
})

function setSort(key) {
  if (sortKey.value === key) sortAsc.value = !sortAsc.value
  else { sortKey.value = key; sortAsc.value = !key.startsWith('price') }
}

const SortIcon = (props) => h('i', {
  class: ['bi', 'ms-1', sortKey.value !== props.k ? 'bi-arrow-down-up text-muted opacity-50'
    : (sortAsc.value ? 'bi-sort-up' : 'bi-sort-down')],
})
SortIcon.props = ['k']

function fmtPrice(v) {
  if (v === null || v === undefined || v === '' || Number(v) === 0) return '—'
  return `${Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 })} aUEC`
}

onMounted(load)
</script>

<style scoped>
.sortable { cursor: pointer; user-select: none; white-space: nowrap; }
.code-badge { font-size: .85rem; }
</style>
