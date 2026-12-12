<!--
  列表／區塊的狀態切換：載入中 → 讀取失敗（含「重試」）→ 沒有資料 → 預設 slot（內容）。
  文字統一：載入中「載入中…」、重試「重試」。
    <SfState :loading="loading" :error="error" :empty="!rows.length" @retry="load">
      <table>…</table>
    </SfState>
  列表第一次載入可以加 :skeleton="6"（幾列骨架）取代「載入中…」。
-->
<template>
  <!-- skeleton＝列數：載入中顯示幾列骨架（列表第一次載入用，版面不會從一行字跳成整張表） -->
  <div v-if="loading && skeleton" class="sf-skel" role="status" aria-live="polite" :aria-label="loadingText">
    <div v-for="n in skeleton" :key="n" class="sf-skel__row" aria-hidden="true">
      <span class="sf-skel__bar sf-skel__bar--name"></span><span class="sf-skel__bar"></span><span class="sf-skel__bar sf-skel__bar--short"></span>
    </div>
  </div>
  <div v-else-if="loading" class="sf-state sf-state--loading" role="status" aria-live="polite">
    <span class="spinner-border spinner-border-sm" aria-hidden="true"></span>{{ loadingText }}
  </div>
  <div v-else-if="error" class="sf-state sf-state--error" role="alert">
    <span class="sf-state__msg">{{ error }}</span>
    <button type="button" class="btn btn-sm btn-primary" @click="$emit('retry')">
      <i class="bi bi-arrow-clockwise me-1"></i>重試
    </button>
  </div>
  <div v-else-if="empty" class="sf-state sf-state--empty">{{ emptyText }}</div>
  <slot v-else />
</template>

<script setup>
defineProps({
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  empty: { type: Boolean, default: false },
  emptyText: { type: String, default: '沒有資料' },
  loadingText: { type: String, default: '載入中…' },
  /** 載入中顯示幾列骨架；0＝用一般的「載入中…」 */
  skeleton: { type: Number, default: 0 },
})
defineEmits(['retry'])
</script>

<style scoped>
.sf-state {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: .5rem;
  padding: 1.25rem 1rem; text-align: center; color: var(--bs-secondary-color);
}
.sf-state--error .sf-state__msg { color: rgb(var(--bs-danger-rgb)); }
.sf-skel { border: 1px solid var(--bs-border-color); border-radius: var(--bs-border-radius); overflow: hidden; }
.sf-skel__row { display: flex; gap: 1rem; align-items: center; padding: .85rem 1rem; border-top: 1px solid var(--bs-border-color); }
.sf-skel__row:first-child { border-top: 0; }
.sf-skel__bar { flex: 1 1 0; height: .85rem; border-radius: .3rem; background: var(--bs-border-color); opacity: .55;
  animation: sf-skel-pulse 1.4s ease-in-out infinite; }
.sf-skel__bar--name { flex-grow: 2.5; }
.sf-skel__bar--short { flex-grow: .6; }
@keyframes sf-skel-pulse { 50% { opacity: .25; } }
@media (prefers-reduced-motion: reduce) { .sf-skel__bar { animation: none; } }
</style>
