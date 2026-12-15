<!--
  後台「礦物」頁：直接看礦物資料庫（唯讀）。

  跟玩家頁的「工具箱 › 礦物回波」（components/MiningLookup.vue，回波反查／訊號參考）
  刻意分開——後台是用來檢查資料庫內容與中文對照，不提供玩家端的查詢功能。

  資料：
    - 礦床：mining_deposit_master（GET /mining/deposits）
    - 地點：mining_location_master（GET /mining/locations，礦床已展開成名稱）
    - 礦物：沒有獨立的 collection，從礦床的成分（parts）彙整而來
    - UEX 縮寫：parts[].uex，後端依英文名稱對應 uex_commodities（UEX 同步項目），
      對不到可以在礦物分頁手動指定（見 src/models/uex_commodity.py）
  三者都由 tasks/scdata_sync.py 從 scunpacked-data 同步。
    - 精煉站分頁：UEX 精煉資料（uex_refinery_yields／methods／audits／capacities）原樣列出，
      走後台「資料庫檢視」同一支 API（/data/collections/<name>）。資料量小（約 270 個
  礦床、60 多個地點），一次載入、篩選都在前端做。

  網址：目前分頁記在 ?tab=deposits|locations|refinery（礦物不寫）；精煉站的子資料表記在 rt，
  表內條件、排序、頁碼記在 dc_*（見 components/DataCollectionTable.vue 的 url-prefix），換分頁／子表時清掉。
  礦物／礦床／地點分頁的搜尋條件記在 mn_*（composables/useAdminUrlState.js）：mn_q 名稱、mn_tier Tier
  （礦物、礦床）、mn_sys 星系（地點）、mn_nozh 只看沒有中文、mn_vis 玩家頁面 0/1；精煉站分頁不寫。

  玩家頁面顯示：三個分頁都有開關（PlayerVisibleToggle，規則見 src/models/visibility.py）。
  礦床、地點的狀態在各自的文件上；礦物沒有文件，狀態另外拿（GET /item/visibility/minerals）。
  玩家端的 /mining/deposits、/mining/locations 後端本來就會拿掉不顯示的。

  取得方式（礦物分頁）：要先完成特殊行動、任務、活動才挖得到的礦物（例如 Carinite），遊戲資料沒有，
  管理員在這裡手動填寫（mineral_sources，GET／PUT／DELETE /mining/sources，見 src/models/mineral_source.py），
  玩家頁「資料庫 › 礦物」顯示。

  中文對照：一律用 utils/translations.js 即時查資料庫 sc_translations（跟全站
  同一個來源），查不到才退回同步當下存進礦床／地點文件的 *_zh 快照。
  「只看沒有中文」用來找翻譯包缺的條目（要補的話加到
  src/data/sc_translation_manual.json）。
