<!--
  藍圖資料庫瀏覽：製造藍圖主檔 blueprint_master（唯讀）。兩個地方掛載：
    - 後台「藍圖 › 藍圖資料庫」（預設，用 apiFetch）
    - 玩家頁「藍圖 › 藍圖資料」（player 模式，傳 playerFetch；套玩家頁的深色卡片）

  資料由 tasks/scdata_sync.py 從 Star Citizen Wiki API 同步，這裡只讀不寫。
  1,600+ 筆，走後端分頁／篩選（GET /blueprint/master，類型可多選、
  missing_zh=1 只看沒有中文名稱的〔後台才有〕、has_missions=1 只看有任務會給的，含活動進度獎勵）。
  點一列展開配方明細（GET /blueprint/master/<uuid>）與解鎖任務
  （GET /mission/for-blueprint/<uuid>，本地任務資料庫反查；「解鎖任務」欄的數字是
  後端附的 mission_count）。

  解鎖任務的連結：後台跳到任務資料庫頁；玩家頁沒有那一頁，藍圖名稱（有任務的才是
  連結）與明細裡的任務都開 BlueprintMissionsModal。

  玩家頁「藍圖 › 登記藍圖資料」再傳 registeredUuids（我的藍圖的 blueprint_uuid）就變成可登記：
  每列前面有勾選框（批量登記，勾選跨頁保留，底部出現登記列＋共用的「取得方式」）、最後一欄
  「登記」按鈕（登記這一張）；已登記的標「已登記」且不能再勾。都走 POST /player/blueprints/bulk，
  後端也會再擋重複（Blueprint.bulk_create_for_player）。登記完 emit('registered') 讓父層重抓我的藍圖。
  原本獨立的「批量登記」元件已併進這裡（已刪除）。

  玩家頁傳 sharedFilters（{ q, types, hasMissions, hideAvailable, unregistered, followed }）時，名稱／類型／只看需任務解鎖
  全部改用「藍圖」分頁頂端的共用搜尋卡，這裡自己的條件卡整個不顯示；hideAvailable＝不列預設可用的
  （視同已登記，後端 available=0）；unregistered＝只顯示未登記（後端 unregistered=1 依玩家 token 排除自己已登記的，
  登記完名冊一變就重抓這一頁）。

  後台的條件、排序、頁碼記在網址（BlueprintListView 傳 admin-url-prefix="bm_"，useAdminUrlState），搜尋卡有「複製連結」。

  玩家頁面顯示（後台才有的欄位與篩選）：PlayerVisibleToggle，規則見 src/models/visibility.py；
  玩家 token 呼叫 /blueprint/master 時後端本來就只回顯示的。

  中文：藍圖名稱用同步時存的 name_zh（依產出物 class 查 sc_translations，比用
  英文名稱反查準）；類型用 utils/blueprintOutputType.js；材料名稱用
  utils/translations.js 即時查。
