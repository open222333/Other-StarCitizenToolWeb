<!--
  「欄位」按鈕＋浮出面板：選列表要顯示哪些欄位（composables/useColumns.js 登記的列表，key＝資料庫分頁的網址前綴）。
  目前分頁的列表沒有登記就不顯示按鈕。按鈕上的數字＝藏起來的欄位數。
-->
<template>
  <div v-if="entry && options.length" ref="rootEl" class="colp">
    <button type="button" class="btn btn-sm btn-info" :aria-expanded="open ? 'true' : 'false'" aria-haspopup="true"
      aria-label="顯示的欄位" @click="open = !open">
      <i class="bi bi-layout-three-columns me-1" aria-hidden="true"></i><span class="sf-btn-text">欄位</span>
      <span v-if="hiddenCount" class="colp__count">{{ hiddenCount }}</span>
    </button>
    <div v-if="open" class="sf-popover colp__panel" role="group" aria-label="顯示的欄位">
      <div class="sf-pills">
        <button v-for="d in options" :key="d.key" type="button" class="sf-pill" :class="{ active: entry.show(d.key) }"
          :aria-pressed="entry.show(d.key) ? 'true' : 'false'" @click="entry.setShown(d.key, !entry.show(d.key))">{{ d.label }}</button>
      </div>
      <div class="colp__foot">
        <button type="button" class="btn btn-sm btn-warning" :disabled="!hiddenCount" @click="entry.reset()">全部顯示</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { columnRegistry } from '@/composables/useColumns'

const props = defineProps({
  /** 列表的 key（資料庫分頁的網址前綴，例如 di_） */
  listKey: { type: String, default: '' },
})

const open = ref(false)
const rootEl = ref(null)
const entry = computed(() => (props.listKey ? columnRegistry[props.listKey] : null))
const options = computed(() => (entry.value?.defs.value || []).filter(d => !d.locked))
const hiddenCount = computed(() => options.value.filter(d => !entry.value.show(d.key)).length)
watch(() => props.listKey, () => { open.value = false })

function onDoc(e) { if (open.value && rootEl.value && !rootEl.value.contains(e.target)) open.value = false }
function onKey(e) { if (e.key === 'Escape') open.value = false }
onMounted(() => { document.addEventListener('click', onDoc); document.addEventListener('keydown', onKey) })
onBeforeUnmount(() => { document.removeEventListener('click', onDoc); document.removeEventListener('keydown', onKey) })
</script>

<style scoped>
.colp { position: relative; display: inline-block; }
.colp__count { display: inline-block; margin-left: .35rem; padding: 0 .4rem; border-radius: 999px; font-size: var(--sf-fs-xs);
  background: rgba(var(--sf-accent-2-rgb), .35); color: var(--sf-text-strong); }
.colp__panel { position: absolute; right: 0; top: calc(100% + .35rem); z-index: 30; width: min(26rem, 90vw); padding: .75rem;
  background: var(--bs-body-bg); border: 1px solid var(--bs-border-color); border-radius: .5rem;
  box-shadow: var(--sf-popover-shadow, 0 .5rem 1rem rgba(0, 0, 0, .15)); }
.colp__foot { display: flex; justify-content: flex-end; margin-top: .6rem; }
</style>
