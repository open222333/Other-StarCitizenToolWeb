<!--
  後台「資料同步排程 › 對接來源檢查」：每次同步後端都會跟上一次比對上游每個欄位（src/source_watch.py，GET /item/source-watch）。
  一個來源一列：筆數、版本、變動數（紅＝要處理：欄位不見、型別變了、值變空、即將移除、筆數變少；灰＝新欄位、新分類值、版本），
  展開看變動（留 30 天）與「有資料但沒讀」的欄位。refreshKey 變了（有項目同步完）就重讀。
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-3">
      <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
        <h6 class="fw-semibold mb-0">對接來源檢查</h6>
        <SfToggle v-if="rows?.length" v-model="changedOnly" class="ms-auto">只看有變動</SfToggle>
      </div>
      <div v-if="loading && !rows" class="text-muted small" role="status"><span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>載入中…</div>
      <div v-else-if="error" class="small" role="alert">
        <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ error }}</span>
        <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="load">重試</button>
      </div>
      <div v-else-if="!rows?.length" class="small text-muted">下次同步後會有結果</div>
      <div v-else-if="!shown.length" class="small text-muted">最近 30 天沒有變動</div>
      <div v-else class="table-responsive swc-list">
        <table class="table table-sm small align-middle mb-0">
          <thead><tr><th>來源</th><th class="text-end">筆數</th><th class="d-none d-md-table-cell">版本</th><th>變動</th><th class="text-nowrap d-none d-md-table-cell">檢查時間</th></tr></thead>
          <tbody>
            <template v-for="r in shown" :key="r.key">
              <tr class="swc-row" role="button" tabindex="0" :aria-expanded="openKey === r.key ? 'true' : 'false'"
                @click="toggle(r)" @keydown.enter.self="toggle(r)" @keydown.space.self.prevent="toggle(r)">
                <td><i class="bi me-1 text-muted" :class="openKey === r.key ? 'bi-chevron-down' : 'bi-chevron-right'" aria-hidden="true"></i>{{ r.source }}
                  <span class="text-muted font-monospace">{{ r.resource }}</span></td>
                <td class="text-end">{{ fmtInt(r.count) }}</td>
                <td class="d-none d-md-table-cell">{{ r.version || '—' }}</td>
                <td>
                  <span v-if="r.urgent" class="badge bg-danger me-1">{{ r.urgent }} 項要看</span>
                  <span v-if="r.changes.length > r.urgent" class="badge bg-secondary">{{ r.changes.length - r.urgent }} 項其他</span>
                  <span v-if="!r.changes.length" class="text-muted">—</span>
                </td>
                <td class="text-nowrap text-muted d-none d-md-table-cell">{{ dateTime(r.at) }}</td>
              </tr>
              <tr v-if="openKey === r.key">
                <td colspan="5" class="swc-detail">
                  <div class="d-md-none text-muted py-1">{{ [r.version, dateTime(r.at)].filter(Boolean).join(' · ') }}</div>
                  <div v-for="(c, i) in r.changes" :key="i" class="py-1">
                    <span class="badge me-1" :class="c.urgent ? 'bg-danger' : 'bg-secondary'">{{ c.label }}</span>
                    <span v-if="c.field" class="font-monospace me-1">{{ c.field }}</span>
                    <span class="text-break">{{ c.detail }}</span>
                    <span class="text-muted ms-1">{{ dateTime(c.at) }}</span>
                  </div>
                  <div v-if="!r.changes.length" class="text-muted py-1">最近 30 天沒有變動</div>
                  <details v-if="r.unread.length" class="mt-1">
                    <summary>有資料但沒讀的欄位（{{ r.unread.length }}）</summary>
                    <div class="mt-1"><span v-for="u in r.unread" :key="u.field" class="badge text-bg-light border me-1 mb-1 fw-normal">
                      <span class="font-monospace">{{ u.field }}</span> {{ fmtInt(u.filled) }}</span></div>
                  </details>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { itemApi } from '@/api'
import SfToggle from '@/components/SfToggle.vue'
import { dateTime, int as fmtInt } from '@/utils/format'

const props = defineProps({
  /** 最近一次同步完成的時間；變了就重讀 */
  refreshKey: { type: String, default: '' },
})

const rows = ref(null)
const loading = ref(false)
const error = ref('')
const changedOnly = ref(false)
const openKey = ref('')
const shown = computed(() => (rows.value || []).filter(r => !changedOnly.value || r.changes.length))
const toggle = (r) => { openKey.value = openKey.value === r.key ? '' : r.key }

let seq = 0
async function load() {
  const mine = ++seq
  loading.value = true
  const res = await itemApi.sourceWatch()
  const body = res ? await res.json().catch(() => null) : null
  if (mine !== seq) return
  loading.value = false
  error.value = res?.ok && body?.success ? '' : (body?.message || '讀取檢查結果失敗。')
  if (!error.value) rows.value = body.data
}
watch(() => props.refreshKey, load, { immediate: true })
</script>

<style scoped>
.swc-list { max-height: 32rem; overflow-y: auto; }
.swc-row { cursor: pointer; }
.swc-detail { background: var(--bs-tertiary-bg); }
</style>
