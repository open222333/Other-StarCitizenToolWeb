<!--
  表格用的狀態列（後台列表）：放在 <tbody> 裡，取代各頁手寫的「載入中／讀取失敗＋重試／沒有資料」三段 <tr>。
  依序判斷 載入中 → 讀取失敗（含「重試」）→ 沒有資料 → 預設 slot（資料列）；文字與 SfState 一致（「載入中…」「重試」）。
    <tbody>
      <SfStateRow :colspan="6" :loading="loading" :error="loadFailed ? '讀取紀錄失敗。' : ''"
        :empty="!rows.length" empty-text="尚無紀錄" @retry="load">
        <tr v-for="r in rows" :key="r._id">…</tr>
      </SfStateRow>
    </tbody>
-->
<template>
  <tr v-if="loading" class="sf-state-row">
    <td :colspan="colspan" class="text-center py-4 text-muted" role="status" aria-live="polite">
      <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>{{ loadingText }}
    </td>
  </tr>
  <tr v-else-if="error" class="sf-state-row">
    <td :colspan="colspan" class="text-center py-4" role="alert">
      <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ error }}</span>
      <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="$emit('retry')">重試</button>
    </td>
  </tr>
  <tr v-else-if="empty" class="sf-state-row">
    <td :colspan="colspan" class="text-center py-4 text-muted">{{ emptyText }}</td>
  </tr>
  <slot v-else />
</template>

<script setup>
defineProps({
  colspan: { type: [Number, String], required: true },
  loading: { type: Boolean, default: false },
  /** 讀取失敗的訊息；空字串＝沒有錯誤 */
  error: { type: String, default: '' },
  empty: { type: Boolean, default: false },
  emptyText: { type: String, default: '沒有資料' },
  loadingText: { type: String, default: '載入中…' },
})
defineEmits(['retry'])
</script>