-->
<template>
  <!-- 換頁載入中保留舊的列（只變淡），不讓頁面瞬間變短；變短會讓瀏覽器把畫面捲到下面去 -->
  <div ref="rootEl" class="sf-scroll-anchor" :class="{ 'sf-list-loading': loading }">
    <!-- 後台搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；玩家頁一律用「藍圖」分頁的共用搜尋卡 -->
    <AdminSearchCard v-if="!shared" :active="hasActiveFilters" :copy-link="adminUrl ? adminUrl.flushNow : false" @clear="resetFilters">
      <AdminSearchField label="藍圖（英文／中文）" :for-id="`${uid}-q`" col="col-12 col-md-6 col-xl-3">
        <input :id="`${uid}-q`" v-model="nameQuery" type="search" class="form-control form-control-sm" placeholder="輸入藍圖名稱">
      </AdminSearchField>
      <AdminSearchField label="類型" :for-id="`${uid}-type`" col="col-6 col-md-3 col-xl-2">
        <MultiSelectFilter :id="`${uid}-type`" :model-value="selectedTypes" label="類型" :options="typeOptions" searchable block placeholder="全部"
          @update:model-value="v => { selectedTypes = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="預設可用" :for-id="`${uid}-available`" col="col-6 col-md-3 col-xl-2">
        <SfChoice :id="`${uid}-available`" :model-value="availableSel" :options="YES_NO_CHOICES" label="預設可用"
          @update:model-value="v => { availableSel = v; reload(0) }" />
      </AdminSearchField>
      <AdminSearchField label="解鎖任務" :for-id="`${uid}-has-missions`" col="col-6 col-md-3 col-xl-2">
        <div :id="`${uid}-has-missions`" class="sf-pills">
          <SfToggle :model-value="hasMissionsOnly" @update:model-value="v => { hasMissionsOnly = v; reload(0) }">需任務解鎖</SfToggle>
        </div>
      </AdminSearchField>
      <AdminSearchField v-if="!player" label="玩家頁面" :for-id="`${uid}-visible`" col="col-6 col-md-3 col-xl-2">
        <SfChoice :id="`${uid}-visible`" :model-value="playerVisible" :options="VISIBLE_CHOICES" label="玩家頁面"
          @update:model-value="v => { playerVisible = v; reload(0) }" />
      </AdminSearchField>
      <template v-if="!player" #options>
        <SfToggle :model-value="missingZhOnly" @update:model-value="v => { missingZhOnly = v; reload(0) }">只看沒有中文</SfToggle>
      </template>
    </AdminSearchCard>

    <p v-if="looseMatch" class="small text-muted mb-2 sf-loose-note"><i class="bi bi-info-circle me-1"></i>沒有以這些字開頭的名稱，以下是名稱中間含有這串字的結果。</p>
    <div :class="cardClass">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <!-- 玩家頁：手機上每列變卡片（sf-stack，見 scifi-theme.css）；後台不受影響 -->
          <table class="table table-hover align-middle mb-0" :class="{ 'sf-stack': player }">
            <thead class="table-light">
              <tr>
                <th v-if="registerable" class="ps-3" style="width: 2.5rem">
                  <input class="form-check-input" type="checkbox" aria-label="全選本頁"
                    :checked="allSelectableChecked" :indeterminate.prop="someSelectableChecked && !allSelectableChecked"
                    :disabled="!selectableRows.length" @change="togglePage($event.target.checked)">
                </th>
                <SortTh :sort="sort" :field="player ? 'name_zh' : 'name'" :class="{ 'ps-3': !registerable }">{{ player ? '名稱' : '藍圖（英文）' }}</SortTh>
                <SortTh v-if="!player" :sort="sort" field="name_zh">中文</SortTh>
                <SortTh v-if="cols.show('type')" :sort="sort" field="type">類型</SortTh>
                <!-- 玩家頁在手機／平板藏次要欄位（點一列展開的配方明細看得到） -->
                <SortTh v-if="cols.show('grade')" :sort="sort" field="grade" :class="{ 'd-none d-md-table-cell': player }">等級</SortTh>
                <SortTh v-if="cols.show('craft_time')" :sort="sort" field="craft_time" :class="{ 'd-none d-lg-table-cell': player }">製作時間</SortTh>
                <SortTh v-if="cols.show('ingredients')" :sort="sort" field="ingredients" class="text-end" :class="{ 'd-none d-md-table-cell': player }">材料數</SortTh>
                <SortTh v-if="cols.show('available')" :sort="sort" field="available" :class="{ 'd-none d-lg-table-cell': player }">預設可用</SortTh>
                <th v-if="cols.show('missions')" class="text-end" :class="{ 'pe-3': player && !registerable, 'd-none d-md-table-cell': player }">解鎖任務</th>
                <th v-if="registerable" class="pe-3"></th>
                <SortTh v-if="!player" :sort="sort" field="player_visible" class="pe-3">玩家頁面</SortTh>
              </tr>
            </thead>
            <tbody>
              <!-- 換頁時保留舊的列只變淡：沒有列時才顯示「載入中」 -->
              <SfStateRow :colspan="colspan" :loading="loading && !rows.length" :error="loadFailed ? '讀取藍圖資料失敗。' : ''"
                :empty="!rows.length" :empty-text="hasActiveFilters ? '沒有符合篩選條件的藍圖' : '尚無藍圖資料'"
                :retry-class="player ? 'btn-primary' : 'btn-link p-0'" @retry="reload(offset)">
                <template v-for="bp in rows" :key="bp._id">
                  <tr class="bp-row" :class="{ 'bp-registered': registerable && isRegistered(bp) }"
                    @click="toggle(bp)">
                    <td v-if="registerable" class="ps-3 sf-stack__check" @click.stop>
                      <input class="form-check-input" type="checkbox" :checked="selected.has(bp._id)"
                        :disabled="isRegistered(bp)" :aria-label="`勾選 ${bp.name_zh || bp.name}`"
                        @change="toggleOne(bp._id, $event.target.checked)">
                    </td>
                    <td class="sf-stack__title" :class="{ 'ps-3': !registerable }">
                      <!-- 展開配方明細的開關（列本身只留滑鼠點擊，鍵盤／報讀走這顆按鈕） -->
                      <button type="button" class="btn btn-sm px-2 me-1 bp-toggle" :class="player ? 'btn-secondary' : 'btn-outline-secondary'"
                        :aria-expanded="expandedId === bp._id ? 'true' : 'false'" :aria-label="`配方明細 ${bp.name_zh || bp.name}`"
                        @click.stop="toggle(bp)">
                        <i class="bi" :class="expandedId === bp._id ? 'bi-chevron-down' : 'bi-chevron-right'"></i>
                      </button>
                      <span v-if="player" class="sf-name">
                        <button v-if="bp.mission_count" type="button" class="btn btn-sm btn-info px-2 text-start fw-semibold"
                          @click.stop="openMissions(bp)">{{ bp.name_zh || bp.name }}</button>
                        <span v-else class="fw-semibold">{{ bp.name_zh || bp.name }}</span>
                        <span v-if="bp.name_zh" class="sf-name__en">{{ bp.name }}</span>
                        <WikeloButton v-if="bp.output_item_uuid" :uuids="[bp.output_item_uuid]" :name="bp.name_zh || bp.name" button-class="mt-1" />
                      </span>
                      <template v-else>
                        <span class="fw-semibold">{{ bp.name }}</span>
                        <div class="small text-muted font-monospace ms-3">{{ bp.key }}</div>
                      </template>
                    </td>
                    <td v-if="!player">
                      <span v-if="bp.name_zh">{{ bp.name_zh }}</span>
                      <span v-else class="text-muted">—</span>
                    </td>
                    <td v-if="cols.show('type')" :class="{ small: !player }" data-label="類型">{{ bp.output_type ? blueprintTypeLabel(bp.output_type) : (bp.output_type_label || '—') }}</td>
                    <td v-if="cols.show('grade')" :class="player ? 'd-none d-md-table-cell' : 'small'" data-label="等級">{{ bp.output_grade || '—' }}</td>
                    <td v-if="cols.show('craft_time')" :class="player ? 'd-none d-lg-table-cell' : 'small'" data-label="製作時間">{{ craftDuration(bp) || '—' }}</td>
                    <td v-if="cols.show('ingredients')" class="text-end" :class="player ? 'd-none d-md-table-cell' : 'small'" data-label="材料數">{{ bp.ingredient_count ?? '—' }}</td>
                    <td v-if="cols.show('available')" :class="player ? 'd-none d-lg-table-cell' : 'small'">{{ bp.is_available_by_default ? '是' : '否' }}</td>
                    <td v-if="cols.show('missions')" class="text-end" :class="{ small: !player, 'pe-3': player && !registerable, 'd-none d-md-table-cell': player }" data-label="解鎖任務">
                      <span v-if="bp.mission_count">{{ bp.mission_count }} 個</span>
                      <span v-else-if="bp.event" :title="eventText(bp)">{{ eventShort(bp) }}</span>
                      <span v-else class="text-muted">—</span>
                    </td>
                    <td v-if="registerable" class="pe-3 text-end text-nowrap sf-stack__actions" @click.stop>
                      <FollowButton v-if="player" kind="blueprint" :ref-id="bp._id" :name="bp.name_zh || bp.name" icon class="me-1" />
                      <!-- 手機上這兩顆只留圖示（文字 d-none d-sm-inline），不然會擠出表格 -->
                      <button type="button" class="btn btn-sm btn-info me-1" aria-label="品質試算"
                        @click="qualityRef?.open({ uuid: bp._id, name: bp.name_zh || bp.name })">
                        <i class="bi bi-sliders"></i><span class="d-none d-sm-inline ms-1">品質試算</span>
                      </button>
                      <button v-if="isRegistered(bp) && canOpen" type="button" class="btn btn-sm btn-info" title="到艦長室查看"
                        :aria-label="`到艦長室查看 ${bp.name_zh || bp.name}`" @click="openMyBlueprint(bp._id)">
                        <i class="bi bi-check-circle-fill me-1" aria-hidden="true"></i>已登記</button>
                      <span v-else-if="isRegistered(bp)" class="sf-tree-chip">已登記</span>
                      <button v-else type="button" class="btn btn-sm btn-success" :disabled="submitting"
                        :aria-label="`登記 ${bp.name_zh || bp.name}`" @click="register([bp._id])">
                        <i class="bi bi-plus-lg"></i><span class="d-none d-sm-inline ms-1">登記</span>
                      </button>
                    </td>
                    <td v-if="!player" class="pe-3">
                      <PlayerVisibleToggle dataset="blueprints" :doc-id="bp._id" :row="bp" />
                    </td>
                  </tr>
                  <tr v-if="expandedId === bp._id" class="bp-detail sf-stack__detail">
                    <td :colspan="colspan" class="ps-5 pe-3 py-2" :class="{ small: !player }">
                      <div v-if="player" class="sf-sheet__head sf-stack__sheet-head">
                        <h3 class="sf-sheet__title">{{ bp.name_zh || bp.name }}</h3>
                        <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="expandedId = ''"><i class="bi bi-x-lg"></i></button>
                      </div>
                      <div v-if="detailLoading" class="text-muted">
                        <span class="spinner-border spinner-border-sm me-2"></span>載入中…
                      </div>
                      <div v-else-if="!detail">
                        <span class="text-warning">讀取配方失敗。</span>
                        <button type="button" class="btn btn-sm ms-1" :class="player ? 'btn-primary' : 'btn-secondary'" @click="loadDetail(bp)">
                          <i class="bi bi-arrow-clockwise me-1"></i>重試
                        </button>
                      </div>
                      <div v-else class="row g-3">
                        <div class="col-md-6">
                          <div class="fw-semibold mb-1">材料</div>
                          <div v-if="!detail.ingredients?.length" class="text-muted">—</div>
                          <div v-for="(ing, i) in detail.ingredients || []" :key="`i${i}`">
                            {{ materialLabel(ing) }}
                            <span class="text-muted">· {{ fmtQty(ing) }}</span>
                          </div>
                        </div>
                        <div class="col-md-6">
                          <div class="fw-semibold mb-1">拆解回收</div>
                          <div v-if="!detail.dismantle_returns?.length" class="text-muted">—</div>
                          <div v-for="(ret, i) in detail.dismantle_returns || []" :key="`r${i}`">
                            {{ materialLabel(ret) }}
                            <span class="text-muted">· {{ fmtQty(ret) }}</span>
                          </div>
                        </div>
                        <div class="col-12">
                          <div class="fw-semibold mb-1">解鎖任務<span v-if="detailMissions.length" class="text-muted fw-normal ms-1">{{ detailMissions.length }} 個</span></div>
                          <div v-if="detail.event" class="mb-1"><span :class="player ? 'sf-chip sf-chip--accent mb-0' : 'badge bg-info'">{{ eventText(detail) }}</span></div>
                          <div v-if="!detailMissions.length && !detail.event" class="text-muted">—</div>
                          <div v-else-if="detailMissions.length" class="bp-missions">
                            <div v-for="m in shownMissions" :key="m._id" class="bp-mission">
                              <button v-if="player" type="button" class="btn btn-sm btn-info px-2 text-start bp-mission__title" @click="openMissions(bp)">
                                {{ zhPair(m.title, m.title_zh) }}
                              </button>
                              <RouterLink v-else :to="{ path: adminPath('/missions'), query: { id: m._id } }" class="bp-mission__title fw-semibold">{{ zhPair(m.title, m.title_zh) }}</RouterLink>
                              <div class="bp-mission__meta">
                                <span v-for="f in missionFlags(m)" :key="f.label" :class="player ? 'sf-chip sf-chip--warn mb-0' : 'badge bg-danger'" :title="f.title">{{ f.label }}</span>
                                <span v-if="m.chance !== null && m.chance !== undefined" class="bp-mission__chance">機率 {{ fmtChance(m.chance) }}</span>
                                <span v-if="m.faction_name || m.mission_giver">{{ factionLabel(m) }}</span>
                                <span v-if="m.star_systems?.length">{{ m.star_systems.map(systemLabel).join('、') }}</span>
                                <span v-if="m.reward_scope">{{ typeLabel(m.reward_scope) }}</span>
                              </div>
                            </div>
                          </div>
                          <button v-if="detailMissions.length > MISSIONS_PREVIEW" type="button" class="btn btn-sm mt-2"
                            :class="player ? 'btn-secondary' : 'btn-outline-secondary'" @click="missionsAll = !missionsAll">
                            <i class="bi me-1" :class="missionsAll ? 'bi-chevron-up' : 'bi-chevron-down'"></i>{{ missionsAll ? '收合' : `顯示全部 ${detailMissions.length} 個` }}</button>
                        </div>
                        <div v-if="!player" class="col-12 text-muted">
                          UUID <span class="font-monospace">{{ detail._id }}</span>
                          <span v-if="detail.game_version"> · {{ detail.game_version }}</span>
                          <span v-if="detail.unlocking_missions_count"> · 解鎖任務 {{ detail.unlocking_missions_count }} 個</span>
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

    <SfPager class="mt-2" :total="total" :offset="offset" :limit="limit" :loading="loading" :admin="!player" @page="goPage" />

    <!-- ── 批量登記列（有勾選才出現；勾選跨頁保留）──────────────── -->
    <!-- sf-sticky-bar：手機上固定在畫面底部 -->
    <div v-if="registerable && selected.size" :class="[cardClass, 'sf-search', 'mt-3', 'bp-submit', 'sf-sticky-bar']">
      <div class="card-body">
        <div class="d-flex flex-wrap align-items-center gap-2">
          <span class="fw-semibold">已選 {{ selected.size }} 張</span>
          <button type="button" class="btn btn-sm btn-warning" @click="selected.clear()">清除勾選</button>
          <span class="flex-grow-1"></span>
          <input v-model="acquisitionMethod" type="text" class="form-control form-control-sm"
            style="max-width: 12rem" placeholder="取得方式（可留空）" aria-label="取得方式（套用到這批全部）">
          <button type="button" class="btn btn-sm btn-success" :disabled="submitting || selected.size > maxBulk"
            @click="register([...selected], acquisitionMethod)">
            <span v-if="submitting" class="spinner-border spinner-border-sm me-1"></span>
            登記這 {{ selected.size }} 張
          </button>
        </div>
        <div v-if="selected.size > maxBulk" class="small text-danger mt-1">
          一次最多 {{ maxBulk }} 張，請先取消一些。
        </div>
      </div>
    </div>

    <!-- 品質試算（跳出視窗，跟我的藍圖同一個元件），登記前就能先試算 -->
    <BlueprintQualityModal v-if="registerable" ref="qualityRef" :fetcher="fetcher" />
    <BlueprintMissionsModal v-if="player" ref="missionsRef" :fetcher="fetcher" :registered-uuids="registeredUuids" />
  </div>
