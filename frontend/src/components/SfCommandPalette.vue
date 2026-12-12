<!--
  玩家頁的指令面板（Ctrl+K／⌘K）：打字找分頁，↑↓ 選、Enter 前往、Esc 關閉。
  項目由父層給（MyPlayerView.vue 的 paletteItems：看得到的主分頁＋下層分頁），選了 emit('select', item)。
  比對：每個關鍵字都要出現在「主分頁 › 下層分頁」或 keywords 裡（不分大小寫），完全照開頭的排前面。
-->
<template>
  <SfModal id="sf-cmdk" v-model:open="openModel" title="前往分頁" icon="bi bi-command" width="560px">
    <input ref="inputEl" v-model="query" type="search" class="form-control sf-cmdk__input" placeholder="分頁名稱"
      role="combobox" aria-label="搜尋分頁" aria-autocomplete="list" aria-controls="sf-cmdk-list"
      :aria-activedescendant="matches.length ? `sf-cmdk-${cursor}` : undefined" autocomplete="off"
      @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" @keydown.enter.prevent="choose(matches[cursor])">
    <ul id="sf-cmdk-list" class="sf-cmdk__list" role="listbox" aria-label="分頁">
      <li v-for="(it, i) in matches" :id="`sf-cmdk-${i}`" :key="it.id" role="option" :aria-selected="i === cursor ? 'true' : 'false'">
        <button type="button" class="sf-popover__item sf-cmdk__item" :class="{ 'is-active': i === cursor }" tabindex="-1"
          @mouseenter="cursor = i" @click="choose(it)">
          <i :class="it.icon || 'bi bi-dot'" aria-hidden="true"></i>
          <span class="sf-cmdk__label">{{ it.label }}</span>
          <span v-if="it.group" class="sf-cmdk__group">{{ it.group }}</span>
          <span v-if="it.current" class="sf-chip sf-chip--accent ms-auto">目前</span>
        </button>
      </li>
      <li v-if="!matches.length" class="sf-cmdk__empty">查無結果</li>
    </ul>
  </SfModal>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import SfModal from '@/components/SfModal.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  /** [{ id, label, group?, icon?, keywords?, current? }] */
  items: { type: Array, required: true },
})
const emit = defineEmits(['update:open', 'select'])
const openModel = computed({ get: () => props.open, set: v => emit('update:open', v) })

const query = ref('')
const cursor = ref(0)
const inputEl = ref(null)

const haystack = it => `${it.group || ''} ${it.label} ${it.keywords || ''}`.toLowerCase()
const matches = computed(() => {
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return props.items
  const hits = props.items.filter(it => words.every(w => haystack(it).includes(w)))
  const starts = it => (it.label.toLowerCase().startsWith(words[0]) ? 0 : 1)
  return hits.sort((a, b) => starts(a) - starts(b))
})
watch(matches, () => { cursor.value = 0 })

function move(step) {
  const n = matches.value.length
  if (n) cursor.value = (cursor.value + step + n) % n
}
function choose(it) {
  if (!it) return
  emit('select', it)
  openModel.value = false
}

// 開啟時清空、游標移到輸入框（SfModal 先把焦點放到視窗本身，這裡再移進來）
watch(() => props.open, async on => {
  if (!on) return
  query.value = ''
  cursor.value = 0
  await nextTick()
  requestAnimationFrame(() => inputEl.value?.focus())
})
</script>

<style scoped>
.sf-cmdk__input { font-size: var(--sf-fs-md); }
.sf-cmdk__list { list-style: none; margin: .75rem 0 0; padding: 0; max-height: min(60vh, 26rem); overflow-y: auto; }
.sf-cmdk__item { display: flex; align-items: center; gap: .6rem; width: 100%; text-align: start; border: 0; background: none;
  padding: .55rem .75rem; border-radius: .4rem; color: var(--sf-text); font-size: var(--sf-fs-base); }
.sf-cmdk__item.is-active { background: rgba(var(--sf-accent-rgb), .18); color: var(--sf-text-strong); }
.sf-cmdk__item > i { color: var(--sf-accent); }
.sf-cmdk__group { color: var(--sf-text-muted); font-size: var(--sf-fs-sm); }
.sf-cmdk__empty { padding: .75rem; color: var(--sf-text-muted); text-align: center; }
@media (pointer: coarse) { .sf-cmdk__item { min-height: 44px; } }
</style>
