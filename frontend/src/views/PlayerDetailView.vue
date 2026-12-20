<!--
  玩家詳細頁（規格書第 4.2 節）。

  這一頁原本接的是 `/loot/*` —— 那個後端從來沒有實作過（app/ 下沒有 loot
  藍圖），所以「玩家取得紀錄」永遠是空表格、上面四個統計方塊有三個永遠是 0，
  而且因為錯誤被當成空狀態渲染，看起來像「這個玩家還沒有東西」而不是壞掉。

  現在改接實際存在的兩支 API：
    - GET /inventory/?owner_type=player&player=<遊戲ID>  → 他的個人庫存
    - GET /blueprint/?player_id=<玩家_id>                 → 他登記的藍圖
  個人庫存是用 star_citizen_id（RSI handle）對應的，不是玩家文件的 _id。
-->
<template>
  <div v-if="player">
    <RouterLink :to="backTo" class="btn btn-sm btn-outline-secondary mb-3">
      <i class="bi bi-arrow-left me-1"></i>返回玩家列表
    </RouterLink>

    <div class="card shadow-sm border-0 mb-4">
      <div class="card-body">
        <h5 class="fw-bold mb-3">
          <i class="bi bi-person-badge me-2 text-primary"></i>{{ player.player_name }}
          <span v-if="player.deleted_at" class="badge bg-secondary ms-1">已移除</span>
        </h5>
        <div class="row small">
          <div class="col-sm-4 mb-2"><span class="text-muted">Star Citizen ID</span><div class="fw-semibold">{{ player.star_citizen_id }}</div></div>
          <div class="col-sm-4 mb-2"><span class="text-muted">Discord</span><div class="fw-semibold">{{ player.discord_name || '—' }}</div></div>
          <div class="col-sm-4 mb-2"><span class="text-muted">加入日期</span><div class="fw-semibold">{{ fmtDate(player.created_at) }}</div></div>
        </div>
        <div v-if="player.notes" class="mt-2 small text-muted">備註：{{ player.notes }}</div>
      </div>
    </div>

    <div class="row mb-4 g-3">
      <div class="col-6 col-md-4" v-for="stat in stats" :key="stat.label">
        <div class="card shadow-sm border-0 text-center py-3">
          <div class="fs-4">{{ stat.icon }}</div>
          <div class="fw-bold fs-5">{{ stat.count }}</div>
          <div class="small text-muted">{{ stat.label }}</div>
          <div v-if="stat.to && stat.count" class="mt-2">
            <RouterLink :to="stat.to" class="btn btn-sm btn-outline-primary" :aria-label="`查看 ${player.player_name} 的${stat.label}清單`">
              <i class="bi bi-list-ul me-1"></i>查看清單
            </RouterLink>
          </div>
        </div>
      </div>
    </div>

    <h6 class="fw-bold mb-3">
      <i class="bi bi-box-seam me-2 text-secondary"></i>個人庫存
      <span v-if="stockTotal > stock.length" class="small text-muted fw-normal">
        （顯示前 {{ stock.length }} 筆，共 {{ stockTotal }} 筆）
      </span>
    </h6>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0">
            <thead class="table-light">
              <tr>
                <SortTh :sort="stockSort" field="item" class="ps-3">物品</SortTh>
                <SortTh :sort="stockSort" field="location">位置</SortTh>
                <SortTh :sort="stockSort" field="quantity" class="text-end">數量</SortTh>
                <SortTh :sort="stockSort" field="total_scu" class="text-end pe-3">體積 (SCU)</SortTh>
              </tr>
            </thead>
            <tbody>
              <!-- 錯誤要跟空狀態分開顯示：後端壞掉被渲染成「尚無資料」是最容易
                   誤判的失敗模式，這一頁先前就是這樣（見檔頭說明）。 -->
              <SfStateRow :colspan="4" :loading="loadingStock" :error="stockError" :empty="!stock.length"
                empty-text="這位玩家目前沒有登記任何庫存" @retry="player && loadStock(player.star_citizen_id)">
                <tr v-for="row in stockSort.sorted.value" :key="`${row.item_id}-${row.location}-${row.container}`">
                  <td class="ps-3 fw-semibold">
                    {{ row.item_name_zh || row.item_name }}
                    <span v-if="row.item_name_zh" class="small text-muted">{{ row.item_name }}</span>
                    <i v-if="row.item_retired" class="bi bi-exclamation-triangle text-warning ms-1"
                      title="這個物品已從遊戲主檔移除（舊 patch）"></i>
                  </td>
                  <td class="small">
                    {{ row.location || '—' }}
                    <span v-if="row.container" class="text-muted">／{{ row.container }}</span>
                  </td>
                  <td class="text-end">{{ row.quantity }}</td>
                  <td class="text-end pe-3 text-muted small">{{ row.total_scu ?? '—' }}</td>
                </tr>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>

  <div v-else-if="notFound" class="text-center text-muted py-5">
    <p class="mb-2">找不到這位玩家（可能已被移除）。</p>
    <RouterLink :to="backTo" class="btn btn-sm btn-outline-secondary">返回玩家列表</RouterLink>
  </div>

  <div v-else class="text-center text-muted py-5">
    <span class="spinner-border spinner-border-sm me-2"></span>載入玩家資料中...
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { usePlayerStore } from '@/stores/player'
import { inventoryApi, blueprintApi, vehicleApi } from '@/api'
import { usd } from '@/utils/format'
import SortTh from '@/components/SortTh.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import { useTableSort } from '@/composables/useTableSort'
import { adminPath } from '@/router'
import { useBackTo } from '@/composables/useBackTo'