</template>

<script setup>
import { useSavedReload } from '@/composables/useSavedOnly'
import { follows } from '@/utils/myFollows'
import FollowButton from '@/components/FollowButton.vue'
import SfChoice from '@/components/SfChoice.vue'
import { VISIBLE_CHOICES, YES_NO_CHOICES } from '@/utils/adminChoices'
import WikeloButton from '@/components/WikeloButton.vue'
import { getJson as fetchJson } from '@/utils/getJson'
import { registerBlueprints } from '@/utils/myBlueprints'
import { useColumns } from '@/composables/useColumns'
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { scrollToListTop } from '@/utils/scrollAnchor'
import { apiFetch } from '@/api'
import { useOpenMyBlueprint } from '@/composables/useOpenMyBlueprint'
import BlueprintMissionsModal from '@/components/BlueprintMissionsModal.vue'
import BlueprintQualityModal from '@/components/BlueprintQualityModal.vue'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SortTh from '@/components/SortTh.vue'
import SfPager from '@/components/SfPager.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import SfToggle from '@/components/SfToggle.vue'
import { loadTranslations } from '@/utils/translations'
import { useTableSort } from '@/composables/useTableSort'
import { urlArr, urlStr, useListUrl } from '@/composables/useUrlSync'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { adminPath } from '@/router'
import PlayerVisibleToggle from '@/components/PlayerVisibleToggle.vue'
import { blueprintTypeLabel, blueprintTypeOptions, loadBlueprintTypeZh } from '@/utils/blueprintOutputType'
import { factionLabel, fmtChance, missionFlags, missionSystemLabel, missionTypeLabel, zhPair } from '@/utils/mission'
import { eventShort, eventText } from '@/utils/blueprintUnlock'
import { craftDuration } from '@/utils/craftCalc'
import { loadMaterialZh, materialLabel } from '@/utils/blueprintMaterial'

