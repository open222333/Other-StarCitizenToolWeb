// 點「已登記」的藍圖 → 切到「艦長室 › 藍圖」的那一張（任務的獎勵藍圖、藍圖資料庫、解鎖任務視窗…共用）。
// MyPlayerView 用 provideOpenMyBlueprint 提供；其他頁面（後台）沒有提供，或沒登入、那個分頁沒開放時 canOpen 是 false，
// 這時「已登記」只是標籤。
import { computed, inject, provide } from 'vue'

const KEY = 'openMyBlueprint'

export function provideOpenMyBlueprint(enabled, open) {
  provide(KEY, { enabled, open })
}

export function useOpenMyBlueprint() {
  const ctx = inject(KEY, null)
  return { canOpen: computed(() => !!ctx?.enabled.value), openMyBlueprint: uuid => ctx?.open(uuid) }
}