-->
<template>
  <div>
    <h5 class="mb-3 fw-bold"><i class="bi bi-gem me-2 text-primary"></i>礦物資料庫</h5>

    <ul class="nav nav-tabs mb-3">
      <li v-for="t in TABS" :key="t.key" class="nav-item">
        <button type="button" class="nav-link" :class="{ active: tab === t.key }" @click="tab = t.key">
          {{ t.label }}
          <span v-if="counts[t.key] !== undefined" class="badge bg-secondary-subtle text-secondary-emphasis ms-1">{{ counts[t.key] }}</span>
        </button>
      </li>
    </ul>

    <!-- 搜尋卡：條件照目前分頁的列表欄位排（見 components/AdminSearchCard.vue）；篩選在前端即時做 -->
    <!-- ══ 精煉站：UEX 精煉資料原樣列出（產量加成／精煉方式／玩家精煉紀錄／容量），見 components/DataCollectionTable.vue ══ -->
    <template v-if="tab === 'refinery'">
      <ul class="nav nav-pills mb-3">
        <li v-for="r in REFINERY_TABLES" :key="r.key" class="nav-item">
          <button type="button" class="nav-link py-1" :class="{ active: refineryTable === r.key }" @click="refineryTable = r.key">{{ r.label }}</button>
        </li>
      </ul>
      <DataCollectionTable :collection="refineryTable" url-prefix="dc_" />
    </template>

    <template v-else>
    <AdminSearchCard :key="tab" :active="hasActiveFilters" :copy-link="mnUrl.flushNow" @clear="resetFilters">
      <AdminSearchField :label="QUERY_LABELS[tab]" :for-id="`mining-${tab}-q`" col="col-12 col-md-6 col-xl-3">
        <input :id="`mining-${tab}-q`" v-model="query" type="search" class="form-control form-control-sm" placeholder="輸入名稱">
      </AdminSearchField>
      <AdminSearchField v-if="tab !== 'locations'" label="Tier" :for-id="`mining-${tab}-tier`" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter :id="`mining-${tab}-tier`" v-model="tiers" label="Tier" :options="tierOptions" block placeholder="全部" />
      </AdminSearchField>
      <AdminSearchField v-else label="星系" for-id="mining-locations-system" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="mining-locations-system" v-model="systems" label="星系" :options="systemOptions" block placeholder="全部" />
      </AdminSearchField>
      <AdminSearchField label="玩家頁面" :for-id="`mining-${tab}-visible`" col="col-6 col-md-3 col-xl">
        <SfChoice :id="`mining-${tab}-visible`" v-model="playerVisible" :options="VISIBLE_CHOICES" label="玩家頁面" />
      </AdminSearchField>
      <template #options>
        <SfToggle v-model="missingZhOnly">只看沒有中文</SfToggle>
      </template>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <!-- ── 礦物 ── -->
          <table v-if="tab === 'minerals'" class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="mineralSort" field="name" class="ps-3">礦物（英文）</SortTh>
                <SortTh :sort="mineralSort" field="zh">中文</SortTh>
                <SortTh :sort="mineralSort" field="key">Key</SortTh>
                <SortTh :sort="mineralSort" field="uex">UEX 縮寫</SortTh>
                <SortTh :sort="mineralSort" field="signature" class="text-end">RS</SortTh>
                <SortTh :sort="mineralSort" field="deposits">所在礦床</SortTh>
                <th class="text-nowrap">取得方式</th>
                <th class="pe-3 text-nowrap">玩家頁面</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="8" :loading="loading" :error="loadError"
                :empty="!filteredMinerals.length" :empty-text="emptyText" @retry="load">
              <template v-for="m in mineralSort.sorted.value" :key="m.key">
              <tr>
                <td class="ps-3 fw-semibold">{{ m.name }}</td>
                <td><ZhCell :zh="m.zh" /></td>
                <td class="small text-muted font-monospace">{{ m.key }}</td>
                <td class="small text-nowrap">
                  <!-- UEX 商品縮寫：依英文名稱自動對應，對不到或對錯可以手動指定（src/models/uex_commodity.py） -->
                  <div class="d-flex align-items-center gap-1">
                    <span v-if="m.uex?.code" class="badge bg-primary-subtle text-primary-emphasis font-monospace uex-code"
                      :title="m.uex.name">{{ m.uex.code }}</span>
                    <span v-else class="text-muted">—</span>
                    <span v-if="m.uex?.raw_code" class="text-muted font-monospace" title="原礦">{{ m.uex.raw_code }}</span>
                    <span v-if="m.uex?.source === 'manual'" class="badge bg-secondary-subtle text-secondary-emphasis">手動</span>
                  </div>
                  <select v-if="canWrite && uexCommodities.length" class="form-select form-select-sm mt-1 uex-select"
                    :value="uexSelectValue(m)" :disabled="savingUex === m.key" :aria-label="`${m.name} 的 UEX 商品`"
                    @change="setUex(m, $event.target.value)">
                    <option value="__auto__">自動比對</option>
                    <option value="">不關聯</option>
                    <option v-for="c in uexCommodities" :key="c.id" :value="c.id">{{ c.code || '—' }} · {{ c.name }}</option>
                  </select>
                </td>
                <td class="small text-end text-nowrap">
                  <span v-if="!m.signatures.length" class="text-muted">—</span>
                  <template v-else>{{ m.signatures.map(fmtInt).join('／') }}</template>
                </td>
                <td class="small">
                  <details>
                    <summary>{{ m.deposits.length }} 個礦床</summary>
                    <ul class="list-unstyled mb-0 mt-1">
                      <li v-for="d in m.deposits" :key="d.id">
                        {{ pair(d.name, d.zh) }}
                        <span class="text-muted">· {{ d.tier || '—' }} · RS {{ fmtInt(d.signature) }} · {{ fmtRange(d.min, d.max) }} · 機率 {{ fmtPct(d.probability) }}</span>
                      </li>
                    </ul>
                  </details>
                </td>
                <td class="small">
                  <!-- 取得方式（mineral_sources）：特殊行動、任務獎勵…；遊戲資料標不出產地的礦物在這裡補 -->
                  <span v-for="k in (sources[m.key]?.methods || [])" :key="k" class="badge bg-warning-subtle text-warning-emphasis me-1">{{ methodLabel(k) }}</span>
                  <span v-if="sources[m.key] && !sources[m.key].methods?.length" class="text-muted me-1">有說明</span>
                  <span v-if="!sources[m.key] && autoSources[m.key]" class="badge bg-secondary-subtle text-secondary-emphasis me-1"
                    title="Star Citizen Wiki API 標成可開採、但沒有產地（排程同步自動判斷）；手動填寫後以手填為主">自動：需特殊取得</span>
                  <span v-if="!sources[m.key] && !autoSources[m.key]" class="text-muted me-1">—</span>
                  <button v-if="canWrite" type="button" class="btn btn-sm btn-outline-primary py-0 px-1"
                    :aria-label="`編輯 ${m.name} 的取得方式`" @click="openSource(m)"><i class="bi bi-pencil"></i></button>
                </td>
                <td class="pe-3">
                  <PlayerVisibleToggle dataset="minerals" :doc-id="m.key" :row="mineralState(m.key)" />
                </td>
              </tr>
              <tr v-if="srcEdit && srcEdit.key === m.key" class="table-active">
                <td colspan="8" class="px-3 py-3">
                  <div class="fw-semibold mb-2">{{ m.name }} 的取得方式</div>
                  <div class="d-flex flex-wrap gap-3 mb-2">
                    <div v-for="(label, k) in methodsLabel" :key="k" class="form-check mb-0">
                      <input :id="`src-${k}`" v-model="srcEdit.methods" class="form-check-input" type="checkbox" :value="k">
                      <label class="form-check-label" :for="`src-${k}`">{{ label }}</label>
                    </div>
                  </div>
                  <label class="form-label small mb-1" for="src-desc">說明（Markdown：要先完成什麼、在哪裡挖…）</label>
                  <textarea id="src-desc" v-model="srcEdit.description" class="form-control form-control-sm mb-2" rows="4" maxlength="5000"></textarea>
                  <div class="row g-2 mb-2">
                    <div class="col-md-6">
                      <label class="form-label small mb-1" for="src-locs">相關地點（一行一個）</label>
                      <textarea id="src-locs" v-model="srcEdit.locationsText" class="form-control form-control-sm" rows="2"></textarea>
                    </div>
                    <div class="col-md-6">
                      <label class="form-label small mb-1" for="src-url">參考連結</label>
                      <input id="src-url" v-model="srcEdit.source_url" type="url" class="form-control form-control-sm" placeholder="https://">
                    </div>
                  </div>
                  <div v-if="srcError" class="small text-danger mb-2">{{ srcError }}</div>
                  <div class="d-flex gap-2">
                    <button type="button" class="btn btn-sm btn-primary" :disabled="srcSaving" @click="saveSource(m)">
                      <span v-if="srcSaving" class="spinner-border spinner-border-sm me-1"></span>儲存</button>
                    <button type="button" class="btn btn-sm btn-outline-secondary" @click="srcEdit = null">取消</button>
                    <button v-if="sources[m.key]" type="button" class="btn btn-sm btn-outline-danger ms-auto" :disabled="srcSaving"
                      @click="removeSource(m)">刪除</button>
                  </div>
                </td>
              </tr>
              </template>
              </SfStateRow>
            </tbody>
          </table>

          <!-- ── 礦床 ── -->
          <table v-else-if="tab === 'deposits'" class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="depositSort" field="deposit_name" class="ps-3">礦床（英文）</SortTh>
                <SortTh :sort="depositSort" field="zh">中文</SortTh>
                <SortTh :sort="depositSort" field="tier">Tier</SortTh>
                <SortTh :sort="depositSort" field="signature" class="text-end">RS</SortTh>
                <SortTh :sort="depositSort" field="parts">成分</SortTh>
                <SortTh :sort="depositSort" field="locations">出現地點</SortTh>
                <th class="pe-3 text-nowrap">玩家頁面</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="7" :loading="loading" :error="loadError"
                :empty="!filteredDeposits.length" :empty-text="emptyText" @retry="load">
              <tr v-for="d in depositSort.sorted.value" :key="d._id">
                <td class="ps-3">
                  <div class="fw-semibold">{{ d.deposit_name }}</div>
                  <div class="small text-muted font-monospace">{{ d.key }}</div>
                </td>
                <td><ZhCell :zh="d.zh" /></td>
                <td class="small">{{ d.tier || '—' }}</td>
                <td class="text-end small">{{ fmtInt(d.signature) }}</td>
                <td class="small">
                  <div v-for="(p, idx) in d.parts" :key="idx">
                    {{ pair(p.resource_name || p.resource_key, p.zh) }}
                    <span v-if="p.uex?.code" class="badge bg-primary-subtle text-primary-emphasis font-monospace ms-1">{{ p.uex.code }}</span>
                    <span class="text-muted">· {{ fmtRange(p.min_percentage, p.max_percentage) }} · 機率 {{ fmtPct(p.probability) }}</span>
                  </div>
                </td>
                <td class="small">
                  <span v-if="!d.locations.length" class="text-muted">—</span>
                  <details v-else>
                    <summary>{{ d.locations.length }} 個地點</summary>
                    <ul class="list-unstyled mb-0 mt-1">
                      <li v-for="loc in d.locations" :key="loc.key">
                        {{ pair(loc.name, loc.zh) }}<span class="text-muted"> · {{ loc.system || '—' }}</span>
                      </li>
                    </ul>
                  </details>
                </td>
                <td class="pe-3">
                  <PlayerVisibleToggle dataset="mining_deposits" :doc-id="d._id" :row="depositById.get(d._id) || d" />
                </td>
              </tr>
              </SfStateRow>
            </tbody>
          </table>

          <!-- ── 地點 ── -->
          <table v-else class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="locSort" field="location_name" class="ps-3">地點（英文）</SortTh>
                <SortTh :sort="locSort" field="zh">中文</SortTh>
                <SortTh :sort="locSort" field="system">星系</SortTh>
                <SortTh :sort="locSort" field="groups">礦床群組</SortTh>
                <th class="pe-3 text-nowrap">玩家頁面</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="5" :loading="loading" :error="loadError"
                :empty="!filteredLocations.length" :empty-text="emptyText" @retry="load">
              <tr v-for="loc in locSort.sorted.value" :key="loc._id">
                <td class="ps-3">
                  <div class="fw-semibold">{{ loc.location_name }}</div>
                  <div class="small text-muted font-monospace">{{ loc.provider_name }}</div>
                </td>
                <td><ZhCell :zh="loc.zh" /></td>
                <td class="small">{{ loc.system || '—' }}</td>
                <td class="small">
                  <details v-for="g in loc.groups" :key="g.group_name">
                    <summary>
                      {{ g.group_name }}
                      <span class="text-muted">· {{ fmtPct(g.group_probability) }} · {{ g.deposits.length }} 個礦床</span>
                    </summary>
                    <ul class="list-unstyled mb-1 mt-1 ms-3">
                      <li v-for="dep in g.deposits" :key="dep.resource_uuid">
                        <template v-if="dep.deposit_name">{{ pair(dep.deposit_name, dep.zh) }}</template>
                        <span v-else class="text-muted font-monospace">{{ dep.resource_uuid }}</span>
                        <span class="text-muted"> · {{ dep.tier || '—' }} · {{ fmtPct(dep.relative_probability) }}</span>
                      </li>
                    </ul>
                  </details>
                </td>
                <td class="pe-3">
                  <PlayerVisibleToggle dataset="mining_locations" :doc-id="loc._id" :row="locationById.get(loc._id) || loc" />
                </td>
              </tr>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div v-if="!loading && !loadFailed" class="small text-muted mt-2">
      共 {{ currentTotal }} 筆<span v-if="hasActiveFilters"> · 符合 {{ currentShown }} 筆</span>
    </div>
    </template>
  </div>