const props = defineProps({
  /** 帶身分的 fetch（後台 apiFetch、玩家頁 playerFetch），回傳 Response 或 null */
  fetcher: { type: Function, default: apiFetch },
  /** 玩家頁模式：名稱合併成一欄、有任務的名稱可點開看解鎖任務、沒有後台專用的篩選 */
  player: { type: Boolean, default: false },
  cardClass: { type: String, default: 'card shadow-sm border-0' },
  /** 玩家頁分頁用 v-show 一直掛著，第一次變成可見才載入（跟 MiningLookup 一樣） */
  active: { type: Boolean, default: true },
  /** 玩家頁「藍圖」分頁的共用搜尋卡 { q, types, available, hasMissions }；null＝用這裡自己的條件卡（後台） */
  sharedFilters: { type: Object, default: null },
  /** 玩家頁「登記藍圖資料」：我的藍圖已登記的 blueprint_uuid；null＝不能登記（後台／純瀏覽） */
  registeredUuids: { type: Array, default: null },
  /** 排序、頁碼、展開的那一筆記在網址上的前綴（資料庫的分享連結，composables/useUrlSync.js）；空＝不記 */
  urlPrefix: { type: String, default: '' },
  /**
   * 後台：條件、排序、頁碼記在網址上的前綴（composables/useAdminUrlState.js，不存 localStorage）；空＝不記。
   * 玩家頁用上面的 urlPrefix（useUrlSync），兩個不要同時給。
   */
  adminUrlPrefix: { type: String, default: '' },
})
const emit = defineEmits(['registered'])

