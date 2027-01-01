<!--
  UEX 價格地點列表（aUEC）：物品的購買／收購、船艦的遊戲內購買／租船共用這一個元件。
  ItemPriceDetail／VehiclePriceDetail 只是薄包裝（帶各自的 API 網址與區段），掛上去才查，查一次就好。
  後台用預設樣式（表格），玩家頁傳 player（蜂巢式下拉最內層 .sf-tree-leaf）。
  有給 name（物品／艦船名稱）的玩家頁列表可以勾選地點匯出 JSON（PlaceExportBar.vue，給航線規劃匯入比較）；收購不能勾。
  API 回應 data 是 { <section key>: [{ terminal, price, date_modified }] }。
-->
<template>
  <div>
    <div v-if="loading" class="small" :class="player ? 'sf-tree-info' : 'text-muted'">載入價格中…</div>
    <div v-else-if="failed" class="small text-warning">
      <i class="bi bi-exclamation-triangle me-1"></i>讀取價格失敗。
      <button type="button" class="btn btn-sm ms-1" :class="player ? 'btn-primary' : 'btn-link p-0'" @click="load">重試</button>
    </div>
    <template v-else>
      <div v-for="sec in sections" :key="sec.key" class="upl-section">
        <div :class="player ? 'sf-tree-info mb-1' : 'small fw-semibold mb-1'">
          {{ sec.label }}<template v-if="rowsOf(sec.key).length">（{{ rowsOf(sec.key).length }} 處）</template>
        </div>
        <div v-if="!rowsOf(sec.key).length" class="small" :class="player ? 'sf-tree-info' : 'text-muted'">
          {{ sec.empty }}
        </div>
        <template v-else-if="player">
          <div v-for="(r, i) in rowsOf(sec.key)" :key="i" class="sf-tree-leaf">
            <input v-if="canPick(sec)" type="checkbox" class="form-check-input mt-0 flex-shrink-0" :checked="picks.has(`${sec.key}:${i}`)"
              :aria-label="`勾選 ${locationLabel(r.terminal.name)}`" @change="picks.toggle(`${sec.key}:${i}`)">
            <span class="sf-tree-title">{{ fmtAuec(r.price) }}</span>
            <span>{{ locationLabel(r.terminal.name) }}</span>
            <span class="text-muted">{{ locationPathLabel(r.terminal.location) }}</span>
            <span v-if="r.date_modified" class="sf-tree-meta">更新 {{ fmtUexTime(r.date_modified) }}</span>
          </div>
        </template>
        <table v-else class="table table-sm mb-2 upl-table">
          <tbody>
            <tr v-for="(r, i) in rowsOf(sec.key)" :key="i">
              <td class="text-end text-nowrap" style="width: 9rem">{{ fmtAuec(r.price) }}</td>
              <td>{{ locationLabel(r.terminal.name) }}</td>
              <td class="text-muted">{{ locationPathFull(r.terminal.location) }}</td>
              <td class="text-muted text-nowrap text-end">{{ r.date_modified ? fmtUexTime(r.date_modified) : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <PlaceExportBar :state="picks" />
    </template>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import PlaceExportBar from '@/components/PlaceExportBar.vue'
import { usePlacePicks } from '@/composables/usePlacePicks'
import { fmtAuec, fmtUexTime, loadLocationZh, locationLabel, locationPathFull, locationPathLabel } from '@/utils/uexCommodity'

const props = defineProps({
  /** 價格 API 路徑（例如 /item/<uuid>/uex-prices） */
  url: { type: String, required: true },
  /** 要顯示的區段 [{ key, label, empty, pick }]，key 對到回應 data 的欄位；pick＝可以勾選匯出，值是接在名稱後面的字（購買是空字串） */
  sections: { type: Array, required: true },
  /** 帶身分的 fetch（後台 apiFetch、玩家頁 playerFetch） */
  fetcher: { type: Function, default: apiFetch },
  /** 玩家頁樣式（蜂巢式下拉最內層） */
  player: { type: Boolean, default: false },
  /** 名稱（匯出時標示在那裡買什麼）；沒給就不能勾選 */
  name: { type: String, default: '' },
})

const data = ref({})
const loading = ref(false)
const failed = ref(false)

function rowsOf(key) {
  return data.value[key] || []
}

const canPick = sec => props.player && !!props.name && sec.pick !== undefined
const picks = usePlacePicks(() => props.sections.filter(canPick).flatMap(sec => rowsOf(sec.key).map((r, i) => ({
  key: `${sec.key}:${i}`, picks: [{ terminal: r.terminal, name: props.name + sec.pick, price: r.price }] }))))

async function load() {
  picks.clear()
  loading.value = true
  failed.value = false
  const res = await props.fetcher(props.url)
  const body = res?.ok ? await res.json().catch(() => null) : null
  loading.value = false
  if (!body?.success) {
    failed.value = true
    return
  }
  const out = {}
  for (const sec of props.sections) out[sec.key] = body.data?.[sec.key] || []
  data.value = out
  // 商店（終端）名稱、地點路徑都查中文（「中文（英文）」，沒有中文只顯示英文）
  loadLocationZh(Object.values(out).flat().flatMap(r => [r.terminal?.name, ...(r.terminal?.location || [])]))
}

onMounted(load)
watch(() => props.url, load)
</script>

<style scoped>
.upl-section + .upl-section { margin-top: .5rem; }
.upl-table td { font-size: var(--sf-fs-xs); }
</style>