</template>

<script setup>
import SfToggle from '@/components/SfToggle.vue'
import SfChoice from '@/components/SfChoice.vue'
import { computed, h, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { miningApi, visibilityApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import PlayerVisibleToggle from '@/components/PlayerVisibleToggle.vue'
import SortTh from '@/components/SortTh.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import DataCollectionTable from '@/components/DataCollectionTable.vue'
import { useTableSort } from '@/composables/useTableSort'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { urlArr, urlStr } from '@/composables/useUrlSync'
import { loadTranslations, translate } from '@/utils/translations'
import { ownSignatures } from '@/utils/miningSignature'
// 玩家頁面：膠囊單選（再點一次取消＝全部）
const VISIBLE_CHOICES = [{ value: '1', label: '顯示' }, { value: '0', label: '不顯示' }]

const TABS = [
  { key: 'minerals',  label: '礦物' },
  { key: 'deposits',  label: '礦床' },
  { key: 'locations', label: '地點' },
  { key: 'refinery',  label: '精煉站' },
]
// 精煉站分頁的四張 UEX 資料表（同步項目「UEX 精煉」）
const REFINERY_TABLES = [
  { key: 'uex_refinery_yields', label: '產量加成' },
  { key: 'uex_refinery_methods', label: '精煉方式' },
  { key: 'uex_refinery_audits', label: '玩家精煉紀錄' },
  { key: 'uex_refinery_capacities', label: '精煉站容量' },
]
const route = useRoute()
const router = useRouter()
const refineryTable = ref(REFINERY_TABLES.some(r => r.key === route.query.rt) ? route.query.rt : REFINERY_TABLES[0].key)
const TIER_ORDER = ['common', 'uncommon', 'rare', 'epic', 'legendary']
const TIER_NONE = '__none__'

// 中文欄：有就顯示，沒有就淡色的「—」
const ZhCell = (props) => props.zh
  ? h('span', props.zh)
  : h('span', { class: 'text-muted' }, '—')
ZhCell.props = ['zh']

const tab = ref(TABS.some(t => t.key === route.query.tab) ? route.query.tab : 'minerals')

// 分頁／精煉站子表寫回網址；換了就清掉 DataCollectionTable 的 dc_* 條件（不然會套到別張表）
function writeTabUrl() {
  const q = Object.fromEntries(Object.entries(route.query).filter(([k]) => !k.startsWith('dc_')))
  q.tab = tab.value === 'minerals' ? undefined : tab.value
  q.rt = tab.value === 'refinery' && refineryTable.value !== REFINERY_TABLES[0].key ? refineryTable.value : undefined
  router.replace({ query: q })
}
watch([tab, refineryTable], writeTabUrl)
const rawDeposits  = ref([])
const rawLocations = ref([])
const loading    = ref(false)
const loadFailed = ref(false)

const query = ref('')
const tiers = ref([])
const systems = ref([])
const missingZhOnly = ref(false)
const playerVisible = ref('')

// 搜尋條件記在網址（mn_*）；Tier 只給礦物／礦床、星系只給地點（同下面切分頁時清掉的規則）
const mnUrl = useAdminUrlState('mn_', {
  active: () => tab.value !== 'refinery',
  read: q => {
    query.value = urlStr(q.q)
    if (tab.value === 'locations') systems.value = urlArr(q.sys)
    else tiers.value = urlArr(q.tier)
    missingZhOnly.value = urlStr(q.nozh) === '1'
    playerVisible.value = ['0', '1'].includes(urlStr(q.vis)) ? urlStr(q.vis) : ''
  },
  write: () => ({
    q: query.value.trim(),
    tier: tiers.value,
    sys: systems.value,
    nozh: missingZhOnly.value,
    vis: playerVisible.value,
  }),
})
// 礦物的玩家頁面顯示狀態 {resource_key: {...}}（礦物沒有自己的文件，另外拿）
const mineralStates = ref({})

// ── UEX 商品縮寫的手動指定（只有 admin／operator 能改）──
const auth = useAuthStore()
const canWrite = computed(() => auth.role === 'admin' || auth.role === 'operator')
const uexCommodities = ref([])
const savingUex = ref('')

async function loadUexCommodities() {
  const res = await miningApi.uexCommodities()
  const body = res?.ok ? await res.json().catch(() => null) : null
  uexCommodities.value = body?.success ? (body.data || []) : []
}

// 下拉的值：自動比對 → __auto__；手動不關聯 → ''；手動指定 → 那筆的 id
function uexSelectValue(m) {
  if (m.uex?.source !== 'manual') return '__auto__'
  return m.uex?.id || ''
}

async function setUex(m, value) {
  savingUex.value = m.key
  try {
    const res = await miningApi.setMineralUex(m.key, value === '__auto__' ? null : value)
    if (res?.ok) await load()
  } finally {
    savingUex.value = ''
  }
}

// 切分頁時，只對那一頁有意義的篩選清掉，避免看不到的條件還在作用
watch(tab, (t) => {
  if (t === 'locations') tiers.value = []
  else systems.value = []
})

// ── 取得方式（mineral_sources）──
const sources = ref({})        // {resource_key: {...}}
const autoSources = ref({})    // 自動判斷（Wiki API 可開採但沒有產地）
const methodsLabel = ref({})   // {代碼: 顯示文字}（後端給）
const methodLabel = k => methodsLabel.value[k] || k
const srcEdit = ref(null)
const srcSaving = ref(false)
const srcError = ref('')
async function loadSources() {
  const res = await miningApi.sources()
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (!body?.success) return
  sources.value = Object.fromEntries((body.data || []).map(d => [d.key, d]))
  autoSources.value = Object.fromEntries((body.auto || []).map(d => [d.key, d]))
  methodsLabel.value = body.methods_label || {}
}
function openSource(m) {
  const cur = sources.value[m.key] || {}
  srcError.value = ''
  srcEdit.value = { key: m.key, methods: [...(cur.methods || [])], description: cur.description || '',
    locationsText: (cur.locations || []).join('\n'), source_url: cur.source_url || '' }
}
async function saveSource(m) {
  const e = srcEdit.value
  srcSaving.value = true
  srcError.value = ''
  try {
    const res = await miningApi.setSource(m.key, { resource_name: m.name, methods: e.methods, description: e.description,
      locations: e.locationsText.split('\n').map(x => x.trim()).filter(Boolean), source_url: e.source_url.trim() })
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) { srcError.value = body?.message || '儲存失敗'; return }
    sources.value = { ...sources.value, [m.key]: body.data }
    srcEdit.value = null
  } finally {
    srcSaving.value = false
  }
}
async function removeSource(m) {
  srcSaving.value = true
  try {
    const res = await miningApi.deleteSource(m.key)
    if (res?.ok) {
      const next = { ...sources.value }
      delete next[m.key]
      sources.value = next
      srcEdit.value = null
    }
  } finally {
    srcSaving.value = false
  }
}

async function load() {
  loadSources()
  loading.value = true
  loadFailed.value = false
  try {
    const [depRes, locRes, visRes] = await Promise.all([
      miningApi.listDeposits(), miningApi.listLocations(), visibilityApi.minerals()])
    const vis = visRes?.ok ? await visRes.json().catch(() => null) : null
    const dep = depRes?.ok ? await depRes.json().catch(() => null) : null
    const loc = locRes?.ok ? await locRes.json().catch(() => null) : null
    if (!dep?.success || !loc?.success) {
      loadFailed.value = true
      return
    }
    rawDeposits.value  = dep.data || []
    const states = vis?.success ? (vis.data || {}) : {}
    for (const d of rawDeposits.value) {
      for (const p of (d.parts || [])) {
        const key = p.resource_key || p.resource_name
        if (key && !states[key]) states[key] = { player_visible: true }
      }
    }
    mineralStates.value = states
    rawLocations.value = loc.data || []
    loadZh()
  } finally {
    loading.value = false
  }
}

function loadZh() {
  const resources = new Set()
  const depositNames = new Set()
  const locationNames = new Set()
  for (const d of rawDeposits.value) {
    if (d.deposit_name) depositNames.add(d.deposit_name)
    for (const p of (d.parts || [])) if (p.resource_name) resources.add(p.resource_name)
  }
  for (const loc of rawLocations.value) if (loc.location_name) locationNames.add(loc.location_name)
  loadTranslations('mining_resource', [...resources])
  loadTranslations('mining_deposit', [...depositNames])
  loadTranslations('location', [...locationNames])
}

const resourceZh = (p) => translate('mining_resource', p.resource_name) || p.resource_name_zh || ''
const depositZh  = (d) => translate('mining_deposit', d.deposit_name) || d.deposit_name_zh || ''
const locationZh = (l) => translate('location', l.location_name) || l.location_name_zh || ''

// ── 彙整 ────────────────────────────────────────────────────────────

const depositById = computed(() => new Map(rawDeposits.value.map(d => [d._id, d])))
const locationById = computed(() => new Map(rawLocations.value.map(l => [l._id, l])))

// 載入時就把每個礦物都放進 mineralStates（切換時要寫回同一個 reactive 物件）
const mineralState = key => mineralStates.value[key] || { player_visible: true }

function matchesVisible(row) {
  if (!playerVisible.value) return true
  return (row?.player_visible !== false) === (playerVisible.value === '1')
}

// 礦床 uuid → 出現的地點（同名地點只列一次）
const locationsByDeposit = computed(() => {
  const out = new Map()
  for (const loc of rawLocations.value) {
    const entry = { key: `${loc.system}/${loc.location_name}`, name: loc.location_name, zh: locationZh(loc), system: loc.system }
    for (const g of (loc.groups || [])) {
      for (const dep of (g.deposits || [])) {
        if (!out.has(dep.resource_uuid)) out.set(dep.resource_uuid, new Map())
        out.get(dep.resource_uuid).set(entry.key, entry)
      }
    }
  }
  return out
})

const deposits = computed(() => rawDeposits.value.map(d => ({
  ...d,
  zh: depositZh(d),
  parts: (d.parts || []).map(p => ({ ...p, zh: resourceZh(p) })),
  locations: [...(locationsByDeposit.value.get(d._id)?.values() || [])]
    .sort((a, b) => (a.system || '').localeCompare(b.system || '') || a.name.localeCompare(b.name)),
})))

const minerals = computed(() => {
  const byKey = new Map()
  for (const d of deposits.value) {
    d.parts.forEach((p, idx) => {
      const key = p.resource_key || p.resource_name
      if (!key) return
      if (!byKey.has(key)) byKey.set(key, { key, name: p.resource_name || key, zh: p.zh, uex: p.uex, deposits: [], tiers: new Set() })
      const m = byKey.get(key)
      m.deposits.push({
        // 同一個礦床可能有兩筆同礦物的成分（比例區間不同），id 要帶索引
        id: `${d._id}/${idx}`, name: d.deposit_name, zh: d.zh, tier: d.tier, signature: d.signature,
        min: p.min_percentage, max: p.max_percentage, probability: p.probability,
      })
      m.tiers.add(d.tier || TIER_NONE)
    })
  }
  // 礦物本身沒有 RS（掃描到的是岩石＝礦床），取跟礦物同名的礦床的單顆 RS，
  // 跟玩家頁同一套規則（utils/miningSignature.js）
  for (const m of byKey.values()) {
    m.signatures = ownSignatures(m.name, m.deposits.map(d => ({ deposit_name: d.name, signature: d.signature, tier: d.tier })))
      .map(s => s.signature)
  }
  return [...byKey.values()].sort((a, b) => a.name.localeCompare(b.name))
})

const locations = computed(() => rawLocations.value.map(loc => ({
  ...loc,
  zh: locationZh(loc),
  groups: (loc.groups || []).map(g => ({
    ...g,
    deposits: (g.deposits || []).map(dep => ({
      ...dep,
      zh: dep.deposit_name ? (translate('mining_deposit', dep.deposit_name)
        || depositById.value.get(dep.resource_uuid)?.deposit_name_zh || '') : '',
    })).sort((a, b) => (b.relative_probability || 0) - (a.relative_probability || 0)),
  })),
})))

// ── 篩選 ────────────────────────────────────────────────────────────

const tierOptions = computed(() => {
  const present = new Set(rawDeposits.value.map(d => d.tier || TIER_NONE))
  const known = TIER_ORDER.filter(t => present.has(t))
  const others = [...present].filter(t => t !== TIER_NONE && !TIER_ORDER.includes(t)).sort()
  const opts = [...known, ...others].map(t => ({ value: t, label: t }))
  if (present.has(TIER_NONE)) opts.push({ value: TIER_NONE, label: '無 Tier' })
  return opts
})

const systemOptions = computed(() =>
  [...new Set(rawLocations.value.map(l => l.system).filter(Boolean))].sort())

// 搜尋卡名稱欄的標題（照各分頁列表的欄位名稱；搜尋範圍見下面的 filtered*）
const QUERY_LABELS = {
  minerals: '礦物（英文／中文）／UEX 縮寫',
  deposits: '礦床（英文／中文）／成分',
  locations: '地點（英文／中文）',
}

function matchesText(...texts) {
  const q = query.value.trim().toLowerCase()
  if (!q) return true
  return texts.some(t => (t || '').toLowerCase().includes(q))
}

const filteredMinerals = computed(() => minerals.value.filter(m =>
  matchesText(m.name, m.zh, m.key, m.uex?.code, m.uex?.raw_code)
  && (!missingZhOnly.value || !m.zh)
  && (!tiers.value.length || tiers.value.some(t => m.tiers.has(t)))
  && matchesVisible(mineralStates.value[m.key])))

const filteredDeposits = computed(() => deposits.value.filter(d =>
  matchesText(d.deposit_name, d.zh, d.key, ...d.parts.flatMap(p => [p.resource_name, p.zh]))
  && (!missingZhOnly.value || !d.zh || d.parts.some(p => !p.zh))
  && (!tiers.value.length || tiers.value.includes(d.tier || TIER_NONE))
  && matchesVisible(d)))

const filteredLocations = computed(() => locations.value.filter(l =>
  matchesText(l.location_name, l.zh, l.provider_name)
  && (!missingZhOnly.value || !l.zh)
  && (!systems.value.length || systems.value.includes(l.system))
  && matchesVisible(l)))

// 表頭排序（前端排序，三個分頁各一份）
const mineralSort = useTableSort(filteredMinerals, { accessors: {
  uex: m => m.uex?.code, signature: m => m.signatures?.[0], deposits: m => m.deposits?.length,
} })
const depositSort = useTableSort(filteredDeposits, { accessors: {
  parts: d => d.parts?.length, locations: d => d.locations?.length,
} })
const locSort = useTableSort(filteredLocations, { accessors: { groups: l => l.groups?.length } })

const counts = computed(() => ({
  minerals: minerals.value.length,
  deposits: rawDeposits.value.length,
  locations: rawLocations.value.length,
}))

const currentTotal = computed(() => counts.value[tab.value])
const currentShown = computed(() => ({
  minerals: filteredMinerals.value.length,
  deposits: filteredDeposits.value.length,
  locations: filteredLocations.value.length,
}[tab.value]))

const hasActiveFilters = computed(() =>
  !!query.value.trim() || tiers.value.length > 0 || systems.value.length > 0 || missingZhOnly.value
  || !!playerVisible.value)

const loadError = computed(() => loadFailed.value ? '讀取礦物資料失敗。' : '')
const emptyText = computed(() => hasActiveFilters.value ? '沒有符合篩選條件的資料。' : '尚無資料')

function resetFilters() {
  query.value = ''
  tiers.value = []
  systems.value = []
  missingZhOnly.value = false
  playerVisible.value = ''
}

// ── 顯示格式 ────────────────────────────────────────────────────────

function pair(en, zh) {
  return zh ? `${zh}（${en}）` : en
}
function fmtRange(min, max) {
  if (min === null || min === undefined || max === null || max === undefined) return '—'
  return `${min}–${max}%`
}
function fmtPct(v) {
  if (v === null || v === undefined) return '—'
  const pct = v * 100
  return `${pct >= 10 || pct === 0 ? Math.round(pct) : pct.toFixed(pct >= 1 ? 1 : 2)}%`
}
function fmtInt(v) {
  if (!v) return '—'
  return Math.round(v).toLocaleString('en-US')
}

onMounted(() => {
  load()
  loadUexCommodities()
})
</script>

<style scoped>
details > summary { cursor: pointer; }
.uex-code { font-size: .8rem; }
.uex-select { min-width: 11rem; max-width: 14rem; }
</style>
