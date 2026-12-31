<!--
  後台「任務資料庫」（唯讀）。

  資料是 mission_master（tasks/scdata_sync.py 從 Star Citizen Wiki API 同步，
  /missions?include=blueprints），這裡只讀不寫。1,786 筆左右，走後端分頁／篩選
  （GET /mission/，類型／星系／勢力／合法性可多選）。點一列展開說明、條件與獎勵藍圖。

  中文：標題、說明、發布者、勢力名稱都是同步時從 sc_translations 比對好的 *_zh
  欄位（見 src/sc_zh.py 的 mission_text_zh）；「只看沒有中文」用來找沒對到的。

  網址參數：?id=<任務 uuid> 只列那一筆並展開（藍圖資料庫的「解鎖任務」、勢力資料庫
  點任務名稱會跳過來）；?faction=<勢力 uuid> 預先篩選勢力。搜尋條件、排序、頁碼記在 ms_* 。
-->
<template>
  <div>
    <h5 class="mb-3 fw-bold"><i class="bi bi-flag me-2 text-primary"></i>任務資料庫</h5>

    <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；名稱打字停 300ms 就查 -->
    <AdminSearchCard :active="hasActiveFilters" :copy-link="urlState.flushNow" @clear="resetFilters">
      <AdminSearchField label="任務（英文／中文）" for-id="mission-q" col="col-12 col-md-6 col-xl-3">
        <input id="mission-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="輸入任務名稱">
      </AdminSearchField>
      <AdminSearchField label="類型" for-id="mission-scope">
        <MultiSelectFilter id="mission-scope" :model-value="scopes" label="類型" :options="scopeOptions" searchable block placeholder="全部"
          @update:model-value="v => { scopes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="合約範圍" for-id="mission-range">
        <MultiSelectFilter id="mission-range" :model-value="contractScopes" label="合約範圍" :options="contractScopeOpts" block placeholder="全部"
          @update:model-value="v => { contractScopes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="公會" for-id="mission-guild">
        <MultiSelectFilter id="mission-guild" :model-value="guilds" label="公會" :options="guildOpts" block placeholder="全部" :inline-max="0"
          @update:model-value="v => { guilds = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="勢力／NPC" for-id="mission-faction">
        <MultiSelectFilter id="mission-faction" :model-value="factions" label="勢力" :options="factionOptions" searchable block placeholder="全部"
          @update:model-value="v => { factions = v; pruneRep(); reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="星系" for-id="mission-system" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="mission-system" :model-value="systems" label="星系" :options="systemOptions" block placeholder="全部"
          @update:model-value="v => { systems = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="合法" for-id="mission-legality" col="col-6 col-md-3 col-xl">
        <MultiSelectFilter id="mission-legality" :model-value="legality" label="合法性" :options="LEGALITY_OPTIONS" block placeholder="全部"
          @update:model-value="v => { legality = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="發佈狀態" for-id="mission-release" col="col-6 col-md-3 col-xl">
        <SfChoice id="mission-release" :model-value="release" :options="RELEASE_OPTIONS" label="發佈狀態"
          @update:model-value="v => { release = v; reload(0) }" />
      </AdminSearchField>
      <!-- 聲望：跟玩家頁資料庫 › 任務一樣（utils/missionRepFilter.js）；選了勢力時種類／門檻只列那幾個勢力有的 -->
      <AdminSearchField label="聲望種類" for-id="mission-repscope">
        <MultiSelectFilter id="mission-repscope" :model-value="repScopes" label="聲望種類" :options="repScopeOpts" searchable block placeholder="全部"
          @update:model-value="v => { repScopes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="聲望門檻" for-id="mission-standing">
        <MultiSelectFilter id="mission-standing" :model-value="standings" label="聲望門檻" :options="standingOpts" searchable block placeholder="全部"
          @update:model-value="v => { standings = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="得到的聲望" for-id="mission-rep" col="col-12 col-md-6 col-xl-4">
        <SfRangeFilter id="mission-rep" :model-value="rep" :max="repMax" :presets="REP_PRESETS" label="得到的聲望"
          @update:model-value="v => { rep = v; reloadSoon() }" />
      </AdminSearchField>
      <AdminSearchField label="玩家頁面" for-id="mission-visible" col="col-6 col-md-3 col-xl">
        <SfChoice id="mission-visible" :model-value="playerVisible" :options="VISIBLE_CHOICES" label="玩家頁面"
          @update:model-value="v => { playerVisible = v; reload(0) }" />
      </AdminSearchField>
      <template #options>
        <SfToggle :model-value="hasBlueprints" @update:model-value="v => { hasBlueprints = v; reload(0) }">只看有藍圖</SfToggle>
        <SfToggle :model-value="hasReward" @update:model-value="v => { hasReward = v; reload(0) }">只看固定報酬</SfToggle>
        <SfToggle :model-value="missingZh" @update:model-value="v => { missingZh = v; reload(0) }">只看沒有中文</SfToggle>
      </template>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr>
                <SortTh :sort="sort" field="title" class="ps-3">任務（英文）</SortTh>
                <SortTh :sort="sort" field="title_zh">中文</SortTh>
                <SortTh :sort="sort" field="reward_scope">類型</SortTh>
                <SortTh :sort="sort" field="giver">勢力／NPC</SortTh>
                <SortTh :sort="sort" field="star_systems">星系</SortTh>
                <SortTh :sort="sort" field="illegal">合法</SortTh>
                <SortTh :sort="sort" field="reward" class="text-end">報酬</SortTh>
                <th class="text-end text-nowrap">藍圖</th>
                <SortTh :sort="sort" field="player_visible" class="pe-3">玩家頁面</SortTh>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="9" :loading="loading" :error="loadFailed ? '讀取任務資料失敗。' : ''"
                :empty="!rows.length" :empty-text="hasActiveFilters ? '沒有符合篩選條件的任務。' : '尚無任務資料'" @retry="reload(offset)">
                <template v-for="m in rows" :key="m._id">
                  <tr class="row-click" role="button" tabindex="0"
                    :aria-expanded="expandedId === m._id ? 'true' : 'false'"
                    @click="toggle(m)" @keydown.enter="toggle(m)">
                    <td class="ps-3">
                      <i class="bi me-1 text-muted" :class="expandedId === m._id ? 'bi-chevron-down' : 'bi-chevron-right'"></i>
                      <span class="fw-semibold">{{ m.title }}</span>
                      <div class="text-muted font-monospace ms-3 debug-name">{{ m.debug_name }}</div>
                    </td>
                    <td class="text-nowrap">
                      <span v-if="m.title_zh">{{ m.title_zh }}</span>
                      <span v-else class="text-muted">—</span>
                      <span v-for="f in missionFlags(m)" :key="f.label" class="badge bg-danger ms-1" :title="f.title">{{ f.label }}</span>
                    </td>
                    <td>{{ m.reward_scope ? missionTypePair(m.reward_scope) : '—' }}
                      <span v-if="m.contract_scope" class="badge text-bg-info ms-1">{{ contractScopePair(m.contract_scope) }}</span></td>
                    <td>
                      <RouterLink v-if="m.faction_uuid" :to="{ path: adminPath('/factions'), query: { id: m.faction_uuid } }"
                        @click.stop>{{ zhPair(m.faction_name, m.faction_name_zh) }}</RouterLink>
                      <span v-else>{{ zhPair(m.mission_giver, m.mission_giver_zh) || '—' }}</span>
                    </td>
                    <td>{{ (m.star_systems || []).map(missionSystemPair).join('、') || '—' }}</td>
                    <td>
                      <span class="badge" :class="m.illegal ? 'text-bg-danger' : 'text-bg-success'">
                        {{ m.illegal ? '違法' : '合法' }}
                      </span>
                    </td>
                    <td class="text-end text-nowrap">{{ rewardLabel(m) }}</td>
                    <td class="text-end">
                      <span v-if="m.blueprint_uuids?.length" class="badge text-bg-primary">{{ m.blueprint_uuids.length }}</span>
                      <span v-else class="text-muted">—</span>
                    </td>
                    <td class="pe-3">
                      <PlayerVisibleToggle dataset="missions" :doc-id="m._id" :row="m" />
                    </td>
                  </tr>
                  <tr v-if="expandedId === m._id">
                    <td colspan="9" class="detail-cell ps-5 pe-3 py-3">
                      <div class="row g-3">
                        <div class="col-lg-7">
                          <div class="fw-semibold mb-1">說明</div>
                          <div v-if="m.description_zh" class="pre-line">{{ m.description_zh }}</div>
                          <details v-if="m.description" :open="!m.description_zh" class="mt-1">
                            <summary class="text-muted">英文</summary>
                            <div class="pre-line text-muted mt-1">{{ m.description }}</div>
                          </details>
                          <div v-if="!m.description && !m.description_zh" class="text-muted">—</div>
                          <div class="mt-2 text-muted">{{ conditions(m) }}</div>
                          <div v-if="reputationLabel(m)" class="mt-1 text-muted">聲望 {{ reputationLabel(m, { pair: true }) }}</div>
                          <div v-if="m.hauling_summary?.length" class="mt-1 text-muted">
                            運送 {{ m.hauling_summary.map(haulLabel).join('、') }}
                          </div>
                        </div>
                        <div class="col-lg-5">
                          <div class="fw-semibold mb-1">獎勵藍圖</div>
                          <div v-if="!m.blueprint_pools?.length" class="text-muted">—</div>
                          <div v-for="(pool, i) in m.blueprint_pools || []" :key="pool.pool_uuid || i" class="mb-2">
                            <div v-if="pool.drop_chance !== null && pool.drop_chance !== undefined" class="text-muted">
                              掉落機率 {{ fmtChance(pool.drop_chance) }}
                              <span v-if="(pool.items || []).length > 1"> · {{ pool.items.length }} 張抽一張</span>
                            </div>
                            <ul class="list-unstyled mb-0">
                              <li v-for="(it, j) in pool.items || []" :key="it.blueprint_uuid || j">
                                {{ zhPair(it.name, it.name_zh) }}
                              </li>
                            </ul>
                          </div>
                        </div>
                        <div class="col-12 text-muted meta-line">
                          UUID <span class="font-monospace">{{ m._id }}</span>
                          <span v-if="m.game_version"> · {{ m.game_version }}</span>
                          <span v-if="m.title_key"> · <span class="font-monospace">{{ m.title_key }}</span></span>
                          <template v-if="m.web_url"> · <a :href="m.web_url" target="_blank" rel="noopener noreferrer">wiki</a></template>
                        </div>
                      </div>
                    </td>
                  </tr>
                </template>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading" admin @page="reload" />
  </div>
