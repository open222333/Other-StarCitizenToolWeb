<!--
  艦長室 › 艦隊「勾選設定標籤」的操作列（MyFleetPane.vue 用；狀態與送出在 composables/useMyFleet.js）：
  勾了幾款／幾艘、全選符合條件的、清除勾選；選一個標籤（內建、用過的）或輸入新的，按「加上標籤」「移除標籤」
  套用到勾選的每一艘（其他標籤不動）；「完成」結束勾選。
-->
<template>
  <div class="card scifi-card ftb mb-3" role="region" aria-label="勾選設定標籤">
    <div class="card-body py-3">
      <div class="ftb__head">
        <span class="fw-semibold"><i class="bi bi-tags me-1" aria-hidden="true"></i>勾選設定標籤</span>
        <span class="sf-chip mb-0">已勾選 {{ pickedCount }} 款、{{ shipCount }} 艘</span>
        <button type="button" class="btn btn-sm btn-info" :disabled="!filteredCount || allPicked" @click="$emit('select-all')">
          <i class="bi bi-check2-all me-1"></i>全選{{ hasFilter ? '符合條件的' : '' }} {{ filteredCount }} 款</button>
        <button type="button" class="btn btn-sm btn-secondary" :disabled="!pickedCount" @click="$emit('clear')">
          <i class="bi bi-x-lg me-1"></i>清除勾選</button>
        <button type="button" class="btn btn-sm btn-primary ms-auto" @click="$emit('done')">
          <i class="bi bi-check-lg me-1"></i>完成</button>
      </div>
      <div class="ftb__tags">
        <span class="form-label small mb-1 d-block">標籤</span>
        <SfChoice id="ftb-tag" v-model="picked" :options="options" label="標籤" />
        <input v-model="draft" type="text" class="form-control form-control-sm ftb__input" :maxlength="maxLen"
          placeholder="或輸入新標籤" aria-label="新標籤" autocomplete="off" @keydown.enter.prevent="apply('add')">
      </div>
      <div class="ftb__actions">
        <button type="button" class="btn btn-sm btn-success" :disabled="!ready" @click="apply('add')">
          <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
          <i v-else class="bi bi-plus-lg me-1"></i>加上標籤</button>
        <button type="button" class="btn btn-sm btn-danger" :disabled="!ready" @click="apply('remove')">
          <i class="bi bi-dash-lg me-1"></i>移除標籤</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import SfChoice from '@/components/SfChoice.vue'

const props = defineProps({
  /** 標籤選項 [{ value, label }]（內建＋用過的） */
  options: { type: Array, default: () => [] },
  pickedCount: { type: Number, default: 0 },
  shipCount: { type: Number, default: 0 },
  /** 目前列表（篩選後）有幾款、是不是全勾了 */
  filteredCount: { type: Number, default: 0 },
  allPicked: { type: Boolean, default: false },
  hasFilter: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
  maxLen: { type: Number, default: 20 },
})
const emit = defineEmits(['apply', 'select-all', 'clear', 'done'])

// 選一個現有標籤，或輸入新的（兩者互斥：輸入時取消選擇）
const picked = ref('')
const draft = ref('')
watch(draft, v => { if (v.trim()) picked.value = '' })
watch(picked, v => { if (v) draft.value = '' })
const tag = computed(() => draft.value.trim().replace(/\s+/g, ' ') || picked.value)
const ready = computed(() => !!tag.value && props.pickedCount > 0 && !props.busy)

function apply(action) {
  if (!ready.value) return
  emit('apply', { tag: tag.value, action })
  draft.value = ''
}
</script>

<style scoped>
.ftb { border-color: rgba(var(--bs-info-rgb), .6); }
.ftb__head { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; margin-bottom: .75rem; }
.ftb__tags { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
.ftb__tags .form-label { flex-basis: 100%; }
.ftb__input { max-width: 14rem; }
.ftb__actions { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .75rem; }
</style>
