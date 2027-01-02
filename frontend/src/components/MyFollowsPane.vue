<!--
  艦長室 › 關注：自己關注的任務、藍圖、勢力、維克洛交易、礦物、商品（GET /player/follows，src/models/follow.py）。
  關注是各頁的「關注」按鈕（components/FollowButton.vue，狀態見 utils/myFollows.js）。
  每一種的類型、內容怎麼寫在 utils/followKinds.js；「詳細」開對應的視窗（都是資料庫各頁現成的元件）。
  名稱、種類、類型在前端篩。第一次切進來才載；在別頁關注／取消後，下次切進來重新載。
-->
<template>
  <div v-show="visible" role="tabpanel" id="panel-my-follows" aria-labelledby="subtab-my-follows">
    <div class="sf-toolbar">
      <button type="button" class="btn btn-sm btn-primary" :disabled="loading" aria-label="重新整理" @click="load">
        <i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新整理</span>
      </button>
    </div>

    <div v-if="rows.length" class="card scifi-card sf-search mb-3">
      <div class="card-body py-3">
        <div class="row g-2 g-md-3 align-items-start">
          <div class="col-12 col-md-6 col-lg-4">
            <label class="form-label small mb-1" for="fl-q">名稱</label>
            <input id="fl-q" v-model="query" type="search" class="form-control form-control-sm" placeholder="搜尋名稱（中英文皆可）" autocomplete="off">
          </div>
          <div class="col-12 col-md-6 col-lg-auto">
            <span class="form-label small mb-1 d-block">種類</span>
            <SfChoice id="fl-kind" v-model="kind" :options="kindOptions" label="種類" />
          </div>
          <div v-if="typeOptions.length" class="col-12 col-md-6 col-lg-3">
            <label class="form-label small mb-1" for="fl-type">類型</label>
            <MultiSelectFilter id="fl-type" v-model="types" :options="typeOptions" label="類型" placeholder="全部" block searchable />
          </div>
        </div>
      </div>
    </div>

    <SfState :loading="loading && !rows.length" :skeleton="4" :error="error" :empty="loaded && !shown.length"
      :empty-text="rows.length ? '沒有符合篩選條件的項目。' : '還沒有關注的項目。'" @retry="load">
      <div class="card scifi-card">
        <div class="card-body p-0">
          <table class="table table-hover align-middle mb-0 sf-stack">
            <thead class="table-light">
              <tr><th class="ps-3">名稱</th><th>種類</th><th>類型</th><th>內容</th><th class="pe-3"></th></tr>
            </thead>
            <tbody>
              <tr v-for="row in shown" :key="row._id">
                <td class="ps-3 sf-stack__title">
                  <span class="sf-name">
                    <span class="fw-semibold">{{ row.name_zh || row.name }}</span>
                    <span v-if="row.missing" class="sf-tree-chip ms-1">已下架</span>
                    <span v-for="f in row.kind === 'mission' && row.data ? missionFlags(row.data) : []" :key="f.label"
                      class="sf-chip sf-chip--warn ms-1" :title="f.title">{{ f.label }}</span>
                    <span v-if="row.name_zh" class="sf-name__en">{{ row.name }}</span>
                  </span>
                </td>
                <td data-label="種類"><span class="sf-chip mb-0">{{ row.kind_label }}</span></td>
                <td data-label="類型">{{ followTypes(row).map(t => t.label).join('、') || '—' }}</td>
                <td data-label="內容">{{ followInfo(row, { registered }) || '—' }}</td>
                <td class="text-end pe-3 sf-stack__actions">
                  <div class="d-inline-flex flex-wrap justify-content-end gap-1">
                    <BlueprintRegisterButton v-if="row.kind === 'blueprint' && row.data" :uuid="row.ref_id" :name="row.name_zh || row.name"
                      :default-available="!!row.data.is_available_by_default" @registered="$emit('registered')" />
                    <button v-if="!row.missing" type="button" class="btn btn-sm btn-info text-nowrap" aria-haspopup="dialog"
                      :aria-label="`${row.name_zh || row.name} 詳細`" @click="openDetail(row)"><i class="bi bi-info-circle me-1"></i>詳細</button>
                    <FollowButton :kind="row.kind" :ref-id="row.ref_id" :name="row.name_zh || row.name" />
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </SfState>

    <MissionModal ref="missionRef" :registered-uuids="registeredUuids" :ladders="ladders" :fetcher="playerAuth.playerFetch"
      @registered="$emit('registered')" />
    <BlueprintDetailModal ref="blueprintRef" :fetcher="playerAuth.playerFetch" />
    <!-- 其他種類共用一個視窗，內容是資料庫各頁現成的元件 -->
    <SfModal id="fl-detail" v-model:open="detailOpen" :title="detail ? detail.name_zh || detail.name : '詳細'" width="1100px">
      <template v-if="detail && detailOpen">
        <FactionReputation v-if="detail.kind === 'faction'" :key="detail._id" :faction-id="detail.ref_id" :fetcher="playerAuth.playerFetch"
          :registered-uuids="registeredUuids" @registered="$emit('registered')" />
        <WikeloTradePanel v-else-if="detail.kind === 'wikelo'" :key="detail._id" :trade="detail.data" :fetcher="playerAuth.playerFetch" :inventory="inventory" />
        <MineralDatabase v-else-if="detail.kind === 'mineral'" :key="detail._id" :focus="detail.name" :fetcher="playerAuth.playerFetch" card-class="card scifi-card" />
        <MineralPricePanel v-else :key="detail._id" :market="market" :fetcher="playerAuth.playerFetch" :name="detail.name_zh || detail.name"
          :group="{ resource_key: `c:${detail.ref_id}`, resource_name: detail.name, uex: { ...detail.data, label: detail.name_zh || detail.name } }" />
      </template>
    </SfModal>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, inject, onBeforeUnmount, ref, watch } from 'vue'