</template>

<script setup>
import { VISIBLE_CHOICES } from '@/utils/adminChoices'
import SfToggle from '@/components/SfToggle.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfRangeFilter from '@/components/SfRangeFilter.vue'
import { getJson } from '@/utils/getJson'
import { REP_PRESETS, contractScopeOptions, guildOptions, pruneRepSelection, repFacetFor, repMaxOf, repScopeOptions, standingOptions, withFacetDefaults } from '@/utils/missionRepFilter'
import { loadTranslations } from '@/utils/translations'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { missionApi } from '@/api'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import PlayerVisibleToggle from '@/components/PlayerVisibleToggle.vue'
import SortTh from '@/components/SortTh.vue'
import SfPager from '@/components/SfPager.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import { useTableSort } from '@/composables/useTableSort'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { rangeIn, rangeOut, urlArr, urlStr } from '@/composables/useUrlSync'
import { adminPath } from '@/router'
import { RELEASE_OPTIONS, contractScopePair, cooldownLabel, fmtChance, fmtInt, missionFlags, missionSystemPair, missionTypePair, releaseFromUrl, reputationLabel, rewardLabel, zhPair } from '@/utils/mission'
import { repFactions } from '@/utils/repLabel'
// 玩家頁面：膠囊單選（再點一次取消＝全部）

