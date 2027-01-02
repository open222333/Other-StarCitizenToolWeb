<!--
  艦長室 › 藍圖：工具列、共用搜尋卡（開登記視窗或在資料庫 › 藍圖時 Teleport 過去）、我的藍圖列表（配方展開、品質試算、解鎖任務、刪除）。
  從 views/MyPlayerView.vue 拆出來（優化檢查 C5）：狀態與操作在 MyPlayerView／composables（useMyInventory、useMyBlueprintList、useMyFleet），
  這裡用 inject（myInventory／myBlueprints／myFleet＝各 composable 整包、myPlayerPage＝頁面共用值）拿同一份，範本照原樣。多根節點（不包外層 div）：搜尋卡維持是 .scifi-body（.sf-split）的直接子層。
-->
<template>
  <!-- ══════════ 藍圖 › 工具列（同倉庫：開關＋重新整理放最上面）══════════ -->
  <div v-show="!isGuest && activePane === 'blueprints'" class="sf-toolbar">
    <button aria-label="登記藍圖資料" aria-haspopup="dialog" class="btn btn-sm btn-success" @click="bpDataOpen = true">
      <i class="bi bi-journal-text me-1"></i><span class="sf-btn-text">登記藍圖資料</span>
    </button>
    <button class="btn btn-sm btn-primary" @click="loadBlueprints" aria-label="重新整理"><i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span></button>
  </div>
  <!-- 藍圖 › 共用搜尋：同一組名稱／類型／需任務解鎖同時篩「我的藍圖」「登記藍圖資料」；
       展開登記藍圖資料時多一個「只顯示未登記」（預設勾選）。
       預設可用的藍圖視同已登記，兩邊都不列（不需要勾選）。
       名稱打字就即時篩（子字串），同時跳出主檔的候選，點一個就代入名稱 -->
  <Teleport defer :to="bpCardTarget || '#bp-modal-filters'" :disabled="!bpCardTarget">
  <div v-show="(!isGuest && activePane === 'blueprints') || itemsBpActive" class="card scifi-card sf-search mb-3">
    <div class="card-body py-3">
      <div class="row g-2 g-md-3 align-items-start">
        <div class="col col-md-5">
          <label class="form-label small fw-semibold mb-1" for="bp-filter-q">藍圖名稱</label>
          <AutocompleteField id="bp-filter-q" v-model="bpFilterQuery" :search="q => searchBlueprintNames(playerAuth.playerFetch, q)"
            :get-label="nameLabel" :get-meta="blueprintNameMeta"
            aria-label="藍圖名稱" placeholder="輸入藍圖名稱（中英文皆可）" :min-chars="1" />
        </div>
        <!-- 手機：類型與勾選收進「篩選」底部面板 -->
        <SfFilterSheet :count="bpSheetCount" @clear="clearBpFilter">
          <div class="col-12 col-md-4">
            <label class="form-label small fw-semibold mb-1" for="bp-filter-type">類型</label>
            <MultiSelectFilter id="bp-filter-type" v-model="myBpTypes" :options="blueprintTypeOptions"
              label="類型" placeholder="全部" block searchable />
          </div>
          <div class="col-12 col-md-3">
            <span id="bp-filter-more-l" class="form-label small fw-semibold mb-1 d-block">條件</span>
            <div class="sf-pills sf-pills--field" role="group" aria-labelledby="bp-filter-more-l">
              <SfToggle v-model="bpHasMissionsOnly">只看需任務解鎖</SfToggle>
              <SfToggle v-if="bpDataOpen" v-model="bpUnregisteredOnly">只顯示未登記</SfToggle>
              <SfToggle v-else-if="itemsBpUnregShown" v-model="itemsBpUnregisteredOnly">只顯示未登記</SfToggle>
              <SavedOnlyToggle v-if="itemsBpUnregShown" :list="follows" :model-value="itemsBpFollowed" @update:model-value="setItemsBpFollowed" />
            </div>
          </div>
        </SfFilterSheet>
      </div>
      <div v-if="(bpFilterActive && activePane === 'blueprints') || (bpFilterActive && !isPhone)" class="d-flex flex-wrap align-items-center gap-2 mt-2">
        <span v-if="bpFilterActive && activePane === 'blueprints'" class="small text-muted">我的藍圖 符合 {{ filteredBlueprints.length }} / {{ visibleBlueprints.length }} 張</span>
        <button v-if="bpFilterActive && !isPhone" type="button" class="btn btn-sm btn-warning ms-auto" @click="clearBpFilter">清除篩選</button>
      </div>
    </div>
  </div>
  </Teleport>

  <!-- ══════════ 藍圖（自己的名冊，可增刪） ══════════ -->
  <div v-show="!isGuest && activePane === 'blueprints'" role="tabpanel"
       id="panel-blueprints" :aria-labelledby="'tab-blueprints'">
    <Transition name="alert-slide">
      <div v-if="blueprintError" class="alert alert-danger py-2">{{ blueprintError }}</div>
    </Transition>
    <Transition name="alert-slide">
    </Transition>

    <!-- 列表外觀：卡片＋一般字級的 hover 表格；手機上每列變卡片（sf-stack） -->
    <SfState :skeleton="6" :loading="loadingBlueprints" :empty="!filteredBlueprints.length"
      :empty-text="visibleBlueprints.length ? '沒有符合篩選條件的藍圖。' : '目前沒有登記任何藍圖。'">
    <SortSelect v-if="isPhone" class="mb-2" :sort="myBpSort" :options="MY_BP_SORT_OPTIONS" />
    <div class="card scifi-card">
    <div class="card-body p-0">
    <div style="overflow-x: auto">
    <table class="table table-hover align-middle mb-0 sf-stack">
      <thead class="table-light">
        <tr>
          <SortTh :sort="myBpSort" field="name" class="ps-3">名稱</SortTh>
          <SortTh :sort="myBpSort" field="type">類型</SortTh>
          <SortTh :sort="myBpSort" field="craft_time" class="d-none d-lg-table-cell">製作時間</SortTh>
          <SortTh :sort="myBpSort" field="ingredients">材料</SortTh>
          <SortTh :sort="myBpSort" field="notes" class="sf-wrap d-none d-md-table-cell">備註</SortTh>
          <th class="pe-3"></th>
        </tr>
      </thead>
      <tbody>
        <template v-for="bp in myBpSort.sorted.value" :key="bp._id">
        <tr :data-bp="bp.blueprint_uuid || null" class="sf-scroll-anchor" :class="{ 'bp-focus': focusBpUuid && bp.blueprint_uuid === focusBpUuid }">
          <td class="ps-3 sf-stack__title">
            <button v-if="bp.blueprint_uuid && bp.master?.mission_count" type="button" class="btn btn-sm btn-info px-2 text-start fw-semibold"
              @click="openBpMissions({ uuid: bp.blueprint_uuid, name: bp.name, name_zh: bp.master.name_zh, output_type: bp.master.output_type })">
              {{ bp.master?.name_zh || bp.name }}
            </button>
            <span v-else class="fw-semibold">{{ bp.master?.name_zh || bp.name }}</span>
            <i v-if="!bp.blueprint_uuid" class="bi bi-pencil text-muted ms-1"
               title="自由輸入，沒有對應到遊戲配方"></i>
            <span v-if="bp.master?.name_zh" class="sf-name__en">{{ bp.name }}</span>
            <div v-if="bp.master?.event" class="small text-muted">{{ eventText(bp.master) }}</div>
            <!-- 手機藏了備註欄，改顯示在名稱下面 -->
            <div v-if="bp.notes" class="small text-muted d-md-none">{{ bp.notes }}</div>
          </td>
          <td data-label="類型">{{ bp.master?.output_type ? blueprintTypeLabel(bp.master.output_type) : (bp.master?.output_type_label || '—') }}</td>
          <td class="d-none d-lg-table-cell" data-label="製作時間">{{ craftDuration(bp.master) || '—' }}</td>
          <td data-label="材料">
            <button v-if="bp.blueprint_uuid" class="btn btn-sm btn-info"
              @click="showRecipe(bp)">{{ bp.master?.ingredient_count ?? '?' }} 種</button>
            <span v-else class="text-muted">—</span>
          </td>
          <td class="text-muted sf-wrap d-none d-md-table-cell">{{ bp.notes || '—' }}</td>
          <td class="text-end text-nowrap pe-3 sf-stack__actions">
            <button v-if="bp.blueprint_uuid" class="btn btn-sm btn-info me-2"
              @click="bpQualityRef?.open({ uuid: bp.blueprint_uuid, name: bp.master?.name_zh || bp.name })">
              <i class="bi bi-sliders me-1"></i>品質試算
            </button>
            <!-- 刪除先確認（同一格換成「確定刪除？ 刪除／取消」），送出中停用 -->
            <template v-if="confirmDeleteKey === `bp:${bp._id}`">
              <span class="me-2">確定刪除？</span>
              <button class="btn btn-sm btn-danger me-2" :disabled="deletingKey === `bp:${bp._id}`"
                :aria-label="`確定刪除 ${bp.master?.name_zh || bp.name}`" @click="removeBlueprint(bp)">
                <span v-if="deletingKey === `bp:${bp._id}`" class="spinner-border spinner-border-sm me-1"></span>刪除
              </button>
              <button class="btn btn-sm btn-secondary" :disabled="deletingKey === `bp:${bp._id}`" @click="confirmDeleteKey = ''">取消</button>
            </template>
            <button v-else class="btn btn-sm btn-danger" @click="confirmDeleteKey = `bp:${bp._id}`">刪除</button>
          </td>
        </tr>
        <tr v-if="recipeFor === bp._id" class="sf-stack__detail">
          <!-- colspan 要跟 thead 的欄數一致（移除「狀態」欄後是 6） -->
          <td colspan="6">
            <div class="sf-sheet__head sf-stack__sheet-head">
              <h3 class="sf-sheet__title">材料 · {{ bp.master?.name_zh || bp.name }}</h3>
              <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="recipeFor = null"><i class="bi bi-x-lg"></i></button>
            </div>
            <!-- 材料試算：輸入要做幾個，列出每種材料需要多少（附 sc-datahub 對應頁面） -->
            <BlueprintCalculator :fetcher="playerAuth.playerFetch"
              :blueprint="{ _id: bp.blueprint_uuid, name: bp.name, name_zh: bp.master?.name_zh }"
              card-class="card scifi-card" />
          </td>
        </tr>
        </template>
      </tbody>
    </table>
    </div>
    </div>
    </div>
    </SfState>
  </div>