import BlueprintDetailModal from '@/components/BlueprintDetailModal.vue'
import BlueprintRegisterButton from '@/components/BlueprintRegisterButton.vue'
import FollowButton from '@/components/FollowButton.vue'
import MissionModal from '@/components/MissionModal.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfModal from '@/components/SfModal.vue'
import SfState from '@/components/SfState.vue'
import { useMineralMarket } from '@/composables/useMineralMarket'
import { FOLLOW_KINDS, followInfo, followTypes, loadFollowZh } from '@/utils/followKinds'
import { getJson } from '@/utils/getJson'
import { missionFlags } from '@/utils/mission'
import { follows } from '@/utils/myFollows'
import { filterByName } from '@/utils/nameSearch'

const FactionReputation = defineAsyncComponent(() => import('@/components/FactionReputation.vue'))
const MineralDatabase = defineAsyncComponent(() => import('@/components/MineralDatabase.vue'))
const MineralPricePanel = defineAsyncComponent(() => import('@/components/MineralPricePanel.vue'))
const WikeloTradePanel = defineAsyncComponent(() => import('@/components/WikeloTradePanel.vue'))

const props = defineProps({
  /** 我的倉庫 [{ item_id, quantity }]：維克洛交易比對「我有」 */
  inventory: { type: Array, default: null },
  /** 我的藍圖的 blueprint_uuid */
  registeredUuids: { type: Array, default: () => [] },
})
defineEmits(['registered'])

const { activePane, isGuest, playerAuth } = inject('myPlayerPage')
const visible = computed(() => !isGuest.value && activePane.value === 'follows')

const rows = ref([])
const loading = ref(false)
const loaded = ref(false)
const error = ref('')
const query = ref('')
const kind = ref('')
const types = ref([])
const ladders = ref({})
const missionRef = ref(null)
const blueprintRef = ref(null)
const detail = ref(null)
const detailOpen = ref(false)
const market = useMineralMarket(playerAuth.playerFetch)
let stale = false

const kindOptions = computed(() => Object.entries(FOLLOW_KINDS)
  .map(([value, { label }]) => ({ value, label, count: rows.value.filter(r => r.kind === value).length })))
const ofKind = computed(() => rows.value.filter(r => !kind.value || r.kind === kind.value))
// 類型的選項：目前種類裡實際有的（不同種類的同名類型算同一個）
const typeOptions = computed(() => [...new Map(ofKind.value.flatMap(followTypes).map(t => [t.label, t.label])).keys()]
  .sort((a, b) => a.localeCompare(b, 'zh-Hant')).map(label => ({ value: label, label })))
// 換種類時，沒有的類型拿掉
watch(kind, () => { types.value = types.value.filter(t => typeOptions.value.some(o => o.value === t)) })
const shown = computed(() => filterByName(ofKind.value.filter(r => !types.value.length || followTypes(r).some(t => types.value.includes(t.label))),
  query.value, r => [r.name, r.name_zh]).rows)
const registered = computed(() => new Set(props.registeredUuids))

function openDetail(row) {
  if (row.kind === 'mission') missionRef.value?.open(row.ref_id)
  else if (row.kind === 'blueprint') blueprintRef.value?.open({ uuid: row.ref_id, name: row.name, name_zh: row.name_zh, output_type: row.data?.output_type })
  else {
    detail.value = row
    detailOpen.value = true
  }
}

async function load() {
  loading.value = true
  error.value = ''
  const res = await getJson(playerAuth.playerFetch, '/player/follows', undefined, '讀取失敗')
  loading.value = false
  if (!res.ok) { error.value = res.message; return }
  rows.value = res.data || []
  follows.setRows(rows.value)
  loaded.value = true
  stale = false
  loadFollowZh(rows.value)
}

watch(visible, (v) => {
  if (!v) return
  if (!loaded.value) {
    getJson(playerAuth.playerFetch, '/mission/factions/ladders').then(r => { if (r.ok) ladders.value = r.data || {} })
  }
  if (!loaded.value || stale) load()
}, { immediate: true })
// 取消關注的直接從列表拿掉；新關注的：正在看（詳細視窗裡）就馬上重載，在別頁就下次切進來再載
onBeforeUnmount(follows.onChanged((added) => {
  if (!added) rows.value = rows.value.filter(r => follows.entryId(r.kind, r.ref_id))
  else if (visible.value) load()
  else stale = true
}))
</script>