const route = useRoute()
const store = usePlayerStore()
// 從玩家列表點進來時，「返回玩家列表」回到原本的條件／排序（pl_*）
const backTo = useBackTo(adminPath('/players'))

const stock          = ref([])
const stockSort = useTableSort(stock, { accessors: {
  item: r => r.item_name_zh || r.item_name, location: r => `${r.location || ''} ${r.container || ''}`,
} })
const stockTotal     = ref(0)
const stockScu       = ref(0)
const loadingStock   = ref(false)
const stockError     = ref('')
const blueprintCount = ref(0)
const notFound       = ref(false)

const player = computed(() => store.byId(route.params.id))

const stats = computed(() => [
  // 藍圖列表的「玩家擁有藍圖」分頁只帶這位玩家（網址 bp_player，見 BlueprintListView.vue）
  { icon: '📘', label: '藍圖',     count: blueprintCount.value,
    to: { path: adminPath('/blueprints'), query: { tab: 'owned', bp_player: route.params.id } } },
  // 庫存列表的個人庫只帶這位玩家（網址 iv_owner／iv_player，見 InventoryListView.vue；個人庫用遊戲 ID 對應）
  { icon: '📦', label: '庫存品項', count: stockTotal.value,
    to: player.value?.star_citizen_id
      ? { path: adminPath('/inventory'), query: { iv_owner: 'player', iv_player: player.value.star_citizen_id } }
      : null },
  { icon: '⚖️', label: '總體積 (SCU)', count: stockScu.value },
  // 艦隊：登記的艘數＋官網價合計（vehicle_master.msrp × 數量，跟玩家頁「我的艦隊」的官網價同一個算法）；
  // 「查看清單」連到艦船頁「玩家擁有艦船」只帶這位玩家（網址 fo_player，見 FleetOwnersBrowser.vue）
  { icon: '🚀', label: '艦隊（艘）', count: fleetShips.value,
    to: player.value?.star_citizen_id
      ? { path: adminPath('/vehicles'), query: { tab: 'owned', fo_player: player.value.star_citizen_id } }
      : null },
  { icon: '💵', label: fleetUsdMissing.value ? `艦隊官網價（${fleetUsdMissing.value} 款無官網價）` : '艦隊官網價',
    count: usd(fleetUsd.value) },
])

function fmtDate(d) { return d ? new Date(d).toLocaleDateString('zh-TW') : '—' }

async function loadStock(scid) {
  loadingStock.value = true
  stockError.value = ''
  // limit 100：這一頁是「概觀」，要細查有專門的庫存頁可以篩選
  const res = await inventoryApi.list({ owner_type: 'player', player: scid, limit: 100 })
  const data = res ? await res.json().catch(() => null) : null
  if (data?.success) {
    stock.value      = data.data || []
    stockTotal.value = data.total ?? stock.value.length
    stockScu.value   = data.summary?.total_scu ?? 0
  } else {
    stockError.value = data?.message || '讀取庫存失敗，請稍後再試'
  }
  loadingStock.value = false
}

// 艦隊（GET /item/fleet?player=：部分比對，所以再用玩家 _id 過濾，只算這一位；200 款一頁就夠）
const fleetShips      = ref(0)
const fleetUsd        = ref(0)
const fleetUsdMissing = ref(0)
async function loadFleet(scid) {
  const res = await vehicleApi.playerFleet({ player: scid, limit: 200 })
  const data = res ? await res.json().catch(() => null) : null
  if (!data?.success) return
  const mine = (data.data || []).filter(r => r.player?._id === route.params.id)
  let ships = 0, total = 0, missing = 0
  for (const r of mine) {
    const qty = Number(r.quantity) || 1
    const price = Number(r.vehicle?.msrp)
    ships += qty
    if (price > 0) total += price * qty
    else missing += 1
  }
  fleetShips.value = ships
  fleetUsd.value = total
  fleetUsdMissing.value = missing
}

async function loadBlueprintCount() {
  // limit: 1 —— 這裡只需要總數，不需要真的把整份清單載回來。
  // 用 data.total（後端真的做 count_documents 算出來的數字）而不是
  // (data.data || []).length：藍圖登記管理列表加上分頁之後，data 陣列
  // 本身會被 limit 截斷，只看陣列長度在玩家藍圖超過一頁時會顯示錯的總數。
  const res = await blueprintApi.list({ player_id: route.params.id, limit: 1 })
  const data = res ? await res.json().catch(() => null) : null
  if (data?.success) blueprintCount.value = data.total ?? (data.data || []).length
}

onMounted(async () => {
  if (!store.players.length) await store.load()
  // 已移除的玩家也要看得到（後台可能正在確認要不要還原）
  if (!store.byId(route.params.id) && !store.includeDeleted) await store.load(true)

  const current = store.byId(route.params.id)
  if (!current) { notFound.value = true; return }

  await Promise.all([loadStock(current.star_citizen_id), loadBlueprintCount(), loadFleet(current.star_citizen_id)])
})
</script>
