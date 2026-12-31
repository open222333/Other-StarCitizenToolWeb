<!--
  任務詳細（跳出視窗）：open(id) 讀 GET /mission/<id>（公開端點，看得到的才回）顯示 MissionDetail；
  裡面再點前置／後續任務就換成那個任務，不疊視窗。任務細節的前置／後續任務、艦長室 › 關注共用。
  Teleport 到 body（可能已經在別的視窗裡），外面包 .scifi-page 才吃得到主題（同 RouteLegsTable）。
-->
<template>
  <Teleport v-if="id" to="body">
    <div class="scifi-page mission-modal-host">
      <SfModal :id="modalId" v-model:open="visible" :title="mission ? (mission.title_zh || mission.title) : '任務'" width="1000px">
        <SfState v-if="loading" loading />
        <SfState v-else-if="error" :error="error" @retry="open(id)" />
        <MissionDetail v-else-if="mission" :key="mission._id" :mission="mission" :registered-uuids="registeredUuids"
          :ladders="ladders" :fetcher="fetcher" full nested @open="open" @registered="$emit('registered')" />
      </SfModal>
    </div>
  </Teleport>
</template>

<script setup>
import { nextTick, ref, useId } from 'vue'
import MissionDetail from '@/components/MissionDetail.vue'
import SfModal from '@/components/SfModal.vue'
import SfState from '@/components/SfState.vue'
import { getJson } from '@/utils/getJson'
import { loadTranslations } from '@/utils/translations'

// 以下照 MissionDetail 的同名屬性
defineProps({
  registeredUuids: { type: Array, default: () => [] },
  ladders: { type: Object, default: () => ({}) },
  fetcher: { type: Function, default: null },
})
defineEmits(['registered'])

const modalId = `mission-${useId()}`
const visible = ref(false)
const mission = ref(null)
const loading = ref(false)
const error = ref('')
const id = ref('')
let seq = 0

async function open(missionId) {
  const my = ++seq
  const first = !id.value
  id.value = missionId
  // 視窗第一次用到才掛上，等掛好再打開（開啟時焦點移進視窗）
  if (first) await nextTick()
  visible.value = true
  loading.value = true
  error.value = ''
  const { ok, data, message } = await getJson(fetch, `/mission/${encodeURIComponent(missionId)}`, undefined, '讀取任務失敗')
  if (my !== seq) return
  loading.value = false
  if (!ok) { mission.value = null; error.value = message; return }
  mission.value = data
  loadTranslations('mission_type', [data.reward_scope])
  loadTranslations('location', data.star_systems || [])
  loadTranslations('faction', (data.reputation_gained || []).map(r => r.faction))
}
defineExpose({ open })
</script>

<style scoped>
.mission-modal-host { display: contents; }
</style>
