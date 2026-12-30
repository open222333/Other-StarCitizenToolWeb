<!--
  藍圖的登記狀態＋「登記」按鈕（全站共用，見 utils/myBlueprints.js）：
  沒登入什麼都不顯示；預設可用顯示標籤；已登記是按鈕，點了到「艦長室 › 藍圖」的那一張（useOpenMyBlueprint.js，不能去時是標籤）；未登記顯示「登記」按鈕，按了直接登記（POST /player/blueprints/bulk）。
  chip：放在藍圖膠囊（.sf-chip）裡面時用小按鈕（sf-chip__btn），已登記的狀態由膠囊自己表示，這裡就不再顯示標籤。
-->
<template>
  <template v-if="playerAuth.isLoggedIn && uuid">
    <template v-if="state !== 'todo'">
      <button v-if="!chip && canOpen && state === 'done'" type="button" class="btn btn-sm btn-info text-nowrap" title="到艦長室查看"
        :aria-label="`到艦長室查看 ${name}`" @click.stop="openMyBlueprint(uuid)">
        <i class="bi bi-check-circle-fill me-1" aria-hidden="true"></i>已登記<i class="bi bi-chevron-right ms-1" aria-hidden="true"></i></button>
      <span v-else-if="!chip" class="sf-chip sf-chip--ok mb-0"><i class="bi bi-check-circle-fill me-1" aria-hidden="true"></i>{{ state === 'default' ? '預設可用' : '已登記' }}</span>
    </template>
    <button v-else type="button" class="btn btn-sm btn-success text-nowrap" :class="{ 'sf-chip__btn': chip }" :disabled="busy"
      :aria-label="`登記 ${name}`" @click.stop="register">
      <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
      <i v-else-if="!chip" class="bi bi-plus-lg me-1" aria-hidden="true"></i>登記</button>
  </template>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useOpenMyBlueprint } from '@/composables/useOpenMyBlueprint'
import { usePlayerAuthStore } from '@/stores/playerAuth'
import { ensureMyBlueprints, myBlueprintUuids, registerBlueprints } from '@/utils/myBlueprints'

const props = defineProps({
  /** 藍圖主檔 uuid */
  uuid: { type: String, default: '' },
  /** 名稱（按鈕的 aria-label） */
  name: { type: String, default: '' },
  /** 預設可用（每個人都有，不用登記） */
  defaultAvailable: { type: Boolean, default: false },
  /** 取得方式（任務、活動…；空白＝不填） */
  method: { type: String, default: '' },
  chip: { type: Boolean, default: false },
})
const emit = defineEmits(['registered'])

const playerAuth = usePlayerAuthStore()
const { canOpen, openMyBlueprint } = useOpenMyBlueprint()
const busy = ref(false)
const state = computed(() => (props.defaultAvailable ? 'default' : myBlueprintUuids.value.has(props.uuid) ? 'done' : 'todo'))

onMounted(() => { if (playerAuth.isLoggedIn) ensureMyBlueprints(playerAuth.playerFetch) })

async function register() {
  if (busy.value) return
  busy.value = true
  const data = await registerBlueprints(playerAuth.playerFetch, [props.uuid], props.method)
  busy.value = false
  if (data) emit('registered', data)
}
</script>
