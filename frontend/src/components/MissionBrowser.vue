<!--
  玩家頁「任務」分頁的任務列表（唯讀，mission_master）。

  條件全部來自分頁頂端的共用搜尋卡（filters：{ q, scopes, contractScopes（合約範圍）, guilds（公會）, systems, factions, legality, release, hasBlueprints, hasReward,
  repScopes（聲望種類）, standings（聲望門檻，__none__＝沒有門檻）, rep（得到的聲望 { min, max }）}），
  走後端分頁／排序（GET /mission/，玩家 token 只看得到玩家頁面顯示的）。
  欄位：任務、類型、勢力、星系、報酬、聲望異動（每個勢力一行）、冷卻時間（秒數換成中文時間）、藍圖。
  藍圖欄比照藍圖分頁：任務會給的所有藍圖（所有獎勵池合起來去重）裡，自己已登記幾張／共幾張
  （registeredUuids＝我的藍圖的 blueprint_uuid；預設可用的視同已登記）。
  點一列展開：說明、條件、每個獎勵池的藍圖（標已登記／未登記、掉落機率）。
-->
<template>
  <!-- 換頁載入中保留舊的列（只變淡），不讓頁面瞬間變短 -->
  <div ref="rootEl" class="sf-scroll-anchor" :class="{ 'sf-list-loading': loading }">
    <SortSelect v-if="isPhone" class="mb-2" :sort="sort" :options="SORT_OPTIONS" />
    <p v-if="looseMatch" class="small text-muted mb-2 sf-loose-note"><i class="bi bi-info-circle me-1"></i>沒有以這些字開頭的名稱，以下是名稱中間含有這串字的結果。</p>
    <div class="card scifi-card">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0 sf-stack">
            <thead class="table-light">
              <tr>
                <SortTh :sort="sort" field="title_zh" class="ps-3">任務</SortTh>
                <SortTh v-if="cols.show('type')" :sort="sort" field="reward_scope">類型</SortTh>
                <SortTh v-if="cols.show('faction')" :sort="sort" field="giver" class="d-none d-md-table-cell">勢力</SortTh>
                <SortTh v-if="cols.show('systems')" :sort="sort" field="star_systems" class="d-none d-lg-table-cell">星系</SortTh>
                <SortTh v-if="cols.show('reward')" :sort="sort" field="reward" class="text-end">報酬</SortTh>
                <SortTh v-if="cols.show('reputation')" :sort="sort" field="reputation" class="text-end">聲望</SortTh>
                <SortTh v-if="cols.show('cooldown')" :sort="sort" field="cooldown" class="text-end">冷卻</SortTh>
                <th v-if="cols.show('blueprints')" class="text-end pe-3 text-nowrap">藍圖</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="loading && !rows.length">
                <td colspan="8" class="text-center py-4 text-muted">
                  <span class="spinner-border spinner-border-sm me-2"></span>載入中…
                </td>
              </tr>
              <tr v-else-if="loadFailed">
                <td colspan="8" class="text-center py-4">
                  <span class="text-warning"><i class="bi bi-exclamation-triangle me-1"></i>讀取任務資料失敗。</span>
                  <button type="button" class="btn btn-sm btn-primary ms-1" @click="reload(offset)"><i class="bi bi-arrow-clockwise me-1"></i>重試</button>
                </td>
              </tr>
              <tr v-else-if="!rows.length">
                <td colspan="8" class="text-center py-4 text-muted">沒有符合篩選條件的任務。</td>
              </tr>
              <template v-else>
                <template v-for="{ m, poolSize, regCount } in rowViews" :key="m._id">
                  <tr class="ms-row" role="button" tabindex="0" :aria-expanded="expandedId === m._id ? 'true' : 'false'"
                    @click="toggle(m)" @keydown.enter.self="toggle(m)" @keydown.space.self.prevent="toggle(m)">
                    <td class="ps-3 sf-stack__title">
                      <i class="bi me-1 small text-muted" :class="expandedId === m._id ? 'bi-chevron-down' : 'bi-chevron-right'"></i>
                      <span class="sf-name">
                        <span class="fw-semibold">{{ m.title_zh || m.title }}</span>
                        <span v-for="f in missionFlags(m)" :key="f.label" class="sf-chip sf-chip--warn ms-1" :title="f.title">{{ f.label }}</span>
                        <span v-if="m.illegal" class="sf-chip sf-chip--warn ms-1">違法</span>
                        <span v-if="m.title_zh" class="sf-name__en">{{ m.title }}</span>
                      </span>
                      <FollowButton kind="mission" :ref-id="m._id" :name="m.title_zh || m.title" icon class="ms-2" />
                    </td>
                    <td v-if="cols.show('type')" data-label="類型">{{ m.reward_scope ? typeLabel(m.reward_scope) : '—' }}
                      <span v-if="m.contract_scope" class="sf-chip sf-chip--accent ms-1 mb-0 me-0">{{ contractScopeLabel(m.contract_scope) }}</span></td>
                    <!-- 勢力：點名稱跳出那個勢力的聲望階級（MyPlayerView 的「勢力聲望」視窗） -->
                    <td v-if="cols.show('faction')" class="d-none d-md-table-cell" data-label="勢力">
                      <button v-if="m.faction_uuid" type="button" class="btn btn-sm btn-info ms-faction"
                        :aria-label="`${factionLabel(m)} 勢力聲望`" @click.stop="$emit('faction', { id: m.faction_uuid, name: factionLabel(m) })"
                        @keydown.stop>{{ factionLabel(m) }}</button>
                      <template v-else>{{ factionLabel(m) }}</template>
                    </td>
                    <td v-if="cols.show('systems')" class="d-none d-lg-table-cell" data-label="星系">{{ (m.star_systems || []).map(systemLabel).join('、') || '—' }}</td>
                    <td v-if="cols.show('reward')" class="text-end text-nowrap" data-label="報酬">{{ rewardLabel(m) }}</td>
                    <td v-if="cols.show('reputation')" class="text-end" data-label="聲望">
                      <RepGainList :gains="m.reputation_gained" />
                    </td>
                    <td v-if="cols.show('cooldown')" class="text-end text-nowrap" data-label="冷卻">{{ cooldownLabel(m) || '—' }}</td>
                    <td v-if="cols.show('blueprints')" class="text-end pe-3 text-nowrap" data-label="藍圖">
                      <span v-if="poolSize && registeredUuids === null">{{ poolSize }} 種</span>
                      <span v-else-if="poolSize" class="fw-semibold"
                        :class="regCount === poolSize ? 'text-success' : 'ms-count'">
                        {{ regCount }} / {{ poolSize }}
                      </span>
                      <span v-else class="text-muted">—</span>
                    </td>
                  </tr>
                  <tr v-if="expandedId === m._id" class="sf-stack__detail">
                    <td colspan="8" class="ms-detail">
                      <div class="sf-sheet__head sf-stack__sheet-head">
                        <h3 class="sf-sheet__title">{{ m.title_zh || m.title }}</h3>
                        <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="expandedId = ''"><i class="bi bi-x-lg"></i></button>
                      </div>
                      <MissionDetail :mission="m" :registered-uuids="registeredUuids" :ladders="ladders" :fetcher="canRegister ? fetcher : null" @registered="$emit('registered')" />
                    </td>
                  </tr>
                </template>
              </template>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading" @page="goPage" />
  </div>
