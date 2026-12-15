<!--
  後台「艦船 › 玩家擁有艦船」：玩家在玩家頁登記的船／載具（fleet），每筆登記一列，唯讀。
  後端 GET /item/fleet（src/models/fleet.py 的 Fleet.admin_list）分頁／篩選／排序；
  已刪除的登記與已刪除的玩家不列，不顯示玩家自己寫的備註。
  第一次切到這個分頁才載入（active prop）。
  搜尋條件、排序、頁碼記在網址（fo_q、fo_player、fo_s／fo_d、fo_p），重新整理或貼連結給其他管理員是同一個畫面
  （共用 composables/useAdminUrlState.js；寫的是「上次查詢用的條件」，打字中還沒查的不寫）。
-->
<template>
  <div>
    <!-- 搜尋卡：條件照列表欄位排（見 components/AdminSearchCard.vue）；打字停 300ms 就查 -->
    <AdminSearchCard :active="hasActiveFilters" :copy-link="foUrl.flushNow" @clear="resetFilters">
      <AdminSearchField label="船艦（英文／中文）" for-id="fleet-q" col="col-12 col-md-6 col-xl-3">
        <input id="fleet-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="輸入船名">
      </AdminSearchField>
      <AdminSearchField label="玩家" for-id="fleet-player" col="col-12 col-md-6 col-xl-3">
        <input id="fleet-player" v-model="player" type="search" class="form-control form-control-sm" placeholder="輸入遊戲ID或暱稱">
      </AdminSearchField>
    </AdminSearchCard>

    <div class="card shadow-sm border-0">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr>
                <SortTh :sort="sort" field="name" class="ps-3">船艦</SortTh>
                <SortTh :sort="sort" field="player">玩家</SortTh>
                <SortTh :sort="sort" field="quantity" class="text-end">數量</SortTh>
                <SortTh :sort="sort" field="manufacturer">製造商</SortTh>
                <SortTh :sort="sort" field="role">角色</SortTh>
                <SortTh :sort="sort" field="size" class="text-end">尺寸</SortTh>
                <th>配件網址</th>
                <SortTh :sort="sort" field="updated" class="pe-3">更新時間</SortTh>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="8" :loading="loading" :error="loadFailed ? '讀取玩家艦船失敗。' : ''"
                :empty="!rows.length" :empty-text="hasActiveFilters ? '沒有符合篩選條件的登記。' : '還沒有玩家登記船艦'"
                @retry="reload(offset)">
              <tr v-for="r in rows" :key="r._id">
                <td class="ps-3">
                  <span class="fw-semibold">{{ r.name }}</span>
                  <span v-if="r.vehicle?.name_zh" class="ms-1">（{{ r.vehicle.name_zh }}）</span>
                  <span v-if="r.vehicle?.system_note" class="badge bg-info text-dark ms-1" title="系統說明：同名變體的區別">{{ r.vehicle.system_note }}</span>
                  <span v-if="r.vehicle && r.vehicle.is_current === false" class="badge text-bg-secondary ms-1">已下架</span>
                  <span v-if="!r.vehicle" class="badge text-bg-warning ms-1">主檔查不到</span>
                </td>
                <td>
                  <RouterLink v-if="r.player?._id" :to="adminPath(`/players/${r.player._id}`)">{{ playerLabel(r.player) }}</RouterLink>
                  <span v-else class="text-muted">—</span>
                </td>
                <td class="text-end">{{ r.quantity ?? '—' }}</td>
                <td>{{ manufacturerLabel(r.vehicle?.manufacturer_name, r.vehicle?.manufacturer_code) }}</td>
                <td>{{ r.vehicle?.role_zh ? `${r.vehicle.role_zh}（${r.vehicle.role}）` : (r.vehicle?.role || '—') }}</td>
                <td class="text-end">{{ r.vehicle?.size_class ?? '—' }}</td>
                <td>
                  <VehicleLoadoutLinks v-if="r.loadout_links?.length" :links="r.loadout_links" />
                  <span v-else class="text-muted">—</span>
                </td>
                <td class="pe-3 text-nowrap text-muted">{{ fmtTime(r.updated_at || r.created_at) }}</td>
              </tr>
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
import { manufacturerLabel } from '@/utils/vehicle'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { vehicleApi } from '@/api'
import SortTh from '@/components/SortTh.vue'
import SfPager from '@/components/SfPager.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import { useTableSort } from '@/composables/useTableSort'
import { adminPath } from '@/router'
import { useAdminUrlState } from '@/composables/useAdminUrlState'
import { urlStr } from '@/composables/useUrlSync'
import VehicleLoadoutLinks from '@/components/VehicleLoadoutLinks.vue'
import { dateTime } from '@/utils/format'

