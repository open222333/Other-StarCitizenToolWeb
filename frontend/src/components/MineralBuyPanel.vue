<!--
  礦物的購買地點：礦物關聯到的 UEX 商品（精煉品 uex.id、原礦 uex.raw_id）各自哪裡買得到
  （GET /player/commodities/buy-locations），價格低的在前、先列 5 處，可以展開全部。
  資料庫「礦物」的「買賣價格」視窗下半部用；收購（售價）見 components/MineralSellPanel.vue（跟礦物回波同一份）。
  可以勾選地點匯出 JSON（PlaceExportBar.vue，給航線規劃匯入比較）；名稱用 name（礦物名稱）＋區塊標題。
  掛上去才查。地點顯示「中文（英文）」。
-->
<template>
  <div>
    <p v-if="!sections.length" class="small text-muted mb-0">這種礦物還沒對應到 UEX 商品，沒有價格資料。</p>
    <div v-for="s in sections" :key="s.id" class="mp-sec">
      <div class="mp-head">{{ s.label }}<span v-if="s.code" class="sf-chip sf-chip--accent ms-1">{{ s.code }}</span></div>
      <div class="mp-side">
        <div class="mp-side__t">購買價（每 SCU）
          <span v-if="rows[s.id]" class="small text-muted fw-normal ms-1">{{ rows[s.id].length }} 處</span></div>
        <div v-if="!rows[s.id]" class="small text-muted"><span class="spinner-border spinner-border-sm me-1"></span>載入中…</div>
        <div v-else-if="!rows[s.id].length" class="small text-muted">沒有終端販售</div>
        <template v-else>
          <div v-for="r in shown(s.id)" :key="r.key" class="mp-row">
            <input type="checkbox" class="form-check-input mt-0 flex-shrink-0" :checked="picks.has(`${s.id}:${r.key}`)"
              :aria-label="`勾選 ${locationLabel(r.name)}`" @change="picks.toggle(`${s.id}:${r.key}`)">
            <span class="mp-row__p">{{ fmtAuec(r.price) }}</span>
            <span class="min-w-0 text-truncate">{{ locationLabel(r.name) }}<span v-if="r.place && !r.name.includes(r.place)" class="text-muted ms-1">{{ locationLabel(r.place) }}</span></span>
            <span v-if="r.system" class="sf-chip ms-auto">{{ locationLabel(r.system) }}</span>
          </div>
          <button v-if="rows[s.id].length > PREVIEW" type="button" class="btn btn-sm btn-secondary mt-1"
            @click="expanded[s.id] = !expanded[s.id]">{{ expanded[s.id] ? '收起' : `顯示全部 ${rows[s.id].length} 處` }}</button>
        </template>
      </div>
    </div>
    <PlaceExportBar :state="picks" />
  </div>
</template>

<script setup>
import { computed, reactive, watch } from 'vue'
import PlaceExportBar from '@/components/PlaceExportBar.vue'
import { usePlacePicks } from '@/composables/usePlacePicks'
import { getJson as fetchJson } from '@/utils/getJson'
import { fmtAuec, loadLocationZh, locationLabel } from '@/utils/uexCommodity'

const props = defineProps({
  /** 礦床成分的 uex：{ id, code, raw_id, raw_code, is_raw }；label＝區塊標題（不給就是「原礦」／「精煉品」，願望清單的貨物給商品名稱） */
  uex: { type: Object, default: null },
  fetcher: { type: Function, required: true },
  /** 礦物名稱（勾選匯出時標示買什麼）；願望清單的貨物名稱已經在 uex.label */
  name: { type: String, default: '' },
})
const PREVIEW = 5
const sections = computed(() => {
  const u = props.uex
  if (!u) return []
  const out = []
  if (u.id) out.push({ id: String(u.id), label: u.label || (u.is_raw ? '原礦' : '精煉品'), code: u.code })
  if (u.raw_id && String(u.raw_id) !== String(u.id)) out.push({ id: String(u.raw_id), label: '原礦', code: u.raw_code })
  return out
})
const rows = reactive({})        // commodity id → rows（undefined＝載入中）
const expanded = reactive({})
const shown = id => (expanded[id] ? rows[id] : rows[id].slice(0, PREVIEW))

const picks = usePlacePicks(() => sections.value.flatMap(s => (rows[s.id] || []).map(r => ({
  key: `${s.id}:${r.key}`,
  picks: [{ terminal: r.terminal, name: props.name ? `${props.name}（${s.label}）` : s.label, price: r.price }] }))))

async function load() {
  await Promise.all(sections.value.map(async ({ id }) => {
    const { data } = await fetchJson(props.fetcher, `/player/commodities/buy-locations?id=${encodeURIComponent(id)}`)
    rows[id] = (data?.locations || []).map(l => ({
      key: l.terminal?.id || l.terminal?.name, name: l.terminal?.name || '—', place: l.terminal?.place,
      system: l.terminal?.star_system, terminal: l.terminal, price: l.items?.[0]?.price_buy,
    })).sort((a, b) => (a.price ?? Infinity) - (b.price ?? Infinity))
    loadLocationZh(rows[id].flatMap(r => [r.name, r.place, r.system]))
  }))
}
watch(() => props.uex, load, { immediate: true })
</script>

<style scoped>
.mp-sec + .mp-sec { margin-top: .75rem; }
.mp-head { font-weight: 700; color: var(--sf-text-strong); margin-bottom: .35rem; }
.mp-side { padding: .5rem .65rem; border: 1px solid var(--sf-border); border-radius: .4rem; }
.mp-side__t { font-weight: 600; font-size: var(--sf-fs-sm); margin-bottom: .25rem; }
.mp-row { display: flex; align-items: center; gap: .6rem; padding: .2rem 0; font-size: var(--sf-fs-sm); border-top: 1px solid var(--sf-border); }
.mp-row__p { flex: none; min-width: 6.5rem; font-weight: 700; color: var(--sf-text-strong); font-variant-numeric: tabular-nums; }
.min-w-0 { min-width: 0; }
</style>