let uidSeq = 0
const uid = `bp-master-${props.player ? 'p' : 'a'}${++uidSeq}`

const limit = 50
const rows = ref([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const loadFailed = ref(false)

const types = ref([])
const nameQuery = ref('')
// 上一次查詢用的名稱（名稱的延遲查詢用來判斷要不要再查）
let lastName = ''
const selectedTypes = ref([])
// 預設可用：'' 不篩、'1' 只看預設可用、'0' 不列預設可用
const availableSel = ref('')
const missingZhOnly = ref(false)
// 玩家頁「登記藍圖資料」預設只看需任務解鎖的（預設可用的不用特地登記）
const hasMissionsOnly = ref(props.player && props.registeredUuids !== null)
const playerVisible = ref('')

const shared = computed(() => props.sharedFilters !== null)
const effectiveQuery = computed(() => (shared.value ? (props.sharedFilters.q || '') : nameQuery.value).trim())
const effectiveTypes = computed(() => (shared.value ? (props.sharedFilters.types || []) : selectedTypes.value))
// '1' 只看預設可用、'0' 不列預設可用、'' 不篩
const effectiveAvailable = computed(() => {
  if (!shared.value) return availableSel.value
  if (props.sharedFilters.hideAvailable) return '0'
  return props.sharedFilters.available ? '1' : ''
})
const effectiveHasMissions = computed(() => (shared.value ? !!props.sharedFilters.hasMissions : hasMissionsOnly.value))

const registerable = computed(() => props.player && props.registeredUuids !== null)
/** 正在品質試算的藍圖（登記藍圖資料） */
const qualityRef = ref(null)
const colspan = computed(() => (props.player ? 7 + (registerable.value ? 2 : 0) : 9))

// ── 登記（玩家頁「登記藍圖資料」）────────────────────────────
// 跟後端的 MAX_BULK_BLUEPRINTS 一致
const maxBulk = 200
const registeredSet = computed(() => new Set(props.registeredUuids || []))
const isRegistered = bp => registeredSet.value.has(bp._id)
/** 勾選中的 uuid，跨頁保留 */
const selected = reactive(new Set())
const acquisitionMethod = ref('')
const submitting = ref(false)
const selectableRows = computed(() => rows.value.filter(bp => !isRegistered(bp)))
const allSelectableChecked = computed(() =>
  selectableRows.value.length > 0 && selectableRows.value.every(bp => selected.has(bp._id)))
const someSelectableChecked = computed(() => selectableRows.value.some(bp => selected.has(bp._id)))

function toggleOne(id, checked) {
  if (checked) selected.add(id)
  else selected.delete(id)
}

function togglePage(checked) {
  for (const bp of selectableRows.value) {
    if (checked) selected.add(bp._id)
    else selected.delete(bp._id)
  }
}

// 別處（單張登記、我的藍圖刪除）改了名冊，已登記的就不該還勾著
watch(registeredSet, (set) => {
  for (const id of [...selected]) if (set.has(id)) selected.delete(id)
  // 「只顯示未登記」時剛登記的要從清單消失；這一頁被登記光了就退回上一頁
  if (loaded && shared.value && props.sharedFilters.unregistered) {
    const left = rows.value.filter(bp => !set.has(bp._id)).length
    reload(!left && offset.value > 0 ? Math.max(0, offset.value - limit) : offset.value)
  }
})


async function register(uuids, method = '') {
  if (!uuids.length || submitting.value) return
  submitting.value = true
  try {
    // 共用的登記流程（utils/myBlueprints.js）：結果用 toast 回報（跳過、查不到的也講），全站的已登記狀態一起更新
    const data = await registerBlueprints(props.fetcher, uuids, method)
    if (!data) return
    uuids.forEach(id => selected.delete(id))
    emit('registered', data)
  } finally {
    submitting.value = false
  }
}
const typeOptions = computed(() => blueprintTypeOptions(types.value))

// 共用搜尋卡（玩家頁）時條件卡不顯示；空結果訊息用共用條件判斷
const hasActiveFilters = computed(() => (shared.value
  ? !!(effectiveQuery.value || effectiveTypes.value.length || effectiveHasMissions.value)
  : (!!nameQuery.value.trim() || selectedTypes.value.length > 0 || !!availableSel.value || missingZhOnly.value
    || hasMissionsOnly.value || !!playerVisible.value)))

const expandedId = ref('')
const detail = ref(null)
const detailMissions = ref([])
// 解鎖任務多的藍圖先列前幾個，其餘按「顯示全部」
const MISSIONS_PREVIEW = 6
const missionsAll = ref(false)
const shownMissions = computed(() => (missionsAll.value ? detailMissions.value : detailMissions.value.slice(0, MISSIONS_PREVIEW)))
const detailLoading = ref(false)
const missionsRef = ref(null)
const { canOpen, openMyBlueprint } = useOpenMyBlueprint()

// 共用 utils/getJson；這裡要整個回應（success、data、total…），失敗回 null
const getJson = async path => { const r = await fetchJson(props.fetcher, path); return r.ok ? r.body : null }

function query(params) {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) v.forEach(x => sp.append(k, x))
    else if (v !== '' && v !== null && v !== undefined) sp.append(k, v)
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

// 點表頭排序（後端，見 src/models/item.py 的 BlueprintMaster.list_all）
const sort = useTableSort(null, { onChange: () => reload(0) })
// 顯示哪些欄位（玩家頁工具列的「欄位」按鈕，composables/useColumns.js；後台沒有網址前綴就全部顯示）
const cols = useColumns(props.player ? props.urlPrefix : '', [
  { key: 'name', label: '名稱', locked: true }, { key: 'type', label: '類型' }, { key: 'grade', label: '等級' },
  { key: 'craft_time', label: '製作時間' }, { key: 'ingredients', label: '材料數' }, { key: 'available', label: '預設可用' },
  { key: 'missions', label: '解鎖任務' },
])
// 資料庫的分享連結：排序、頁碼、展開的那一筆記在網址上（composables/useUrlSync.js）
const listUrl = useListUrl(props.urlPrefix, { active: () => props.active, sort, offset, openId: expandedId, limit })
// 後台的條件、排序、頁碼記在網址（adminUrlPrefix，例如 bm_）：名稱 q、類型 t、預設可用 av、需任務解鎖 hm、
// 玩家頁面 pv、只看沒有中文 zh、排序 s／d、頁碼 p。讀取放在名稱的 300ms debounce watch 之前，開場不會多查一次。
let adminStartOffset = 0
const SORT_FIELDS = ['name', 'name_zh', 'type', 'grade', 'craft_time', 'ingredients', 'available', 'player_visible']
const adminUrl = props.adminUrlPrefix && !props.player && !shared.value
  ? useAdminUrlState(props.adminUrlPrefix, {
    active: () => props.active,
    read: (q) => {
      nameQuery.value = urlStr(q.q)
      lastName = nameQuery.value.trim()
      selectedTypes.value = urlArr(q.t)
      availableSel.value = ['0', '1'].includes(urlStr(q.av)) ? urlStr(q.av) : ''
      hasMissionsOnly.value = urlStr(q.hm) === '1'
      playerVisible.value = ['0', '1'].includes(urlStr(q.pv)) ? urlStr(q.pv) : ''
      missingZhOnly.value = urlStr(q.zh) === '1'
      if (SORT_FIELDS.includes(urlStr(q.s))) {
        sort.sortKey.value = urlStr(q.s)
        sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
      }
      const p = parseInt(urlStr(q.p), 10)
      if (p > 1) adminStartOffset = (p - 1) * limit
    },
    write: () => ({
      q: nameQuery.value.trim(),
      t: selectedTypes.value,
      av: availableSel.value,
      hm: hasMissionsOnly.value,
      pv: playerVisible.value,
      zh: missingZhOnly.value,
      s: sort.sortKey.value,
      d: sort.sortKey.value && sort.sortDir.value === 'desc' ? 'desc' : '',
      p: offset.value > 0 ? Math.floor(offset.value / limit) + 1 : '',
    }),
  })
  : null
// 名稱關鍵字照「字首」規則找不到、後端放寬成任意位置才找到（回應 match='loose'，見 src/models/name_search.py）
const looseMatch = ref(false)

useSavedReload(follows, () => loaded && shared.value && !!props.sharedFilters.followed, { rows, offset, limit, reload })

async function reload(newOffset = 0) {
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  expandedId.value = ''
  if (!shared.value) lastName = effectiveQuery.value
  const body = await getJson(`/blueprint/master${query({
    q: effectiveQuery.value,
    output_type: effectiveTypes.value,
    available: effectiveAvailable.value,
    missing_zh: missingZhOnly.value ? 1 : '',
    has_missions: effectiveHasMissions.value ? 1 : '',
    player_visible: props.player ? '' : playerVisible.value,
    unregistered: shared.value && props.sharedFilters.unregistered ? 1 : '',
    followed: shared.value && props.sharedFilters.followed ? 1 : '',
    ...sort.params.value,
    limit, offset: newOffset,
  })}`)
  if (body?.success) {
    rows.value = body.data || []
    total.value = body.total || 0
    looseMatch.value = body.match === 'loose'
    const want = listUrl.takeOpen(rows.value)
    if (want) toggle(rows.value.find(r => r._id === want))
  } else {
    rows.value = []
    total.value = 0
    loadFailed.value = true
  }
  loading.value = false
}

function resetFilters() {
  nameQuery.value = ''
  selectedTypes.value = []
  availableSel.value = ''
  missingZhOnly.value = false
  hasMissionsOnly.value = false
  playerVisible.value = ''
  reload(0)
}

async function loadTypes() {
  const body = await getJson('/blueprint/master/types?with_sub=1')
  if (body?.success) {
    types.value = body.data || []
    loadBlueprintTypeZh(types.value)
  }
}

async function toggle(bp) {
  if (expandedId.value === bp._id) {
    expandedId.value = ''
    return
  }
  expandedId.value = bp._id
  await loadDetail(bp)
}

async function loadDetail(bp) {
  detail.value = null
  detailMissions.value = []
  missionsAll.value = false
  detailLoading.value = true
  const [body, mbody] = await Promise.all([
    getJson(`/blueprint/master/${encodeURIComponent(bp._id)}`),
    bp.mission_count ? getJson(`/mission/for-blueprint/${encodeURIComponent(bp._id)}`) : Promise.resolve(null),
  ])
  if (expandedId.value !== bp._id) return   // 載入途中已經點了別列
  detail.value = body?.success ? body.data : null
  detailMissions.value = mbody?.success ? (mbody.data || []) : []
  detailLoading.value = false
  if (detail.value) loadMaterialZh(detail.value)
  // 解鎖任務的星系、類型中文（同 MissionDetail）
  loadTranslations('location', detailMissions.value.flatMap(m => m.star_systems || []))
  loadTranslations('mission_type', detailMissions.value.map(m => m.reward_scope).filter(Boolean))
}

const typeLabel = missionTypeLabel
const systemLabel = missionSystemLabel

function openMissions(bp) {
  missionsRef.value?.open({ uuid: bp._id, name: bp.name, name_zh: bp.name_zh, output_type: bp.output_type })
}

function fmtQty(m) {
  if (m.quantity_scu !== null && m.quantity_scu !== undefined) return `${m.quantity_scu} SCU`
  if (m.quantity !== null && m.quantity !== undefined) return `× ${m.quantity}`
  return '—'
}

let loaded = false
watch(() => props.active, (v) => {
  if (!v || loaded) return
  loaded = true
  if (!shared.value) loadTypes()
  const start = adminStartOffset || listUrl.startOffset()
  adminStartOffset = 0
  reload(start)
}, { immediate: true })

// 共用搜尋卡每打一個字就會換一次，等停手 300ms 再查；還沒展開過（未載入）就先不查
let sharedTimer = null
watch(() => props.sharedFilters, () => {
  if (!loaded) return
  clearTimeout(sharedTimer)
  sharedTimer = setTimeout(() => reload(0), 300)
}, { deep: true })
// 後台搜尋卡的名稱：打字停 300ms 就查（比照玩家頁的共用搜尋卡）
let nameTimer = null
watch(nameQuery, () => {
  if (!loaded || shared.value) return
  clearTimeout(nameTimer)
  if (nameQuery.value.trim() === lastName) return   // 清除篩選時已經重查過
  nameTimer = setTimeout(() => reload(0), 300)
})
onBeforeUnmount(() => { clearTimeout(sharedTimer); clearTimeout(nameTimer) })

// 上一頁／下一頁：載入後把列表頂端捲回畫面（不然會停在最下方的分頁按鈕，見 utils/scrollAnchor.js）
const rootEl = ref(null)
async function goPage(newOffset) {
  await reload(newOffset)
  scrollToListTop(rootEl.value)
}
</script>

<style scoped>
.bp-row { cursor: pointer; }
.bp-detail > td { background: var(--bs-tertiary-bg); }
.scifi-page .bp-detail > td { background: var(--sf-inset); }
.bp-registered > td { opacity: .6; }
/* 解鎖任務：一個任務一格，寬螢幕自動多欄，機率等資訊放第二行 */
.bp-missions { display: grid; grid-template-columns: repeat(auto-fill, minmax(16rem, 1fr)); gap: .5rem; }
.bp-mission {
  min-width: 0; padding: .5rem .6rem; border-radius: .5rem; overflow-wrap: anywhere;
  border: 1px solid var(--sf-border, var(--bs-border-color)); background: var(--sf-panel, var(--bs-body-bg));
}
.bp-mission__title { display: inline-block; max-width: 100%; }
.bp-mission__meta { display: flex; flex-wrap: wrap; gap: .15rem .75rem; margin-top: .3rem;
  font-size: var(--sf-fs-xs); color: var(--sf-text-muted, var(--bs-secondary-color)); }
.bp-mission__chance { font-weight: 600; color: var(--sf-accent-2-text, var(--sf-accent-2, var(--bs-body-color))); }
/* 手機上 .sf-sticky-bar 由 scifi-theme.css 固定在底部，這裡只管桌機／平板 */
@media (min-width: 768px) {
  .bp-submit { position: sticky; bottom: .5rem; z-index: 10; }
}
</style>
