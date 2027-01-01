<!--
  艦長室 › 關注：自己關注的任務、藍圖（GET /player/follows，src/models/follow.py）。
  關注是在任務、藍圖上的「關注」按鈕（components/FollowButton.vue，狀態見 utils/myFollows.js）。
  點名稱開詳細視窗（任務 MissionModal、藍圖 BlueprintDetailModal）；上方的名稱、種類在前端篩。
  第一次切進來才載；在別頁關注／取消後，下次切進來重新載。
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
        </div>
      </div>
    </div>

    <SfState :loading="loading && !rows.length" :skeleton="4" :error="error" :empty="loaded && !shown.length"
      :empty-text="rows.length ? '沒有符合篩選條件的項目。' : '還沒有關注的任務或藍圖。'" @retry="load">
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
                <td data-label="類型">{{ typeText(row) || '—' }}</td>
                <td data-label="內容">{{ infoText(row) || '—' }}</td>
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
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import BlueprintDetailModal from '@/components/BlueprintDetailModal.vue'
import BlueprintRegisterButton from '@/components/BlueprintRegisterButton.vue'
import FollowButton from '@/components/FollowButton.vue'
import MissionModal from '@/components/MissionModal.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfState from '@/components/SfState.vue'
import { blueprintTypeLabel } from '@/utils/blueprintOutputType'
import { eventText } from '@/utils/blueprintUnlock'
import { getJson } from '@/utils/getJson'
import { cooldownLabel, factionLabel, missionFlags, missionSystemLabel, missionTypeLabel, rewardLabel } from '@/utils/mission'
import { missionPool, registeredInPool } from '@/utils/missionBlueprints'
import { follows } from '@/utils/myFollows'
import { loadTranslations } from '@/utils/translations'

const props = defineProps({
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
const ladders = ref({})
const missionRef = ref(null)
const blueprintRef = ref(null)
let stale = false

const kindOptions = computed(() => [{ value: 'mission', label: '任務' }, { value: 'blueprint', label: '藍圖' }]
  .map(o => ({ ...o, count: rows.value.filter(r => r.kind === o.value).length })))
const shown = computed(() => {
  const q = query.value.trim().toLowerCase()
  return rows.value.filter(r => (!kind.value || r.kind === kind.value)
    && (!q || [r.name, r.name_zh].some(t => (t || '').toLowerCase().includes(q))))
})
const registered = computed(() => new Set(props.registeredUuids))

function typeText({ kind: k, data }) {
  if (!data) return ''
  if (k === 'mission') return data.reward_scope ? missionTypeLabel(data.reward_scope) : ''
  return data.output_type ? blueprintTypeLabel(data.output_type) : data.output_type_label
}
/** 任務：勢力、星系、報酬、冷卻、藍圖登記幾張；藍圖：解鎖任務數、活動獎勵 */
function infoText({ kind: k, data }) {
  if (!data) return ''
  if (k === 'blueprint') return [data.mission_count ? `解鎖任務 ${data.mission_count} 個` : '', eventText(data)].filter(Boolean).join(' · ')
  const pool = missionPool(data).length
  return [
    data.faction_name || data.mission_giver ? factionLabel(data) : '',
    (data.star_systems || []).map(missionSystemLabel).join('、'),
    `報酬 ${rewardLabel(data)}`,
    cooldownLabel(data) ? `冷卻 ${cooldownLabel(data)}` : '',
    pool ? `藍圖已登記 ${registeredInPool(data, registered.value)} / ${pool}` : '',
  ].filter(Boolean).join(' · ')
}

function openDetail(row) {
  if (row.kind === 'mission') missionRef.value?.open(row.ref_id)
  else blueprintRef.value?.open({ uuid: row.ref_id, name: row.name, name_zh: row.name_zh, output_type: row.data?.output_type })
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
  const missions = rows.value.filter(r => r.kind === 'mission' && r.data).map(r => r.data)
  loadTranslations('mission_type', missions.map(m => m.reward_scope))
  loadTranslations('location', missions.flatMap(m => m.star_systems || []))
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
