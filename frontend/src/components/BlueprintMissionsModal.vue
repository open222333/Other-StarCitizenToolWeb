<!--
  玩家頁：點藍圖名稱彈出「解鎖任務」（哪些任務會給這張藍圖、機率多少）。

  資料來自本地任務資料庫（GET /mission/for-blueprint/<uuid>，見 app/mission/view.py），
  取資料走 `fetcher` prop（玩家頁傳 playerFetch），不直接碰 api/index.js。
  掛在 MyPlayerView 的 .scifi-page 裡，沿用玩家頁的深色主題 token。

  用法：<BlueprintMissionsModal ref="m" :fetcher="..." /> → m.value.open({ uuid, name, name_zh, output_type })
  藍圖名稱要不要做成可以點，看後端給的 mission_count（> 0 才有任務可看）。
  登入時：標題旁有這張藍圖的「登記」按鈕，每個任務的獎勵藍圖膠囊上未登記的也有「登記」（取得方式記「任務」）；
  已登記狀態全站共用一份（utils/myBlueprints.js、components/BlueprintRegisterButton.vue）。
-->
<template>
  <div v-if="visible" class="bpm-backdrop" @click.self="close" @keydown.esc="close">
    <div ref="dialogEl" class="bpm-dialog scifi-card" role="dialog" aria-modal="true"
      :aria-label="`${title} 解鎖任務`" tabindex="-1">
      <div class="bpm-head">
        <div class="min-w-0">
          <div class="fw-semibold text-truncate">{{ title }}</div>
          <div class="small text-muted text-truncate">{{ subtitle }}</div>
        </div>
        <div v-if="blueprint?.uuid" class="ms-auto">
          <BlueprintRegisterButton :uuid="blueprint.uuid" :name="title" :default-available="currentDefault" method="任務" />
        </div>
        <button type="button" class="btn btn-sm btn-secondary" aria-label="關閉" @click="close">
          <i class="bi bi-x-lg"></i>
        </button>
      </div>
      <div class="bpm-body">
        <div class="small text-muted mb-2">{{ heading }}</div>
        <SfState :loading="loading" :error="failed ? '讀取失敗。' : ''" :empty="!missions.length" empty-text="沒有任務資料。"
          @retry="fetchMissions">
        <div class="bpm-list" :class="{ 'bpm-list--multi': missions.length > 1 }">
        <div v-for="m in missions" :key="m._id" class="bpm-mission">
          <div class="d-flex justify-content-between flex-wrap gap-1">
            <div class="fw-semibold">
              {{ m.title_zh || m.title }}
              <span v-if="m.title_zh" class="small text-muted fw-normal ms-1">{{ m.title }}</span>
              <span v-for="f in missionFlags(m)" :key="f.label" class="sf-chip sf-chip--warn ms-1" :title="f.title">{{ f.label }}</span>
            </div>
            <!-- 上游列表沒給機率時（include=blueprints 的形狀）就不顯示 -->
            <div v-if="m.chance !== null && m.chance !== undefined" class="bpm-chance text-nowrap">
              機率 {{ fmtChance(m.chance) }}
              <span v-if="m.pool_size > 1" class="small text-muted fw-normal">（{{ m.pool_size }} 張抽一張）</span>
            </div>
          </div>
          <div class="mt-1">
            <span v-for="s in m.star_systems || []" :key="s" class="sf-chip">{{ systemLabel(s) }}</span>
            <span v-if="m.faction_name || m.mission_giver" class="sf-chip">{{ factionLabel(m) }}</span>
            <span v-if="m.reward_scope" class="sf-chip">{{ typeLabel(m.reward_scope) }}</span>
            <span v-if="m.shareable" class="sf-chip">可分享</span>
            <span v-if="m.once_only" class="sf-chip">只能接一次</span>
            <span v-if="m.illegal" class="sf-chip sf-chip--warn">違法</span>
          </div>
          <div v-if="infoLine(m)" class="small mt-2">{{ infoLine(m) }}</div>
          <!-- 這個任務會給的所有藍圖（所有獎勵池合起來）：玩家頁標出哪些已登記（含預設可用）、哪些還沒，例如 1 / 10 -->
          <div v-if="m.pool_blueprints?.length > 1 || (registered && m.pool_blueprints?.length)" class="mt-2">
            <div class="small text-muted mb-1">
              任務藍圖 {{ m.pool_blueprints.length }} 種<template v-if="registered"> · 已登記
                <span class="fw-semibold" :class="poolRegisteredCount(m) === m.pool_blueprints.length ? 'text-success' : 'bpm-count'">{{ poolRegisteredCount(m) }} / {{ m.pool_blueprints.length }}</span></template>
            </div>
            <span v-for="b in m.pool_blueprints" :key="b.uuid" class="sf-chip"
              :class="[registered ? (isRegistered(b) ? 'sf-chip--ok' : 'sf-chip--todo') : '', { 'bpm-current': b.uuid === blueprint?.uuid }]">
              <i v-if="registered" class="bi me-1" :class="isRegistered(b) ? 'bi-check-circle-fill' : 'bi-circle'"></i>{{ b.name_zh || b.name }}
              <span v-if="registered" class="sf-chip__state">{{ bpStateLabel(b, registered) }}</span>
              <BlueprintRegisterButton v-if="registered && !isRegistered(b)" chip :uuid="b.uuid" :name="b.name_zh || b.name" method="任務" />
            </span>
          </div>
          <details v-if="m.description_zh || m.description" class="mt-2">
            <summary class="small text-muted">任務說明</summary>
            <div class="small mt-1 text-muted bpm-desc">{{ m.description_zh || m.description }}</div>
          </details>
        </div>
        </div>
        </SfState>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'
