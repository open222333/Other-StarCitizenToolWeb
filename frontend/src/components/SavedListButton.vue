<!--
  加入／移出玩家清單的按鈕（WishlistButton 願望清單、FollowButton 關注共用；狀態見 utils/savedList.js）：
  沒登入不顯示；已加入的再按一次移出。
  icon：只顯示圖示（空間小的地方），文字放 aria-label／title。
-->
<template>
  <button v-if="playerAuth.isLoggedIn && refId" type="button" class="btn btn-sm text-nowrap" :class="inList ? 'btn-warning' : 'btn-secondary'"
    :disabled="busy" :aria-pressed="inList ? 'true' : 'false'" :aria-label="label" :title="icon ? label : undefined" @click.stop="toggle">
    <span v-if="busy" class="spinner-border spinner-border-sm" :class="{ 'me-1': !icon }" aria-hidden="true"></span>
    <i v-else class="bi" :class="[inList ? list.addedIcon : list.icon, { 'me-1': !icon }]" aria-hidden="true"></i>
    <template v-if="!icon">{{ inList ? list.addedText : list.shortText }}</template>
  </button>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { usePlayerAuthStore } from '@/stores/playerAuth'

const props = defineProps({
  /** createSavedList 的結果 */
  list: { type: Object, required: true },
  kind: { type: String, required: true },
  refId: { type: [String, Number], default: '' },
  /** 名稱（aria-label、toast） */
  name: { type: String, default: '' },
  icon: { type: Boolean, default: false },
})

const playerAuth = usePlayerAuthStore()
const busy = ref(false)
const entryId = computed(() => props.list.entryId(props.kind, String(props.refId)))
const inList = computed(() => !!entryId.value)
const label = computed(() => `${inList.value ? props.list.removeText : props.list.addText}${props.name ? `：${props.name}` : ''}`)

onMounted(() => { if (playerAuth.isLoggedIn) props.list.ensure(playerAuth.playerFetch) })

async function toggle() {
  if (busy.value) return
  busy.value = true
  if (inList.value) await props.list.remove(playerAuth.playerFetch, entryId.value, props.name)
  else await props.list.add(playerAuth.playerFetch, props.kind, String(props.refId), props.name)
  busy.value = false
}
</script>