</template>

<script setup>
import SavedOnlyToggle from '@/components/SavedOnlyToggle.vue'
import { follows } from '@/utils/myFollows'
import { eventText } from '@/utils/blueprintUnlock'
import { defineAsyncComponent, inject } from 'vue'
import { craftDuration } from '@/utils/craftCalc'
import AutocompleteField from '@/components/AutocompleteField.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfToggle from '@/components/SfToggle.vue'
import SfFilterSheet from '@/components/SfFilterSheet.vue'
import SortSelect from '@/components/SortSelect.vue'
import SortTh from '@/components/SortTh.vue'
import SfState from '@/components/SfState.vue'
const BlueprintCalculator = defineAsyncComponent(() => import('@/components/BlueprintCalculator.vue'))

const {
  loadBlueprints, bpCardTarget, bpFilterQuery, blueprintNameMeta, bpSheetCount, clearBpFilter, myBpTypes,
  bpHasMissionsOnly, bpUnregisteredOnly, itemsBpUnregShown, itemsBpUnregisteredOnly, itemsBpFollowed, setItemsBpFollowed, bpFilterActive,
  filteredBlueprints, visibleBlueprints, blueprintError, loadingBlueprints, myBpSort, showRecipe,
  bpQualityRef, removeBlueprint, recipeFor, focusBpUuid,
} = inject('myBlueprints')
const {
  bpDataOpen, isGuest, activePane, searchBlueprintNames, playerAuth, nameLabel, blueprintTypeOptions,
  isPhone, itemsBpActive, MY_BP_SORT_OPTIONS, openBpMissions, blueprintTypeLabel, confirmDeleteKey,
  deletingKey,
} = inject('myPlayerPage')
</script>

<style scoped>
/* 從別的分頁點「已登記」跳過來的那一張：底色標示一下 */
.bp-focus > td { animation: bp-focus 2.5s ease-out; }
/* 手機每列是卡片：整張卡片標示，不是一格一格 */
@media (max-width: 767.98px) {
  .bp-focus { animation: bp-focus 2.5s ease-out; }
  .bp-focus > td { animation: none; }
}
@keyframes bp-focus { 0%, 40% { background-color: rgba(var(--sf-accent-rgb), .35); } }
@media (prefers-reduced-motion: reduce) { .bp-focus, .bp-focus > td { animation: none; background-color: rgba(var(--sf-accent-rgb), .2); } }
</style>