</template>

<script setup>
import FollowButton from '@/components/FollowButton.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useColumns } from '@/composables/useColumns'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import SfPager from '@/components/SfPager.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { useTableSort } from '@/composables/useTableSort'
import { useListUrl } from '@/composables/useUrlSync'
import { factionLabel, missionFlags, rewardLabel } from '@/utils/mission'
import MissionDetail from '@/components/MissionDetail.vue'
import { useSavedReload } from '@/composables/useSavedOnly'
import { follows } from '@/utils/myFollows'
import { missionPool, registeredInPool } from '@/utils/missionBlueprints'
import { loadTranslations } from '@/utils/translations'
import { scrollToListTop } from '@/utils/scrollAnchor'
import RepGainList from '@/components/RepGainList.vue'
import { contractScopeLabel, cooldownLabel, missionSystemLabel, missionTypeLabel } from '@/utils/mission'

defineEmits(['registered', 'faction'])
const props = defineProps({
  /** 帶身分的 fetch（玩家頁傳 playerFetch），回傳 Response 或 null */
  fetcher: { type: Function, required: true },
  /** 分頁第一次變成可見才載入 */
  active: { type: Boolean, default: true },
  /** 共用搜尋卡的條件 { q, scopes, systems, factions, legality, release, hasBlueprints, followed } */
  filters: { type: Object, required: true },
  /** 我的藍圖的 blueprint_uuid（預設可用的視同已登記） */
  registeredUuids: { type: Array, default: () => [] },
  /** 能不能在任務細節直接登記藍圖（沒登入＝false） */
  canRegister: { type: Boolean, default: true },
  /** 排序、頁碼、展開的那一筆記在網址上的前綴（資料庫的分享連結，composables/useUrlSync.js）；空＝不記 */
  urlPrefix: { type: String, default: '' },
})

const SORT_OPTIONS = [{ field: 'title_zh', label: '任務' }, { field: 'reward_scope', label: '類型' },
  { field: 'giver', label: '勢力' }, { field: 'reward', label: '報酬' },
  { field: 'reputation', label: '聲望' }, { field: 'cooldown', label: '冷卻' }]
const { isPhone } = useBreakpoint()

