<!--
  多選篩選下拉（checkbox 多選，取代單選 <select>）。

  全站搜尋優化的第一條規則：「單一條件能多選 → 設計成可勾選多個」。這是
  第一個把它抽成共用元件的地方（操作紀錄頁），之後其他頁面的多選篩選
  （藍圖登記管理、使用者管理、庫存…）都直接用這個，不要各自重寫一份。

  不用 Bootstrap 的 dropdown（data-bs-toggle）：它一點擊 dropdown-menu 裡面
  的任何東西就會自動收起來，checkbox 要多勾幾個的話每勾一次就關一次，
  除非額外設 data-bs-auto-close="outside" 而且還要處理 focus 陷阱。
  自己用一個 ref + 點外面關閉更好控制。

  選項可以有一層子項目：{value, label, parent: 父選項的 value}（例如物品類型「附件」底下的「瞄具」）。
  子項目要緊接在父選項後面；勾了父選項＝整類都要，子項目顯示為已勾、不能單獨取消（勾父選項時會清掉已勾的子項目）。
  搜尋時子項目符合也會帶出它的父選項；群組標題整組勾選只勾父選項。

  快選：{value, label, preset, short, members: [選項 value…]} 不是真的選項，點一下一起勾／取消 members
  （例如個人護甲「整套 重型」＝頭盔、軀幹、手臂、腿部的重型），排在所屬群組標題下面，同一個 preset 排成一列。

  已選時欄位右側有一顆 ×（清除已選），不用打開下拉就能清掉。

  選項少（block 模式、1～4 個、沒有分組與子項目）時不做下拉：選項直接排成一列按鈕，點一下選、再點取消，可以複選
  （inline-max 調門檻，設 0 關掉）。
  有 searchable 的不會變成按鈕：那種是選項會跟著其他條件變動的清單（例如選了星系之後的行星、地點），
  選項剛好變少時維持下拉，版面才不會跳來跳去。
-->
<template>
  <!-- 選項少：直接列出來的按鈕 -->
  <div v-if="inline" :id="id" class="msf-chips sf-pills" role="group" :aria-label="label">
    <button v-for="opt in normalizedOptions" :key="opt.value" type="button" class="msf-chip sf-pill"
      :class="{ active: modelValue.includes(opt.value) }" :aria-pressed="modelValue.includes(opt.value) ? 'true' : 'false'"
      @click="toggle(opt.value, !modelValue.includes(opt.value))">{{ opt.label }}</button>
  </div>
  <div v-else ref="rootEl" class="multi-select-filter"
    :class="{ 'multi-select-filter--block': block, 'multi-select-filter--has-value': modelValue.length }">
    <button
      :id="id" type="button" class="btn btn-sm btn-outline-secondary multi-select-filter__btn"
      :aria-expanded="open ? 'true' : 'false'" :aria-label="label" @click="toggleOpen"
    >
      <!-- block 模式（表單欄位）：按鈕上直接顯示已選的項目；一般模式（篩選列）顯示欄位名稱 -->
      <span class="multi-select-filter__text">{{ block ? (selectedSummary || placeholder || label) : label }}</span>
      <span v-if="modelValue.length" class="badge bg-primary ms-1">{{ modelValue.length }}</span>
      <i class="bi bi-chevron-down ms-1 small"></i>
    </button>
    <!-- 清除已選：直接在欄位上（不用打開下拉），疊在按鈕最右邊（箭頭往左讓位） -->
    <button v-if="modelValue.length" type="button" class="multi-select-filter__clear" :aria-label="`清除${label}`"
      :title="`清除${label}`" @click.stop="clear"><i class="bi bi-x-lg" aria-hidden="true"></i></button>

    <!-- 面板 Teleport 到 body、fixed 對齊按鈕（useFloatingPanel）：不會被矮的搜尋卡、視窗裁掉 -->
    <Teleport to="body">
    <div v-if="open" :class="{ 'scifi-page': floatThemed }">
    <div ref="panelEl" class="multi-select-filter__panel" :class="{ 'multi-select-filter__panel--block': block }"
      :style="floatStyle" role="listbox" :aria-label="label">
      <div v-if="searchable" class="multi-select-filter__search">
        <input ref="searchEl" v-model="query" type="search"
        class="form-control form-control-sm" :aria-label="`篩選${label}選項`">
      </div>
      <div v-if="!visibleOptions.length" class="small hint px-2 py-2">沒有選項</div>
      <!-- 選項有 group 時分段：群組標題可整組勾選（部分勾選時顯示半選） -->
      <template v-for="g in visibleGroups" :key="g.key">
        <label v-if="g.label" class="multi-select-filter__item multi-select-filter__group">
          <input
            type="checkbox" class="form-check-input"
            :checked="groupState(g) === 'all'" :indeterminate="groupState(g) === 'some'"
            @change="toggleGroup(g, $event.target.checked)"
          >
          <span class="fw-semibold">{{ g.label }}</span>
          <span class="ms-1 multi-select-filter__count">{{ g.options.length }}</span>
        </label>
        <div v-for="row in presetRows(g)" :key="row.name" class="multi-select-filter__presets sf-pills" role="group" :aria-label="row.name">
          <span>{{ row.name }}</span>
          <button v-for="p in row.items" :key="p.value" type="button" class="sf-pill multi-select-filter__preset"
            :class="{ active: presetOn(p) }" :aria-pressed="presetOn(p) ? 'true' : 'false'" :aria-label="p.label"
            :disabled="presetImplied(p)" @click="togglePreset(p)">{{ p.short }}</button>
        </div>
        <label v-for="opt in g.options" :key="opt.value" class="multi-select-filter__item"
          :class="{ 'multi-select-filter__item--sub': g.label, 'multi-select-filter__item--child': opt.parent != null,
                    'is-implied': opt.parent != null && modelValue.includes(opt.parent) }">
          <input
            type="checkbox" class="form-check-input"
            :checked="modelValue.includes(opt.value) || (opt.parent != null && modelValue.includes(opt.parent))"
            :disabled="opt.parent != null && modelValue.includes(opt.parent)"
            @change="toggle(opt.value, $event.target.checked)"
          >
          <span>{{ opt.label }}</span>
        </label>
      </template>
    </div>
    </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useFloatingPanel } from '@/composables/useFloatingPanel'

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  // 字串陣列，或 {value, label} 物件陣列都可以
  options:    { type: Array, default: () => [] },
  label:      { type: String, required: true },
  // 選項很多時（地點、物品類型）在面板頂端加一個文字框篩選選項
  searchable: { type: Boolean, default: false },
  // 當成表單欄位用：按鈕撐滿寬度、上面顯示已選的項目（沒選時顯示 placeholder）
  block:       { type: Boolean, default: false },
  placeholder: { type: String, default: '' },
  id:          { type: String, default: undefined },
  // 選項不超過這個數（而且沒有分組、子項目）時直接列成按鈕，不做下拉；0＝一律下拉
  inlineMax:   { type: Number, default: 4 },
})
const emit = defineEmits(['update:modelValue'])

