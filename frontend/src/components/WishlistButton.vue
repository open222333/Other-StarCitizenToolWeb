<!--
  「加入願望清單」按鈕（全站共用，狀態見 utils/myWishlist.js）：沒登入不顯示；
  沒加入顯示「願望清單」（書籤＋），已加入顯示「已在願望清單」（星），再按一次移出。
  icon：只顯示圖示（空間小的地方，例如飛船組件的「取得」欄），文字放 aria-label／title。
-->
<template>
  <button v-if="playerAuth.isLoggedIn && refId" type="button" class="btn btn-sm text-nowrap" :class="[inList ? 'btn-warning' : 'btn-secondary', buttonClass]"
    :disabled="busy" :aria-pressed="inList ? 'true' : 'false'" :aria-label="label" :title="icon ? label : undefined" @click.stop="toggle">
    <span v-if="busy" class="spinner-border spinner-border-sm" :class="{ 'me-1': !icon }" aria-hidden="true"></span>
    <i v-else class="bi" :class="[inList ? 'bi-star-fill' : 'bi-bookmark-plus', { 'me-1': !icon }]" aria-hidden="true"></i>
    <template v-if="!icon">{{ inList ? '已在願望清單' : '願望清單' }}</template>
  </button>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { usePlayerAuthStore } from '@/stores/playerAuth'
import { addToWishlist, ensureMyWishlist, removeFromWishlist, wishlistEntryId } from '@/utils/myWishlist'

const props = defineProps({
  /** item（物品、飛船組件）／vehicle（艦船）／commodity（商品、礦物：UEX 商品 id） */
  kind: { type: String, required: true },
  refId: { type: [String, Number], default: '' },
  /** 名稱（aria-label、toast） */
  name: { type: String, default: '' },
  icon: { type: Boolean, default: false },
  buttonClass: { type: String, default: '' },
})

const playerAuth = usePlayerAuthStore()
const busy = ref(false)
const entryId = computed(() => wishlistEntryId(props.kind, String(props.refId)))
const inList = computed(() => !!entryId.value)
const label = computed(() => `${inList.value ? '移出願望清單' : '加入願望清單'}${props.name ? `：${props.name}` : ''}`)

onMounted(() => { if (playerAuth.isLoggedIn) ensureMyWishlist(playerAuth.playerFetch) })

async function toggle() {
  if (busy.value) return
  busy.value = true
  if (inList.value) await removeFromWishlist(playerAuth.playerFetch, entryId.value, props.name)
  else await addToWishlist(playerAuth.playerFetch, props.kind, String(props.refId), props.name)
  busy.value = false
}
</script>
