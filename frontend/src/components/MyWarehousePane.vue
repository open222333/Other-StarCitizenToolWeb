<!--
  艦長室 › 倉庫：工具列、共用篩選（同時篩物品庫存與庫存紀錄）、庫存紀錄（展開區塊）、物品庫存列表。
  從 views/MyPlayerView.vue 拆出來（優化檢查 C5）：狀態與操作在 MyPlayerView／composables（useMyInventory、useMyBlueprintList、useMyFleet），
  這裡用 inject（myInventory／myBlueprints／myFleet＝各 composable 整包、myPlayerPage＝頁面共用值）拿同一份，範本照原樣。多根節點（不包外層 div）：搜尋卡維持是 .scifi-body（.sf-split）的直接子層。
-->
<template>
  <!-- ══════════ 倉庫 › 工具列：展開區塊的開關＋重新整理放最上面，開關不用捲到列表那邊 ══════════ -->
  <div v-show="!isGuest && activePane === 'warehouse'" class="sf-toolbar">
    <button aria-label="新增／異動" class="btn btn-sm btn-success" @click="stockWizardRef?.openNew()">
      <i class="bi bi-plus-slash-minus me-1"></i><span class="sf-btn-text">新增／異動</span>
    </button>
    <button :aria-label="historyOpen ? '收起紀錄' : '庫存紀錄'" class="btn btn-sm" :class="historyOpen ? 'btn-secondary' : 'btn-info'"
      :aria-expanded="historyOpen ? 'true' : 'false'" @click="historyOpen = !historyOpen">
      <i class="bi me-1" :class="historyOpen ? 'bi-x-lg' : 'bi-clock-history'"></i><span class="sf-btn-text">{{ historyOpen ? '收起紀錄' : '庫存紀錄' }}</span>
    </button>
    <button class="btn btn-sm btn-primary" @click="refreshWarehouse" aria-label="重新整理"><i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span></button>
  </div>
  <!-- 倉庫 › 共用篩選：只有這一張，同時篩「物品庫存」跟展開的「庫存紀錄」 -->
  <InventoryFilterBar v-show="!isGuest && activePane === 'warehouse'"
    :rows="warehouseFilterRows" :known-locations="locations" :counts="warehouseFilterCounts" :loc-label="locLabel"
    :type-options="itemTypeTreeOpts" v-model:q="stockFilter.q" v-model:types="stockFilter.types"
    v-model:dismantle="stockFilter.dismantle" :dismantle-options="dismantleOptions"
    v-model:systems="stockFilter.systems"
    v-model:planets="stockFilter.planets" v-model:locations="stockFilter.locations" />

  <!-- ══════════ 倉庫 › 庫存紀錄（原本的獨立分頁，改成物品庫存上方按「庫存紀錄」展開；
       舊網址 ?tab=warehouse&sub=history 直接展開）══════════ -->
  <div v-show="!isGuest && activePane === 'warehouse' && historyOpen" class="sf-drawer">
    <h3 class="sf-drawer__title"><i class="bi bi-clock-history me-1"></i>庫存紀錄</h3>
    <SfState :skeleton="6" :loading="loadingHistory" :empty="!filteredHistory.length"
      :empty-text="history.length ? '沒有符合篩選條件的紀錄。' : '目前沒有任何紀錄。'">
    <div class="card scifi-card">
    <div class="card-body p-0">
    <div style="overflow-x: auto">
    <table class="table table-hover align-middle mb-0 sf-stack history-stack">
      <thead class="table-light">
        <tr>
          <SortTh :sort="historySort" field="ts" class="ps-3">時間</SortTh>
          <SortTh :sort="historySort" field="action">動作</SortTh>
          <SortTh :sort="historySort" field="item">物品</SortTh>
          <SortTh :sort="historySort" field="location">地點</SortTh>
          <SortTh :sort="historySort" field="delta" class="text-end">數量</SortTh>
          <SortTh :sort="historySort" field="note" class="sf-wrap pe-3">備註</SortTh>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, i) in historySort.sorted.value" :key="i">
          <td class="ps-3 text-muted text-nowrap" data-label="時間">{{ formatTs(row.ts) }}</td>
          <td data-label="動作">
            <span v-if="row.delta > 0" class="badge text-bg-success">增加</span>
            <span v-else class="badge text-bg-danger">減少</span>
          </td>
          <td class="sf-stack__title">
            <span class="fw-semibold">{{ row.item_name_zh || row.item_name }}</span>
            <span v-if="row.item_name_zh" class="sf-name__en">{{ row.item_name }}</span>
          </td>
          <td data-label="地點">{{ locLabel(row.location) }}<span v-if="row.container" class="text-muted"> / {{ row.container }}</span></td>
          <td class="text-end" data-label="數量">{{ row.delta > 0 ? '+' : '' }}{{ row.delta }}</td>
          <td class="text-muted sf-wrap pe-3" data-label="備註">{{ row.note || '—' }}</td>
        </tr>
      </tbody>
    </table>
    </div>
    </div>
    </div>
    </SfState>
  </div>

  <!-- ══════════ 倉庫 › 物品庫存 ══════════ -->
  <!-- 有展開工具時隱藏列表（工具一次只開一個，見 exclusiveDrawers） -->
  <div v-show="!isGuest && activePane === 'warehouse' && !warehouseDrawerOpen" role="tabpanel"
       id="panel-warehouse" :aria-labelledby="'tab-warehouse'">
    <SfState :skeleton="6" :loading="loadingInventory" :empty="!filteredInventory.length"
      :empty-text="myInventory.length ? '沒有符合篩選條件的物品。' : '目前沒有登記任何物品。'">
    <SortSelect v-if="isPhone" class="mb-2" :sort="inventorySort" :options="INVENTORY_SORT_OPTIONS" />
    <div class="card scifi-card">
    <div class="card-body p-0">
    <div style="overflow-x: auto">
    <!-- sf-stack：手機上每一列變成一張卡片（td 的 data-label 是卡片裡的欄位名稱） -->
    <table class="table table-hover align-middle mb-0 sf-stack">
      <thead class="table-light">
        <tr>
          <SortTh :sort="inventorySort" field="item" class="ps-3">物品</SortTh>
          <SortTh :sort="inventorySort" field="location">地點</SortTh>
          <SortTh :sort="inventorySort" field="quantity" class="text-end">數量</SortTh>
          <th class="pe-3"></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in inventorySort.sorted.value" :key="row.item_id + row.location + (row.container || '')">
          <td class="ps-3 sf-stack__title">
            <span class="fw-semibold">{{ row.item_name_zh || row.item_name }}</span>
            <span v-if="row.item_name_zh" class="sf-name__en">{{ row.item_name }}</span>
            <div v-if="stockFilter.dismantle.length" class="small text-muted">
              拆解回收：{{ dismantleHits(dismantleMap[row.item_id], stockFilter.dismantle).join('、') || '—' }}
            </div>
          </td>
          <td data-label="地點">{{ locLabel(row.location) }}<span v-if="row.container" class="text-muted"> / {{ row.container }}</span></td>
          <td class="text-end" data-label="數量">{{ row.quantity }}</td>
          <td class="text-end pe-3 sf-stack__actions">
            <button type="button" class="btn btn-sm btn-info" @click="stockWizardRef?.openAdjust(row)">異動</button>
          </td>
        </tr>
      </tbody>
    </table>
    </div>
    </div>
    </div>
    </SfState>
  </div>
</template>

<script setup>
import { inject } from 'vue'
import InventoryFilterBar from '@/components/InventoryFilterBar.vue'
import SortTh from '@/components/SortTh.vue'
import SfState from '@/components/SfState.vue'
import SortSelect from '@/components/SortSelect.vue'


const {
  refreshWarehouse, warehouseFilterRows, warehouseFilterCounts, stockFilter, loadingHistory, filteredHistory,
  history, historySort, loadingInventory, filteredInventory, myInventory, inventorySort, dismantleMap,
} = inject('myInventory')
const {
  dismantleOptions,
} = inject('myBlueprints')
const {
  stockWizardRef, historyOpen, isGuest, activePane, locations, locLabel, itemTypeTreeOpts, formatTs, isPhone,
  INVENTORY_SORT_OPTIONS, dismantleHits, warehouseDrawerOpen,
} = inject('myPlayerPage')
</script>

<style scoped>
/* 庫存紀錄在手機卡片裡：物品名稱當標題排最前面 */
.history-stack :deep(td.sf-stack__title) { order: -1; }
</style>