const open     = ref(false)
const rootEl   = ref(null)
const searchEl = ref(null)
const panelEl  = ref(null)
const query    = ref('')
const { style: floatStyle, themed: floatThemed } = useFloatingPanel(rootEl, panelEl, open, {
  maxHeight: 560, matchWidth: props.block, onAway: () => { open.value = false; query.value = '' },
})

const presetOptions = computed(() => props.options.filter(o => o?.members))
const normalizedOptions = computed(() => props.options.filter(o => !o?.members).map((o) =>
  (o !== null && typeof o === 'object') ? o : { value: o, label: String(o) }))
const parentOf = computed(() => new Map(normalizedOptions.value.map(o => [o.value, o.parent])))

const inline = computed(() => props.block && !props.searchable && props.inlineMax > 0 && normalizedOptions.value.length > 0
  && normalizedOptions.value.length <= props.inlineMax
  && !normalizedOptions.value.some(o => o.group || o.parent != null))

const visibleOptions = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return normalizedOptions.value
  const presetMembers = new Set(presetOptions.value.filter(p => p.label.toLowerCase().includes(q)).flatMap(p => p.members))
  const hit = o => `${o.label} ${o.value}`.toLowerCase().includes(q) || presetMembers.has(o.value)
  // 子項目符合時把父選項也帶出來（不然看不出是哪一類底下的）；父選項符合時子項目全部列出
  const keepParents = new Set(normalizedOptions.value.filter(o => o.parent != null && hit(o)).map(o => o.parent))
  const hitParents = new Set(normalizedOptions.value.filter(o => o.parent == null && hit(o)).map(o => o.value))
  return normalizedOptions.value.filter(o => hit(o) || keepParents.has(o.value) || (o.parent != null && hitParents.has(o.parent)))
})