const limit = 50
const rows = ref([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const loadFailed = ref(false)
const expandedId = ref('')

const registered = computed(() => new Set(props.registeredUuids || []))
// 類型、星系的中文從翻譯資料庫查（mission_type 是人工條目、星系走 location），查不到顯示英文
const typeLabel = missionTypeLabel
const systemLabel = missionSystemLabel


// 聲望門檻的分數表（GET /mission/factions/ladders），傳給 MissionDetail
const ladders = ref({})

// 每列的藍圖數／已登記數只算一次（不要在模板裡每列呼叫好幾次 missionPool）
const rowViews = computed(() => rows.value.map(m => ({
  m, poolSize: missionPool(m).length, regCount: registeredInPool(m, registered.value),
})))

function query(params) {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) v.forEach(x => sp.append(k, x))
    else if (v !== '' && v !== null && v !== undefined) sp.append(k, v)
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

// 點表頭排序（後端，見 src/models/mission.py 的 SORT_FIELDS）
const sort = useTableSort(null, { onChange: () => reload(0) })
// 顯示哪些欄位（玩家頁工具列的「欄位」按鈕，composables/useColumns.js）
const cols = useColumns(props.urlPrefix, [
  { key: 'title', label: '任務', locked: true }, { key: 'type', label: '類型' }, { key: 'faction', label: '勢力' },
  { key: 'systems', label: '星系' }, { key: 'reward', label: '報酬' }, { key: 'reputation', label: '聲望' },
  { key: 'cooldown', label: '冷卻' }, { key: 'blueprints', label: '藍圖' },
])
const listUrl = useListUrl(props.urlPrefix, { active: () => props.active, sort, offset, openId: expandedId, limit })
// 名稱關鍵字照「字首」規則找不到、後端放寬成任意位置才找到（回應 match='loose'，見 src/models/name_search.py）
const looseMatch = ref(false)

let seq = 0
async function reload(newOffset = 0) {
  const my = ++seq
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  expandedId.value = ''
  const f = props.filters
  const res = await props.fetcher(`/mission/${query({
    q: (f.q || '').trim(),
    reward_scope: f.scopes || [],
    star_system: f.systems || [],
    faction_uuid: f.factions || [],
    legality: f.legality || [],
    contract_scope: f.contractScopes || [],
    guild: f.guilds || [],
    released: f.release || '',
    has_blueprints: f.hasBlueprints ? 1 : '',
    has_reward: f.hasReward ? 1 : '',
    followed: f.followed ? 1 : '',
    rep_scope: f.repScopes || [],
    standing: f.standings || [],
    rep_min: f.rep?.min ?? '',
    rep_max: f.rep?.max ?? '',
    ...sort.params.value,
    limit, offset: newOffset,
  })}`)
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (my !== seq) return   // 已經有更新的查詢
  if (body?.success) {
    rows.value = body.data || []
    total.value = body.total || 0
    looseMatch.value = body.match === 'loose'
    expandedId.value = listUrl.takeOpen(rows.value)
    loadTranslations('contract_scope', rows.value.map(m => m.contract_scope))
    loadTranslations('mission_type', rows.value.map(m => m.reward_scope))
    loadTranslations('location', rows.value.flatMap(m => m.star_systems || []))
    loadTranslations('faction', rows.value.flatMap(m => (m.reputation_gained || []).map(r => r.faction)))
  } else {
    rows.value = []
    total.value = 0
    loadFailed.value = true
  }
  loading.value = false
}

function toggle(m) {
  expandedId.value = expandedId.value === m._id ? '' : m._id
}

let loaded = false
watch(() => props.active, (v) => {
  if (!v || loaded) return
  loaded = true
  props.fetcher('/mission/factions/ladders').then(res => (res?.ok ? res.json() : null))
    .then(body => { if (body?.success) ladders.value = body.data || {} }).catch(() => {})
  reload(listUrl.startOffset())
}, { immediate: true })

// 共用搜尋卡每打一個字就會換一次，等停手 300ms 再查
let timer = null
watch(() => props.filters, () => {
  if (!loaded) return
  clearTimeout(timer)
  timer = setTimeout(() => reload(0), 300)
}, { deep: true })
onBeforeUnmount(() => clearTimeout(timer))
useSavedReload(follows, () => loaded && !!props.filters.followed, { rows, offset, limit, reload })

// 上一頁／下一頁：載入後把列表頂端捲回畫面（見 utils/scrollAnchor.js）
const rootEl = ref(null)
async function goPage(newOffset) {
  await reload(newOffset)
  scrollToListTop(rootEl.value)
}

defineExpose({ reload: () => reload(offset.value) })
</script>

<style scoped>
.ms-faction { text-align: left; white-space: normal; }
.ms-row { cursor: pointer; }
.ms-detail { background: var(--sf-inset); }
.ms-count { color: var(--sf-text-strong); }
</style>
