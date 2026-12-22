<!--
  列表每一列後面的按鈕列：常用的 1～2 顆直接放（預設 slot），其他收進「⋯ 更多」選單（#more slot）。
    <td class="sf-stack__actions"><RowActions>
      <button …>詳細</button>
      <template #more><WikeloButton … /><button …>登記</button></template>
    </RowActions></td>
  手機（卡片模式）不收：全部按鈕直接排在卡片底下（根節點 display: contents，跟原本 td 裡直接放按鈕一樣）。
  選單用 Teleport 移到 body（包 .scifi-page 才吃得到主題），固定定位在「更多」按鈕下方（下面放不下就往上開）；
  選單一直掛著（v-show）：裡面的按鈕（維克洛、預設配裝、貨艙網格…）自己的跳出視窗開著時，關掉選單不會把視窗一起拆掉。
  點選單裡的按鈕（capture 階段先關，按鈕自己 @click.stop 也一樣）、點外面、按 Esc、捲動或改變視窗大小都會關。選單裡沒有任何按鈕（例如維克洛、貨艙網格都沒資料）時不顯示「更多」。
-->
<template>
  <div class="sf-rowact" :class="{ 'sf-rowact--inline': isPhone }">
    <slot />
    <slot v-if="isPhone" name="more" />
    <template v-else-if="$slots.more">
      <button v-show="hasItems" ref="trigger" type="button" class="btn btn-sm btn-secondary text-nowrap" aria-haspopup="menu"
        :aria-expanded="open ? 'true' : 'false'" :aria-controls="menuId" :aria-label="label ? `${label} 的更多操作` : '更多操作'"
        @click.stop="toggle">
        <i class="bi bi-three-dots me-1" aria-hidden="true"></i>更多
      </button>
      <Teleport to="body">
        <div class="scifi-page sf-rowact-host">
          <div v-show="open" :id="menuId" ref="menu" class="sf-rowact__menu sf-popover" role="menu" :style="menuStyle"
            @click.capture="onMenuClick" @keydown.esc.stop="close(true)">
            <slot name="more" />
          </div>
        </div>
      </Teleport>
    </template>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { useBreakpoint } from '@/composables/useBreakpoint'

defineProps({
  /** 這一列的名稱（「更多」按鈕的 aria-label） */
  label: { type: String, default: '' },
})

const { isPhone } = useBreakpoint()
const menuId = `sf-rowact-${useId()}`
const open = ref(false)
const trigger = ref(null)
const menu = ref(null)
const menuStyle = ref({})
const hasItems = ref(true)
let observer = null

// 選單裡實際有沒有東西（slot 裡的按鈕可能自己 v-if 不顯示）
function checkItems() {
  const el = menu.value
  hasItems.value = !!el && [...el.children].some(c => c.nodeType === 1)
}

function place() {
  const t = trigger.value, m = menu.value
  if (!t || !m) return
  const r = t.getBoundingClientRect()
  const w = m.offsetWidth, h = m.offsetHeight
  const vw = window.innerWidth, vh = window.innerHeight
  const left = Math.max(8, Math.min(r.right - w, vw - w - 8))
  const below = r.bottom + 4
  const top = below + h > vh - 8 && r.top - h - 4 >= 8 ? r.top - h - 4 : below
  menuStyle.value = { left: `${left}px`, top: `${top}px` }
}

async function toggle() {
  if (open.value) return close()
  menuStyle.value = { left: '-9999px', top: '0px' }
  open.value = true
  await nextTick()
  place()
  menu.value?.querySelector('button:not([disabled]), a[href]')?.focus({ preventScroll: true })
  document.addEventListener('pointerdown', onOutside, true)
  document.addEventListener('keydown', onKey)
  window.addEventListener('scroll', onScroll, true)
  window.addEventListener('resize', onScroll)
}

function close(focusTrigger = false) {
  if (!open.value) return
  open.value = false
  document.removeEventListener('pointerdown', onOutside, true)
  document.removeEventListener('keydown', onKey)
  window.removeEventListener('scroll', onScroll, true)
  window.removeEventListener('resize', onScroll)
  if (focusTrigger) trigger.value?.focus({ preventScroll: true })
}

function onOutside(e) {
  if (menu.value?.contains(e.target) || trigger.value?.contains(e.target)) return
  close()
}
function onKey(e) { if (e.key === 'Escape') close(true) }
function onScroll(e) { if (!menu.value?.contains(e.target)) close() }
function onMenuClick(e) { if (e.target.closest('button, a')) close() }

onMounted(() => {
  checkItems()
  if (menu.value && typeof MutationObserver !== 'undefined') {
    observer = new MutationObserver(checkItems)
    observer.observe(menu.value, { childList: true })
  }
})
onBeforeUnmount(() => { observer?.disconnect(); close() })
</script>

<style>
.sf-rowact { display: inline-flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: .4rem; }
.sf-rowact > .btn { margin: 0 !important; }
.sf-rowact--inline { display: contents; }
.scifi-page .sf-rowact__menu {
  position: fixed; z-index: 1055; min-width: 11rem; max-width: min(20rem, calc(100vw - 16px));
  display: flex; flex-direction: column; gap: .3rem;
}
/* 選單裡的按鈕：一行一顆、整排寬、文字靠左（保留各自的底色） */
.scifi-page .sf-rowact__menu > .btn {
  display: flex; align-items: center; width: 100%; min-height: 36px; margin: 0 !important;
  justify-content: flex-start; text-align: left; white-space: nowrap;
}
@media (pointer: coarse) {
  .scifi-page .sf-rowact__menu > .btn { min-height: 44px; }
}
</style>