// 分段：沒有 group 的選項整批一段（不顯示標題）；有 group 的照 groupIndex（沒給就照出現順序）排
function groupsOf(options) {
  const map = new Map()
  for (const o of options) {
    const key = o.group || ''
    if (!map.has(key)) map.set(key, { key: key || '_', label: o.group || '', index: o.groupIndex ?? map.size, options: [] })
    map.get(key).options.push(o)
  }
  const list = [...map.values()]
  return list.some(g => g.label) ? list.sort((a, b) => a.index - b.index) : list
}
const visibleGroups = computed(() => groupsOf(visibleOptions.value))
// 群組的勾選狀態、整組勾選只看父選項（子項目由父選項代表）
const topOf = g => g.options.filter(o => o.parent == null)
function groupState(g) {
  const top = topOf(g)
  const n = top.filter(o => props.modelValue.includes(o.value)).length
  const anyChild = g.options.some(o => o.parent != null && props.modelValue.includes(o.value))
  return n === 0 ? (anyChild ? 'some' : 'none') : n === top.length ? 'all' : 'some'
}
function toggleGroup(g, checked) {
  const next = new Set(props.modelValue)
  for (const o of g.options) {
    if (o.parent != null) next.delete(o.value)
    else if (checked) next.add(o.value)
    else next.delete(o.value)
  }
  emit('update:modelValue', Array.from(next))
}

// 快選：全部 members 都勾了（或父選項已勾）＝選取中；父選項全部已勾時不能再點
const impliedByParent = v => parentOf.value.get(v) != null && props.modelValue.includes(parentOf.value.get(v))
const presetImplied = p => p.members.every(impliedByParent)
const presetOn = p => p.members.every(v => props.modelValue.includes(v) || impliedByParent(v))
function presetRows(g) {
  const shown = new Set(g.options.map(o => o.value))
  const rows = new Map()
  for (const p of presetOptions.value) {
    if ((p.group || '') !== g.label || !p.members.some(v => shown.has(v))) continue
    if (!rows.has(p.preset)) rows.set(p.preset, { name: p.preset, items: [] })
    rows.get(p.preset).items.push(p)
  }
  return [...rows.values()]
}
function togglePreset(p) {
  const next = new Set(props.modelValue)
  const on = presetOn(p)
  for (const v of p.members) {
    if (on) next.delete(v)
    else if (!impliedByParent(v)) next.add(v)
  }
  emit('update:modelValue', Array.from(next))
}

// 已選摘要：整組都選了就只寫群組名稱，快選的項目都選了就寫快選名稱
const selectedSummary = computed(() => {
  const byValue = new Map(normalizedOptions.value.map(o => [o.value, o.label]))
  const selected = new Set(props.modelValue)
  const parts = []
  for (const g of groupsOf(normalizedOptions.value)) {
    const top = topOf(g)
    if (g.label && top.length > 1 && top.every(o => selected.has(o.value))) {
      parts.push(g.label)
      g.options.forEach(o => selected.delete(o.value))
    }
  }
  for (const p of presetOptions.value) {
    if (!p.members.every(v => selected.has(v))) continue
    parts.push(p.label)
    p.members.forEach(v => selected.delete(v))
  }
  return [...parts, ...[...selected].map(v => byValue.get(v) ?? String(v))].join('、')
})

async function toggleOpen() {
  open.value = !open.value
  if (!open.value) { query.value = ''; return }
  if (props.searchable) {
    await nextTick()
    searchEl.value?.focus()
  }
}

function toggle(value, checked) {
  const next = new Set(props.modelValue)
  if (checked) {
    next.add(value)
    // 勾了父選項＝整類都要：清掉已勾的子項目
    for (const o of normalizedOptions.value) if (o.parent === value) next.delete(o.value)
  } else next.delete(value)
  emit('update:modelValue', Array.from(next))
}
function clear() {
  emit('update:modelValue', [])
}

// Esc：面板開著時只關面板（preventDefault，外層視窗的 useSheet 就不會跟著關），焦點回到按鈕。
// 面板 Teleport 到 body，不在 rootEl 底下，所以掛在 document 的捕獲階段（比 useSheet 先處理）
function onKeydown(event) {
  if (event.key !== 'Escape' || !open.value) return
  event.preventDefault()
  event.stopPropagation()
  open.value = false
  query.value = ''
  rootEl.value?.querySelector('.multi-select-filter__btn')?.focus({ preventScroll: true })
}

function onDocClick(event) {
  if (open.value && rootEl.value && !rootEl.value.contains(event.target) && !panelEl.value?.contains(event.target)) {
    open.value = false
    query.value = ''
  }
}
onMounted(() => {
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onKeydown, true)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onKeydown, true)
})
</script>

<style scoped>
/* 直接列出來的選項：樣式是 scifi-theme.css 的 .sf-pill（後台淺色、玩家頁主題色兩套） */
.msf-chips { min-height: calc(1.5em + .5rem + 2px); }

