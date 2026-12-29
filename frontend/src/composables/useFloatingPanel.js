// 下拉面板（多選篩選、自動完成）浮在整個畫面上，不被所在的卡片／視窗裁掉。
//
// 原本面板是 position: absolute 放在欄位下面：搜尋卡、跳出視窗（.sfm-body 會捲動）比面板矮時，
// 面板被裁掉或要在小區塊裡捲來捲去。改成 Teleport 到 <body>、position: fixed 對齊欄位：
//  - 下面放不下而上面空間比較大時往上開；高度不超過該方向剩下的空間（maxHeight 為上限）
//  - 左右不超出畫面；matchWidth＝至少跟欄位一樣寬（表單欄位樣式）
//  - 捲動、縮放、面板內容變了（搜尋選項）就重新對齊；欄位捲出畫面或被藏起來（外層視窗關掉、換分頁）就關掉（onAway）
//  - 欄位在玩家頁（.scifi-page）裡時，外框也掛 .scifi-page 才吃得到主題色（見 scifi-theme.css「body > .scifi-page」）
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

const MARGIN = 8
const MIN_ROOM = 120

export function useFloatingPanel(anchor, panel, open, { maxHeight = 384, gap = 4, matchWidth = false, onAway = null } = {}) {
  const style = ref({ position: 'fixed', left: '-9999px', top: '0px' })
  const themed = ref(false)
  let observer = null

  function place() {
    const a = anchor.value, p = panel.value
    if (!open.value || !a || !p) return
    const r = a.getBoundingClientRect()
    const vw = window.innerWidth, vh = window.innerHeight
    if (r.bottom < 0 || r.top > vh || (!r.width && !r.height)) {
      if (onAway) onAway()
      return
    }
    const below = vh - r.bottom - gap - MARGIN
    const above = r.top - gap - MARGIN
    const natural = Math.min(p.scrollHeight, maxHeight)
    const up = natural > below && above > below
    const room = Math.max(MIN_ROOM, Math.min(maxHeight, up ? above : below))
    const minWidth = matchWidth ? Math.min(r.width, vw - MARGIN * 2) : 0
    const width = Math.max(p.offsetWidth, minWidth)
    const left = Math.max(MARGIN, Math.min(r.left, vw - width - MARGIN))
    style.value = {
      position: 'fixed', left: `${left}px`, maxHeight: `${room}px`,
      ...(minWidth ? { minWidth: `${minWidth}px` } : {}),
      ...(up ? { top: 'auto', bottom: `${vh - r.top + gap}px` } : { top: `${r.bottom + gap}px`, bottom: 'auto' }),
    }
  }

  const onMove = () => place()
  function start() {
    window.addEventListener('scroll', onMove, true)
    window.addEventListener('resize', onMove)
    if (typeof ResizeObserver !== 'undefined' && panel.value) {
      observer = new ResizeObserver(onMove)
      observer.observe(panel.value)
      // 欄位被藏起來（外層視窗 v-show 關掉、切到別的分頁）尺寸變 0 也會觸發，place() 就會關掉面板
      if (anchor.value) observer.observe(anchor.value)
    }
  }
  function stop() {
    window.removeEventListener('scroll', onMove, true)
    window.removeEventListener('resize', onMove)
    observer?.disconnect()
    observer = null
  }

  watch(open, async (v) => {
    stop()
    if (!v) return
    themed.value = !!anchor.value?.closest?.('.scifi-page')
    style.value = { position: 'fixed', left: '-9999px', top: '0px' }   // 量好尺寸前先放畫面外，不閃一下舊位置
    await nextTick()
    place()
    start()
  })
  onBeforeUnmount(stop)

  return { style, themed, place }
}