import { blueprintTypeLabel } from '@/utils/blueprintOutputType'
import { cooldownLabel, factionLabel, fmtChance, missionFlags, missionSystemLabel, missionTypeLabel, reputationLabel, rewardLabel } from '@/utils/mission'
import { repFactions } from '@/utils/repLabel'
import { bpStateLabel, isBpRegistered, registeredInPool } from '@/utils/missionBlueprints'
import { loadTranslations } from '@/utils/translations'
import SfState from '@/components/SfState.vue'
import BlueprintRegisterButton from '@/components/BlueprintRegisterButton.vue'
import { usePlayerAuthStore } from '@/stores/playerAuth'
import { ensureMyBlueprints, myBlueprintUuids } from '@/utils/myBlueprints'

const props = defineProps({
  /** 帶身分的 fetch（玩家頁用 playerFetch），回傳 Response 或 null */
  fetcher: { type: Function, required: true },
  /** 玩家自己已登記的藍圖 uuid；有給才標出獎勵池裡的已登記／未登記（預設可用的視同已登記） */
  registeredUuids: { type: Array, default: null },
})

// 登入時一律用全站共用的已登記清單（在任何地方登記完這裡也跟著變）；沒登入但有給 registeredUuids 的照舊
const playerAuth = usePlayerAuthStore()
const registered = computed(() => (playerAuth.isLoggedIn ? myBlueprintUuids.value
  : props.registeredUuids ? new Set(props.registeredUuids) : null))
const isRegistered = b => isBpRegistered(b, registered.value)
const poolRegisteredCount = m => registeredInPool(m, registered.value)

const visible = ref(false)
const blueprint = ref(null)
const missions = ref([])
const loading = ref(false)
const failed = ref(false)
const dialogEl = ref(null)
let requestSeq = 0

const heading = ref('解鎖任務')
const title = computed(() => blueprint.value?.name_zh || blueprint.value?.name || '')
const subtitle = computed(() => {
  const bp = blueprint.value || {}
  if (bp.subtitle !== undefined) return bp.subtitle
  const parts = []
  if (bp.name_zh && bp.name) parts.push(bp.name)
  if (bp.output_type) parts.push(blueprintTypeLabel(bp.output_type))
  return parts.join(' · ')
})

/** 目前這張藍圖是不是預設可用：任務的獎勵池裡有它就看那筆的 is_available_by_default */
const currentDefault = computed(() => !!blueprint.value?.is_available_by_default
  || missions.value.some(m => (m.pool_blueprints || []).some(b => b.uuid === blueprint.value?.uuid && b.is_available_by_default)))

async function open(bp) {
  if (!bp?.uuid) return
  if (playerAuth.isLoggedIn) ensureMyBlueprints(playerAuth.playerFetch)
  heading.value = '解鎖任務'
  blueprint.value = bp
  visible.value = true
  await fetchMissions()
}