.multi-select-filter { position: relative; display: inline-block; }
/* 已選時按鈕右側疊一顆清除（×）：按鈕留出空間，箭頭往左讓位 */
.multi-select-filter--has-value .multi-select-filter__btn { padding-right: 2.1rem; }
.multi-select-filter__clear {
  position: absolute; top: 50%; right: .3rem; transform: translateY(-50%);
  display: flex; align-items: center; justify-content: center;
  width: 1.6rem; height: 1.6rem; padding: 0; border: 0; border-radius: 50%;
  background: transparent; color: inherit; opacity: .7; font-size: .75rem; cursor: pointer;
}
.multi-select-filter__clear:hover { opacity: 1; background: rgba(127, 127, 127, .2); }
/* 觸控螢幕：清除鈕補到 44px（CLAUDE.md 觸控尺寸），按鈕右側留更多空間，不會誤點到「打開下拉」 */
@media (pointer: coarse) {
  .multi-select-filter__clear { width: 44px; height: 44px; right: 0; }
  .multi-select-filter--has-value .multi-select-filter__btn { padding-right: 2.9rem; }
}

.multi-select-filter--block { display: block; }
.multi-select-filter--block .multi-select-filter__btn {
  display: flex;
  align-items: center;
  width: 100%;
  text-align: left;
}
.multi-select-filter--block .multi-select-filter__text {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* 表單欄位：至少跟欄位一樣寬（useFloatingPanel matchWidth），不限最大寬度（不超出畫面） */
.multi-select-filter__panel--block { max-width: calc(100vw - 16px); }

/* 位置、最大高度由 useFloatingPanel 算（fixed，蓋在跳出視窗 1080 之上） */
.multi-select-filter__panel {
  position: fixed;
  z-index: 1090;
  min-width: 15rem;
  max-width: min(24rem, calc(100vw - 16px));
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: .35rem;
  /* 底色／邊框／文字用 Bootstrap 變數：.scifi-page 已把它們對到 --sf-*（亮底、深底都跟著換），
     後台頁照 Bootstrap 主題。--sf-* 是掛在 :root 的，後台也讀得到深色值，所以不能直接用 --sf-panel。
     陰影／hover 色由 scifi-theme.css 在 .scifi-page 內定義 --sf-popover-*，後台用 fallback。 */
  border: 1px solid var(--bs-border-color);
  border-radius: .35rem;
  background: var(--bs-body-bg);
  color: var(--bs-body-color);
  box-shadow: var(--sf-popover-shadow, 0 .4rem 1rem rgba(0, 0, 0, .18));
  /* 文字色一定要跟底色成對設（同一組變數），不能靠繼承 —— 否則會深字疊深底。 */
}

.multi-select-filter__item {
  display: flex;
  align-items: center;
  gap: .55rem;
  min-height: 40px;
  padding: .3rem .6rem;
  font-size: var(--sf-fs-base, .9375rem);
  border-radius: .25rem;
  cursor: pointer;
  white-space: nowrap;
  color: inherit;
}
.multi-select-filter__item .form-check-input { flex: none; width: 1.2em; height: 1.2em; margin: 0; }
/* 選項很多要捲動時，搜尋框留在最上面 */
.multi-select-filter__search {
  position: sticky; top: -.35rem; z-index: 1; margin: -.35rem -.35rem 0; padding: .35rem;
  background: var(--bs-body-bg);
}
.multi-select-filter__search > input { min-height: 40px; }
.multi-select-filter__presets { padding: .25rem .6rem .4rem 1.6rem; font-size: var(--sf-fs-base, .9375rem); }
.multi-select-filter__preset { min-height: 36px; }
@media (pointer: coarse) {
  .multi-select-filter__item, .multi-select-filter__search > input, .multi-select-filter__preset { min-height: 44px; }
}
.multi-select-filter__group { margin-top: .2rem; border-top: 1px solid var(--bs-border-color); }
.multi-select-filter__group:first-of-type { margin-top: 0; border-top: 0; }
.multi-select-filter__item--sub { padding-left: 1.6rem; }
/* 子項目（例如物品類型「附件」底下的「瞄具」）再縮一層；父選項已勾時顯示為已含、不能單獨取消 */
.multi-select-filter__item--child { padding-left: 2.4rem; }
.multi-select-filter__item--sub.multi-select-filter__item--child { padding-left: 3.4rem; }
.multi-select-filter__item.is-implied { opacity: .6; cursor: default; }
.multi-select-filter__count { opacity: .7; }
.multi-select-filter__item:hover { background: var(--sf-popover-hover, var(--bs-tertiary-bg)); }

</style>