const props = defineProps({ active: { type: Boolean, default: false } })

const limit = 50
const rows = ref([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const loadFailed = ref(false)
const loaded = ref(false)

const query = ref('')
const player = ref('')
const hasActiveFilters = computed(() => !!query.value.trim() || !!player.value.trim())
// 上次查詢用的條件（打字停 300ms 才查；跟上次一樣就不重查）
let loadedKey = ''
const filterKey = () => `${query.value.trim()}\u0000${player.value.trim()}`
// 點表頭排序（後端 Fleet.admin_list 的 sort／sort_dir）
const sort = useTableSort(null, { onChange: () => reload(0) })

// ── 網址（fo_ 前綴，避開艦船頁本身的 tab）：開場讀一次，每次查詢後寫回（只在分頁顯示中時寫）──
const SORT_FIELDS = ['name', 'player', 'quantity', 'manufacturer', 'role', 'size', 'updated']
let startOffset = 0
// 上次查詢用的條件與頁碼（網址寫這一份，跟列表顯示的一致）
const committed = ref({ q: '', player: '', offset: 0 })
const foUrl = useAdminUrlState('fo_', {
  active: () => props.active,
  read: q => {
    query.value = urlStr(q.q)
    player.value = urlStr(q.player)
    if (SORT_FIELDS.includes(urlStr(q.s))) {
      sort.sortKey.value = urlStr(q.s)
      sort.sortDir.value = urlStr(q.d) === 'desc' ? 'desc' : 'asc'
    }
    const page = parseInt(urlStr(q.p), 10)
    startOffset = page > 1 ? (page - 1) * limit : 0
  },
  write: () => ({
    q: committed.value.q,
    player: committed.value.player,
    s: sort.sortKey.value || '',
    d: sort.sortKey.value && sort.sortDir.value === 'desc' ? 'desc' : '',
    p: committed.value.offset > 0 ? Math.floor(committed.value.offset / limit) + 1 : '',
  }),
})

async function reload(newOffset = 0) {
  offset.value = newOffset
  loading.value = true
  loadFailed.value = false
  loadedKey = filterKey()
  committed.value = { q: query.value.trim(), player: player.value.trim(), offset: newOffset }
  const res = await vehicleApi.playerFleet({
    q: query.value.trim(), player: player.value.trim(), ...sort.params.value, limit, offset: newOffset,
  })
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (body?.success) {
    rows.value = body.data || []
    total.value = body.total || 0
  } else {
    rows.value = []
    total.value = 0
    loadFailed.value = true
  }
  loaded.value = true
  loading.value = false
}

function resetFilters() {
  query.value = ''
  player.value = ''
  reload(0)
}

function playerLabel(p) {
  const name = p.nickname || p.player_name
  return name && name !== p.star_citizen_id ? `${name}（${p.star_citizen_id}）` : (p.star_citizen_id || '—')
}

const fmtTime = v => dateTime(v, { empty: '—' })

let queryTimer = null
watch([query, player], () => {
  clearTimeout(queryTimer)
  queryTimer = setTimeout(() => { if (loaded.value && filterKey() !== loadedKey) reload(0) }, 300)
})
onBeforeUnmount(() => clearTimeout(queryTimer))

watch(() => props.active, (on) => {
  if (on && !loaded.value) { const o = startOffset; startOffset = 0; reload(o) }
}, { immediate: true })
</script>