async function fetchMissions() {
  const bp = blueprint.value
  if (!bp?.uuid) return
  missions.value = []
  failed.value = false
  loading.value = true
  const seq = ++requestSeq
  await nextTick()
  dialogEl.value?.focus()
  const res = await props.fetcher(`/mission/for-blueprint/${encodeURIComponent(bp.uuid)}`)
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (seq !== requestSeq) return   // 載入途中已經關掉或換了別張
  if (body?.success) {
    missions.value = body.data || []
    // 星系、類型的中文從翻譯資料庫查（同 MissionDetail），查不到顯示英文
    loadTranslations('location', missions.value.flatMap(m => m.star_systems || []))
    loadTranslations('mission_type', missions.value.map(m => m.reward_scope).filter(Boolean))
    loadTranslations('faction', repFactions(missions.value))
  } else failed.value = true
  loading.value = false
}

/** 直接顯示已經查好的任務（例如礦物「用在哪些任務」）：{ title, subtitle, heading, missions } */
async function showMissions({ title: t = '', subtitle: sub = '', heading: h = '相關任務', missions: rows = [] } = {}) {
  requestSeq++
  heading.value = h
  blueprint.value = { name: t, subtitle: sub }
  missions.value = rows
  failed.value = false
  loading.value = false
  visible.value = true
  loadTranslations('location', rows.flatMap(m => m.star_systems || []))
  loadTranslations('mission_type', rows.map(m => m.reward_scope).filter(Boolean))
  loadTranslations('faction', repFactions(rows))
  await nextTick()
  dialogEl.value?.focus()
}

const typeLabel = missionTypeLabel
const systemLabel = missionSystemLabel

function infoLine(m) {
  const parts = []
  if (m.haul) parts.push(`運送 ${haulLabel(m.haul)}`)
  const reward = rewardLabel(m)
  parts.push(`報酬 ${reward}`)
  if (reputationLabel(m)) parts.push(`聲望 ${reputationLabel(m)}`)
  if (cooldownLabel(m)) parts.push(`冷卻 ${cooldownLabel(m)}`)
  return parts.join(' · ')
}

function haulLabel(h) {
  const lo = h.min_amount, hi = h.max_amount
  const f = v => (v == null ? '?' : Number(v).toLocaleString('en-US'))
  return `× ${lo === hi || hi == null ? f(lo) : `${f(lo)}–${f(hi)}`}`
}

function close() {
  requestSeq++
  visible.value = false
}

defineExpose({ open, showMissions, close })
</script>

<style scoped>
.bpm-backdrop {
  position: fixed; inset: 0; z-index: 1080;
  display: flex; align-items: flex-start; justify-content: center;
  padding: 2rem 1rem 1rem;
  background: rgba(2, 6, 15, .72);
}
/* 版面跟 SfModal 一致：視窗高度不超過畫面、內容區自己捲；寬螢幕放寬、任務兩欄；手機全螢幕 */
.bpm-dialog {
  width: 100%; max-width: min(1000px, 100%); max-height: calc(100dvh - 3rem);
  display: flex; flex-direction: column; outline: none;
}
.bpm-head {
  flex: none; display: flex; justify-content: space-between; align-items: center; gap: .5rem;
  padding: .8rem 1rem; border-bottom: 1px solid var(--sf-border);
}
.min-w-0 { min-width: 0; }
.bpm-body { flex: 1 1 auto; min-height: 0; padding: 1rem; overflow-y: auto; }
.bpm-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: .6rem; align-items: start; }
@media (min-width: 992px) {
  .bpm-list--multi { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 767.98px) {
  .bpm-backdrop { padding: 0; }
  .bpm-dialog { max-width: none; max-height: 100dvh; height: 100dvh; border-radius: 0; }
  .bpm-body { padding: .75rem; }
}
.bpm-mission {
  min-width: 0; border: 1px solid var(--sf-border); border-radius: 8px;
  padding: .6rem .75rem; background: var(--sf-inset); overflow-wrap: anywhere;
}
.bpm-chance { color: var(--sf-accent-2-text, var(--sf-accent-2)); font-weight: 600; }
.bpm-desc { white-space: pre-line; }
details > summary { cursor: pointer; }
.bpm-current { box-shadow: 0 0 0 1px var(--sf-accent) inset; font-weight: 700; }
.bpm-count { color: var(--sf-text-strong); }
</style>
