<!--
  後台「資料同步排程 › UEX 對應檢查」：UEX 的 uuid 沒填或填錯時，價格會不見或算到別的東西。
  「UEX 價格」同步後後端會整理一份（src/uex_check.py，GET /item/uex-check）：價格不見了、共用同一個 UUID、
  名稱與 UUID 不一致、有價格但對不到。點分類看清單；refreshKey 變了（UEX 同步完）就重讀。
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-3">
      <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
        <h6 class="fw-semibold mb-0">UEX 對應檢查</h6>
        <span v-if="data?.at" class="small text-muted ms-auto">{{ dateTime(data.at) }}</span>
      </div>
      <div v-if="loading && !data" class="text-muted small" role="status"><span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>載入中…</div>
      <div v-else-if="error" class="small" role="alert">
        <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ error }}</span>
        <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="load">重試</button>
      </div>
      <div v-else-if="!data?.at" class="small text-muted">下次「UEX 價格」同步後會有結果</div>
      <template v-else>
        <div class="sf-pills" role="group" aria-label="檢查項目">
          <button v-for="g in data.groups" :key="g.key" type="button" class="sf-pill" :class="{ active: openKey === g.key }"
            :aria-pressed="openKey === g.key ? 'true' : 'false'" :disabled="!g.total" @click="openKey = openKey === g.key ? '' : g.key">
            {{ g.label }}<span class="sf-pill__count">{{ g.total }}</span></button>
        </div>
        <div v-if="group" class="table-responsive uxc-list mt-2">
          <table class="table table-sm small align-middle mb-0">
            <thead><tr><th class="text-nowrap">種類</th><th>{{ openKey === 'lost' ? '名稱' : 'UEX 名稱' }}</th><th>狀況</th><th v-if="openKey !== 'lost'" class="text-end text-nowrap">最低價</th></tr></thead>
            <tbody>
              <template v-if="openKey === 'shared'">
                <template v-for="r in group.rows" :key="`${r.kind}-${r.uuid}`">
                  <tr v-for="x in r.rows" :key="x.uex_id">
                    <td class="text-nowrap">{{ KIND[r.kind] }}</td>
                    <td>{{ x.uex_name }}</td>
                    <td>{{ x.linked_name ? `算到 ${x.linked_name}` : '對不到' }}
                      <div class="text-muted font-monospace text-break">{{ r.uuid }}</div></td>
                    <td class="text-end text-nowrap">{{ fmtAuec(x.price) }}</td>
                  </tr>
                </template>
              </template>
              <tr v-for="r in openKey === 'shared' ? [] : group.rows" :key="`${r.kind}-${r.uex_id || r.id}`">
                <td class="text-nowrap">{{ KIND[r.kind] }}</td>
                <td>{{ r.name || r.uex_name || r.id }}</td>
                <td>
                  <template v-if="openKey === 'lost'">
                    <span class="badge me-1" :class="r.reason === 'link' ? 'bg-danger' : 'bg-secondary'">{{ r.reason === 'link' ? '對應變了' : 'UEX 沒有價格了' }}</span>
                    <span class="text-muted">{{ dateTime(r.since) }}</span>
                  </template>
                  <template v-else-if="openKey === 'mismatch'">
                    <span class="badge me-1" :class="r.fixed ? 'bg-success' : 'bg-warning text-dark'">{{ r.fixed ? '已改用名稱' : '仍照 UUID' }}</span>
                    UUID 是 {{ r.uuid_name }}，名稱是 {{ r.named_name }}
                  </template>
                  <template v-else>{{ r.uuid ? '主檔沒有這個 UUID' : 'UEX 沒填 UUID' }}</template>
                </td>
                <td v-if="openKey !== 'lost'" class="text-end text-nowrap">{{ fmtAuec(r.price) }}</td>
              </tr>
            </tbody>
          </table>
          <div v-if="group.total > group.rows.length" class="small text-muted mt-1">只列前 {{ group.rows.length }} 筆，共 {{ group.total }} 筆</div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { itemApi } from '@/api'
import { dateTime } from '@/utils/format'
import { fmtAuec } from '@/utils/uexCommodity'

const props = defineProps({
  /** UEX 上次同步完成的時間；變了就重讀 */
  refreshKey: { type: String, default: '' },
})
const KIND = { vehicle: '艦船', item: '物品' }

const data = ref(null)
const loading = ref(false)
const error = ref('')
const openKey = ref('')
const group = computed(() => data.value?.groups?.find(g => g.key === openKey.value && g.total) || null)

let seq = 0
async function load() {
  const mine = ++seq
  loading.value = true
  const res = await itemApi.uexCheck()
  const body = res ? await res.json().catch(() => null) : null
  if (mine !== seq) return
  loading.value = false
  error.value = res?.ok && body?.success ? '' : (body?.message || '讀取檢查結果失敗。')
  if (!error.value) data.value = body.data
}
watch(() => props.refreshKey, load, { immediate: true })
</script>

<style scoped>
.uxc-list { max-height: 24rem; overflow-y: auto; }
</style>
