// 艦船列表的顯示方式（待辦 Y6）：'rows'（資料列）／'cards'（卡片，看船圖）。
// 全站共用一個設定（資料庫 › 艦船、登記船艦資料…切一次全部跟著換），記在這台瀏覽器。
import { ref } from 'vue'
import { persistState, readStored } from '@/composables/useStoredState'

const KEY = 'sc_ship_view_v1'
const mode = ref(readStored(KEY).mode === 'cards' ? 'cards' : 'rows')
let watching = false

export function useShipView() {
  if (!watching) {
    watching = true
    persistState(KEY, () => ({ mode: mode.value }))
  }
  return mode
}
