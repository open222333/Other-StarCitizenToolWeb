// 列表「只看願望清單」「只看關注」（開關是 components/SavedOnlyToggle.vue；清單狀態見 utils/savedList.js）。
//
// 前端篩選的列表：
//   const { on: wishOnly, active: wishActive, pass: inWish } = useSavedOnly(wishlist)
//   <SavedOnlyToggle v-model="wishOnly" :list="wishlist" />
//   rows.filter(r => inWish('vehicle', r.vehicle_uuid))      // 沒打開（或沒登入）一律 true
// 後端分頁的列表：條件帶給後端（?wishlisted=1／?followed=1），再用 useSavedReload 在移出時重查。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { usePlayerAuthStore } from '@/stores/playerAuth'

export function useSavedOnly(list) {
  const auth = usePlayerAuthStore()
  const on = ref(false)
  /** 真的在篩：打開了而且有登入（分享連結帶著條件、但對方沒登入時不篩） */
  const active = computed(() => on.value && auth.isLoggedIn)
  watch(active, (v) => { if (v) list.ensure(auth.playerFetch) }, { immediate: true })
  const pass = (kind, id) => !active.value || !!list.entryId(kind, String(id ?? ''))
  return { on, active, pass }
}

/** 正在「只看…」時清單有變動就重查；這一頁剛被移光的退回上一頁 */
export function useSavedReload(list, isOn, { rows, offset, limit, reload }) {
  onBeforeUnmount(list.onChanged((added) => {
    if (isOn()) reload(!added && rows.value.length <= 1 ? Math.max(0, offset.value - limit) : offset.value)
  }))
}