const LEGALITY_OPTIONS = [
  { value: 'legal', label: '合法' },
  { value: 'illegal', label: '違法' },
]

const route = useRoute()
const router = useRouter()

const limit = 50
const rows = ref([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const loadFailed = ref(false)
const expandedId = ref('')

const facets = ref(withFacetDefaults())
// 類型、星系的選項：值是英文，顯示「中文（英文）」
const scopeOptions = computed(() => (facets.value.reward_scopes || []).map(v => ({ value: v, label: missionTypePair(v) })))
const systemOptions = computed(() => (facets.value.star_systems || []).map(v => ({ value: v, label: missionSystemPair(v) })))
const query = ref('')
const scopes = ref([])
const systems = ref([])
const factions = ref([])
const legality = ref([])
const release = ref('')
const contractScopes = ref([])
const guilds = ref([])
const contractScopeOpts = computed(() => contractScopeOptions(facets.value))
const guildOpts = computed(() => guildOptions(facets.value))
const hasBlueprints = ref(false)
const missingZh = ref(false)
const playerVisible = ref('')
const hasReward = ref(false)
// 聲望：種類、門檻（選了勢力時只列那幾個勢力有的）、得到的聲望範圍（utils/missionRepFilter.js，跟玩家頁共用）
const repScopes = ref([])
const standings = ref([])
const rep = ref({ min: '', max: '' })
const repFacet = computed(() => repFacetFor(facets.value, factions.value))
const repScopeOpts = computed(() => repScopeOptions(repFacet.value))
const standingOpts = computed(() => standingOptions(repFacet.value))
const repMax = computed(() => repMaxOf(facets.value))
/** 換勢力時，已選但新勢力沒有的聲望種類／門檻拿掉 */
function pruneRep() {
  const p = pruneRepSelection(facets.value, repScopes.value, standings.value, repScopeOpts.value, standingOpts.value)
  if (p.repScopes) repScopes.value = p.repScopes
  if (p.standings) standings.value = p.standings
}
// 拉條拖動時會一直改值，停 300ms 再查
let rangeTimer = null
function reloadSoon() {
  clearTimeout(rangeTimer)
  rangeTimer = setTimeout(() => reload(0), 300)
}
// 從別頁跳過來指定的單一任務（?id=）
const onlyId = ref('')

const factionOptions = computed(() => facets.value.factions.map(f => ({
  value: f.uuid, label: `${zhPair(f.name, f.name_zh)}（${f.count}）`,
})))

const hasActiveFilters = computed(() => !!query.value.trim() || scopes.value.length > 0
  || systems.value.length > 0 || factions.value.length > 0 || legality.value.length > 0 || !!release.value || contractScopes.value.length > 0 || guilds.value.length > 0
  || hasBlueprints.value || missingZh.value || !!playerVisible.value || !!onlyId.value
  || hasReward.value || repScopes.value.length > 0 || standings.value.length > 0 || rep.value.min !== '' || rep.value.max !== '')

// 點表頭排序（後端，見 src/models/mission.py 的 SORT_FIELDS）
const sort = useTableSort(null, { onChange: () => reload(0) })

// 條件／排序／頁碼記在網址（ms_ 前綴，同物品的 im_、地點的 sm_；見 composables/useAdminUrlState.js）。
// 要在下面名稱的 watch 之前讀，開場才不會多查一次；第一次查詢用 startOffset。
// 網址的 id／faction（從藍圖、勢力頁跳過來）不歸這裡管；faction 在 onMounted 蓋過 ms_fac。
const SORT_FIELDS = ['title', 'title_zh', 'reward_scope', 'giver', 'star_systems', 'illegal', 'reward', 'player_visible']
let startOffset = 0
const urlState = useAdminUrlState('ms_', {
  read(q) {
    query.value = urlStr(q.q)
    scopes.value = urlArr(q.scope)
    factions.value = urlArr(q.fac)
    systems.value = urlArr(q.sys)
    release.value = releaseFromUrl(q.rel)
    contractScopes.value = urlArr(q.cs)
    guilds.value = urlArr(q.gd)
    legality.value = urlArr(q.leg).filter(v => LEGALITY_OPTIONS.some(o => o.value === v))
    repScopes.value = urlArr(q.rscope)
    standings.value = urlArr(q.stand)
    if (q.rep) rep.value = rangeIn(q.rep)
    playerVisible.value = ['0', '1'].includes(urlStr(q.vis)) ? urlStr(q.vis) : ''
    hasBlueprints.value = urlStr(q.bp) === '1'
    hasReward.value = urlStr(q.rew) === '1'
    missingZh.value = urlStr(q.nozh) === '1'
    if (SORT_FIELDS.includes(urlStr(q.s))) {
      sort.sortKey.value = urlStr(q.s)
      sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
    }
    const page = parseInt(urlStr(q.p), 10)
    if (page > 1) startOffset = (page - 1) * limit
  },
  write: () => ({
    q: query.value.trim(),
    scope: scopes.value,
    fac: factions.value,
    sys: systems.value,
    leg: legality.value,
    rel: release.value,
    cs: contractScopes.value,
    gd: guilds.value,
    rscope: repScopes.value,
    stand: standings.value,
    rep: rangeOut(rep.value),
    vis: playerVisible.value,
    bp: hasBlueprints.value,
    rew: hasReward.value,
    nozh: missingZh.value,
    // 預設排序（沒選欄位）不寫
    s: sort.sortKey.value,
    d: sort.sortKey.value ? sort.sortDir.value : '',
    p: offset.value > 0 ? Math.floor(offset.value / limit) + 1 : '',
  }),
})

async function reload(newOffset = 0) {
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  lastQuery = query.value.trim()
  const res = await missionApi.list({
    q: lastQuery,
    reward_scope: scopes.value,
    star_system: systems.value,
    faction_uuid: factions.value,
    legality: legality.value,
    released: release.value,
    contract_scope: contractScopes.value,
    guild: guilds.value,
    has_blueprints: hasBlueprints.value ? 1 : '',
    missing_zh: missingZh.value ? 1 : '',
    has_reward: hasReward.value ? 1 : '',
    rep_scope: repScopes.value,
    standing: standings.value,
    rep_min: rep.value.min,
    rep_max: rep.value.max,
    player_visible: playerVisible.value,
    id: onlyId.value,
    ...sort.params.value,
    limit, offset: newOffset,
  })
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (body?.success) {
    rows.value = body.data || []
    // 類型、星系、聲望的勢力名稱顯示「中文（英文）」
    loadTranslations('mission_type', rows.value.map(m => m.reward_scope).filter(Boolean))
    loadTranslations('location', rows.value.flatMap(m => m.star_systems || []))
    loadTranslations('faction', repFactions(rows.value))
    total.value = body.total || 0
    // 指定單一任務時直接展開
    expandedId.value = onlyId.value && rows.value.length === 1 ? rows.value[0]._id : ''
  } else {
    rows.value = []
    total.value = 0
    loadFailed.value = true
  }
  loading.value = false
}

function resetFilters() {
  query.value = ''
  scopes.value = []
  systems.value = []
  factions.value = []
  legality.value = []
  release.value = ''
  contractScopes.value = []
  guilds.value = []
  hasBlueprints.value = false
  missingZh.value = false
  playerVisible.value = ''
  hasReward.value = false
  repScopes.value = []
  standings.value = []
  rep.value = { min: '', max: '' }
  if (onlyId.value || route.query.faction) {
    onlyId.value = ''
    // 只拿掉跳轉用的 id／faction，排序等其他網址條件留著
    const rest = { ...route.query }
    delete rest.id
    delete rest.faction
    router.replace({ query: rest })
  }
  reload(0)
}

function toggle(m) {
  expandedId.value = expandedId.value === m._id ? '' : m._id
}

function conditions(m) {
  const parts = []
  if (cooldownLabel(m)) parts.push(`冷卻 ${cooldownLabel(m)}`)
  if (m.shareable) parts.push('可分享')
  parts.push(m.once_only ? '只能接一次' : '可重複接')
  if (m.has_combat) {
    const lo = m.enemy_count_min, hi = m.enemy_count_max
    parts.push(lo || hi ? `戰鬥（敵人 ${lo ?? '?'}–${hi ?? '?'}）` : '戰鬥')
  }
  if (m.min_crime_stat !== null && m.min_crime_stat !== undefined
      && m.max_crime_stat !== null && m.max_crime_stat !== undefined) {
    parts.push(`犯罪等級 ${m.min_crime_stat}–${m.max_crime_stat}`)
  }
  if (m.min_standing_name && !m.min_standing_name.includes('PLACEHOLDER')) parts.push(`聲望門檻 ${m.min_standing_name}`)
  if (m.has_chain) parts.push('任務鏈')
  const pre = m.reputation_prerequisite
  if (pre) parts.push(`另外要求 ${pre.faction} ${(pre.min || pre.max).name}`)
  if (m.guild_name) parts.push(`公會 ${zhPair(m.guild_name, m.guild_name_zh)}`)
  if (m.has_prerequisites) parts.push('有前置條件')
  if (m.max_players_per_instance > 1) parts.push(`最多 ${m.max_players_per_instance} 人`)
  return parts.join(' · ')
}

function haulLabel(h) {
  const lo = h.min_amount, hi = h.max_amount
  const qty = lo === hi || hi === null || hi === undefined ? fmtInt(lo) : `${fmtInt(lo)}–${fmtInt(hi)}`
  return `${h.name} × ${qty}`
}

async function loadFacets() {
  const { ok, data } = await getJson(() => missionApi.facets(), '')
  if (ok) {
    facets.value = withFacetDefaults(data)
    loadTranslations('mission_type', [...facets.value.rep_scopes.map(r => r.scope), ...(facets.value.reward_scopes || [])])
    loadTranslations('location', facets.value.star_systems || [])
    loadTranslations('contract_scope', facets.value.contract_scopes)
    loadTranslations('rep_rank', facets.value.standings.map(r => r.name))
  }
}

function applyRouteQuery() {
  onlyId.value = typeof route.query.id === 'string' ? route.query.id : ''
  if (typeof route.query.faction === 'string' && route.query.faction) {
    factions.value = [route.query.faction]
  }
}

// 已經在這頁時又從別頁連過來（例如勢力頁點了另一個任務）。
// 比對字串：網址寫入 ms_* 時 route.query 會換新物件，回傳陣列的 getter 每次都算變動，會被重設回第 1 頁。
watch(() => `${route.query.id || ''}|${route.query.faction || ''}`, () => {
  applyRouteQuery()
  reload(0)
  // 跳轉連結只帶 id／faction，把目前的條件補回網址
  urlState.flushNow()
})

// 名稱打字停 300ms 就查（比照玩家頁的共用搜尋卡）
let queryTimer = null
let lastQuery = ''
watch(query, () => {
  clearTimeout(queryTimer)
  if (query.value.trim() === lastQuery) return   // 清除篩選時已經重查過
  queryTimer = setTimeout(() => reload(0), 300)
})
onBeforeUnmount(() => { clearTimeout(queryTimer); clearTimeout(rangeTimer) })

onMounted(() => {
  applyRouteQuery()
  loadFacets()
  reload(startOffset)
})
</script>

<style scoped>
.row-click { cursor: pointer; }
.detail-cell { background: var(--bs-tertiary-bg); }
.debug-name { font-size: .75rem; }
.meta-line { font-size: .75rem; }
.pre-line { white-space: pre-line; }
details > summary { cursor: pointer; }
</style>
