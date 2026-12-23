<!--
  工具箱 › 聲望追蹤器（T1–T4，不用登入）：遊戲裡聲望畫面只給「階級＋進度條」，看不到分數。
  1. 選勢力（有好幾種聲望時再選種類）、選目前所在的階級（階級表：GET /mission/factions/<id>/reputation）。
  2. 進度條：上傳或貼上聲望畫面的截圖，在圖上拖曳框住進度條，自動算填滿了幾 %（沿水平線比對亮度，門檻可微調）；
     也可以直接輸入 %。圖片只在瀏覽器裡用 canvas 算，不會上傳。
  3. 換算：這一階的 min_reputation 到下一階的 min_reputation × 進度 → 目前聲望、距離下一階還差多少、整體進度；
     最高階只顯示已達上限。也用這個勢力任務給的這種聲望平均值，估「再做幾個任務升階」。
  選過的勢力、種類、階級、進度記在這台瀏覽器。
-->
<template>
  <div class="sf-split">
    <div :class="[cardClass, 'sf-search', 'mb-3']">
      <div class="card-body">
        <div class="row g-2 align-items-end">
          <div class="col-12 col-md-6">
            <label class="form-label small fw-semibold mb-1" for="rt-faction">勢力</label>
            <AutocompleteField id="rt-faction" v-model="factionQuery" :search="searchFactions" :get-label="factionName"
              :min-chars="0" :debounce-ms="0" aria-label="勢力" placeholder="輸入勢力名稱（中英文皆可）"
              @select="f => { factionId = f?._id || '' }" />
          </div>
          <div v-if="scopes.length > 1" class="col-12 col-md-6">
            <span class="form-label small fw-semibold mb-1 d-block">聲望種類</span>
            <SfChoice id="rt-scope" :model-value="String(scopeIndex)" required label="聲望種類"
              :options="scopes.map((sc, i) => ({ value: String(i), label: scopeLabel(sc.scope) }))"
              @update:model-value="v => { scopeIndex = Number(v); rankIndex = -1 }" />
          </div>
        </div>

        <SfState :loading="loading" :error="loadError" :empty="!!factionId && !loading && !loadError && !ranks.length"
          empty-text="這個勢力沒有聲望階級資料。" @retry="loadFaction(factionId)">
          <template v-if="ranks.length">
            <span class="form-label small fw-semibold mt-3 mb-1 d-block">目前階級</span>
            <div class="rt-ranks" role="group" aria-label="目前階級">
              <button v-for="(r, i) in ranks" :key="i" type="button" class="btn btn-sm btn-subtab rt-rank"
                :class="{ active: rankIndex === i }" :aria-pressed="rankIndex === i ? 'true' : 'false'" @click="rankIndex = i">
                <span class="rt-rank__no">{{ i }}</span>{{ rankLabel(r.name) }}
                <span class="rt-rank__min">{{ fmtInt(r.min_reputation) }}</span>
              </button>
            </div>
          </template>
        </SfState>

        <div class="row g-2 align-items-end mt-2">
          <div class="col-12 col-md-4">
            <label class="form-label small fw-semibold mb-1" for="rt-pct">進度條</label>
            <div class="input-group input-group-sm">
              <input id="rt-pct" v-model.number="pct" type="number" min="0" max="100" step="0.1" class="form-control" placeholder="0">
              <span class="input-group-text">%</span>
            </div>
          </div>
          <div class="col-12 col-md-8 d-flex flex-wrap gap-2">
            <label class="btn btn-sm btn-primary mb-0 rt-upload">
              <i class="bi bi-upload me-1" aria-hidden="true"></i>上傳截圖
              <input type="file" accept="image/*" class="visually-hidden" @change="onFile">
            </label>
            <button v-if="img" type="button" class="btn btn-sm btn-secondary" @click="clearImage"><i class="bi bi-x-lg me-1"></i>移除截圖</button>
          </div>
        </div>
      </div>
    </div>

    <div>
      <!-- 截圖：拖曳框住進度條（不上傳，canvas 在瀏覽器裡算） -->
      <div v-if="img" :class="[cardClass, 'mb-3']">
        <div class="card-body">
          <div class="d-flex flex-wrap align-items-center gap-3 mb-2">
            <span class="small text-muted">拖曳框住進度條</span>
            <label class="small d-flex align-items-center gap-2 mb-0" for="rt-th">門檻
              <input id="rt-th" v-model.number="threshold" type="range" min="10" max="90" step="1" class="form-range rt-th">
              <span class="rt-th__val">{{ threshold }}</span>
            </label>
            <span v-if="detected != null" class="sf-chip sf-chip--accent mb-0">讀到 {{ fmtPct(detected) }}</span>
          </div>
          <div class="rt-canvas-wrap">
            <canvas ref="canvasEl" class="rt-canvas" @pointerdown="onDown" @pointermove="onMove" @pointerup="onUp"
              @pointercancel="onUp" aria-label="聲望截圖，拖曳框住進度條"></canvas>
          </div>
        </div>
      </div>
      <div v-else :class="[cardClass, 'mb-3', 'rt-drop']" tabindex="0" aria-label="貼上截圖（Ctrl+V）" @paste="onPaste">
        <div class="card-body text-center text-muted small">
          <i class="bi bi-clipboard me-1" aria-hidden="true"></i>也可以點這裡再按 Ctrl+V（⌘V）貼上截圖
        </div>
      </div>

      <!-- 換算結果 -->
      <div v-if="calc" :class="cardClass">
        <div class="card-body">
          <div class="rt-result">
            <div class="rt-stat">
              <span class="rt-stat__label">目前聲望</span>
              <span class="rt-stat__value">{{ fmtInt(calc.current) }}</span>
            </div>
            <div v-if="calc.next" class="rt-stat">
              <span class="rt-stat__label">距離「{{ rankLabel(calc.next.name) }}」</span>
              <span class="rt-stat__value">{{ fmtInt(calc.left) }}</span>
            </div>
            <div v-else class="rt-stat">
              <span class="rt-stat__label">階級</span>
              <span class="rt-stat__value">已達最高階</span>
            </div>
            <div class="rt-stat">
              <span class="rt-stat__label">整體進度</span>
              <span class="rt-stat__value">{{ fmtPct(calc.overall) }}</span>
            </div>
            <div v-if="calc.next && avgGain" class="rt-stat">
              <span class="rt-stat__label">再做幾個任務升階</span>
              <span class="rt-stat__value">約 {{ Math.ceil(calc.left / avgGain) }} 個</span>
              <span class="rt-stat__sub">任務平均 +{{ fmtInt(avgGain) }}（{{ gainCount }} 個任務）</span>
            </div>
          </div>
          <div class="rt-bar" role="img" :aria-label="`整體進度 ${fmtPct(calc.overall)}`">
            <span class="rt-bar__fill" :style="{ width: `${Math.min(100, calc.overall)}%` }"></span>
          </div>
          <div class="small text-muted mt-1">
            {{ rankLabel(calc.rank.name) }} {{ fmtInt(calc.rank.min_reputation) }}
            <template v-if="calc.next"> → {{ rankLabel(calc.next.name) }} {{ fmtInt(calc.next.min_reputation) }}</template>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AutocompleteField from '@/components/AutocompleteField.vue'
import SfChoice from '@/components/SfChoice.vue'
import SfState from '@/components/SfState.vue'
import { getJson } from '@/utils/getJson'
import { fmtInt } from '@/utils/mission'
import { loadTranslations, translate } from '@/utils/translations'
import { persistState, readStored } from '@/composables/useStoredState'
import { toast } from '@/utils/toast'
import { barPercent } from '@/utils/reputationBar'

const props = defineProps({
  fetcher: { type: Function, required: true },
  active: { type: Boolean, default: true },
  cardClass: { type: String, default: 'card' },
})

const STORAGE_KEY = 'sc_rep_tracker_v1'
const saved = readStored(STORAGE_KEY)
const factions = ref([])
const factionId = ref(typeof saved.factionId === 'string' ? saved.factionId : '')
const factionQuery = ref(typeof saved.factionQuery === 'string' ? saved.factionQuery : '')
const scopeIndex = ref(Number.isInteger(saved.scopeIndex) ? saved.scopeIndex : 0)
const rankIndex = ref(Number.isInteger(saved.rankIndex) ? saved.rankIndex : -1)
const pct = ref(typeof saved.pct === 'number' ? saved.pct : null)
const threshold = ref(50)
persistState(STORAGE_KEY, () => ({ factionId: factionId.value, factionQuery: factionQuery.value,
  scopeIndex: scopeIndex.value, rankIndex: rankIndex.value, pct: pct.value }))

const factionName = f => (f.name_zh ? `${f.name_zh}（${f.name}）` : (translate('faction', f.name) || f.name))
async function searchFactions(q) {
  const t = (q || '').trim().toLowerCase()
  return factions.value.filter(f => !t || [f.name, f.name_zh, translate('faction', f.name)]
    .some(x => (x || '').toLowerCase().includes(t)))
}
const scopeLabel = sc => (sc ? (translate('mission_type', sc) || sc) : '聲望')
const rankLabel = name => { const zh = translate('rep_rank', name); return zh && zh !== name ? `${zh}（${name}）` : name }
const fmtPct = v => `${(Math.round(v * 10) / 10).toLocaleString('zh-TW')}%`

// ── 勢力與階級表 ──
const data = ref(null)
const loading = ref(false)
const loadError = ref('')
let factionsLoaded = false
watch(() => props.active, async (on) => {
  if (!on || factionsLoaded) return
  factionsLoaded = true
  const r = await getJson(props.fetcher, '/mission/factions')
  if (r.ok) factions.value = r.data || []
  else factionsLoaded = false
}, { immediate: true })

async function loadFaction(id) {
  data.value = null
  loadError.value = ''
  if (!id) return
  loading.value = true
  const r = await getJson(props.fetcher, `/mission/factions/${encodeURIComponent(id)}/reputation`, undefined, '讀取聲望階級失敗')
  loading.value = false
  if (!r.ok) { loadError.value = r.message; return }
  data.value = r.data
  const sc = r.data.scopes || []
  loadTranslations('rep_rank', sc.flatMap(s => (s.ranks || []).map(x => x.name)))
  loadTranslations('mission_type', sc.map(s => s.scope).filter(Boolean))
  if (scopeIndex.value >= sc.length) scopeIndex.value = 0
}
let firstLoad = true
watch(factionId, (id) => {
  if (!firstLoad) { scopeIndex.value = 0; rankIndex.value = -1 }
  firstLoad = false
  loadFaction(id)
}, { immediate: true })

const scopes = computed(() => {
  const d = data.value
  if (!d) return []
  return (d.scopes?.length ? d.scopes : [{ scope: null, ranks: d.ranks || [] }]).filter(s => (s.ranks || []).length)
})
const ranks = computed(() => [...((scopes.value[scopeIndex.value] || scopes.value[0])?.ranks || [])]
  .sort((a, b) => (a.min_reputation || 0) - (b.min_reputation || 0)))

// 這種聲望：任務平均給多少（估再做幾個任務）
const gains = computed(() => {
  const d = data.value
  const sc = (scopes.value[scopeIndex.value] || scopes.value[0])?.scope
  if (!d) return []
  const all = [...ranks.value.flatMap(r => r.missions || []), ...(d.open || []), ...(d.unmatched || [])]
  const fid = d.faction?._id
  const out = []
  for (const m of all) {
    const g = (m.reputation_gained || []).find(x => x && (x.faction_uuid === fid) && (!sc || !x.scope || x.scope.toLowerCase() === sc.toLowerCase()))
    if (g && Number(g.amount) > 0) out.push(Number(g.amount))
  }
  return out
})
const gainCount = computed(() => gains.value.length)
const avgGain = computed(() => (gains.value.length ? gains.value.reduce((a, b) => a + b, 0) / gains.value.length : 0))

// ── 換算（T4）──
const calc = computed(() => {
  const list = ranks.value
  const rank = list[rankIndex.value]
  if (!rank) return null
  const next = list[rankIndex.value + 1] || null
  const p = Math.min(100, Math.max(0, Number(pct.value) || 0))
  const lo = rank.min_reputation || 0
  const current = next ? lo + (next.min_reputation - lo) * p / 100 : lo
  const top = list[list.length - 1].min_reputation || 0
  return { rank, next, current, left: next ? Math.max(0, next.min_reputation - current) : 0,
    overall: top > 0 ? Math.min(100, (current / top) * 100) : 100 }
})

// ── 截圖讀進度條（T2）：圖片只在瀏覽器裡畫到 canvas ──
const img = ref(null)
const canvasEl = ref(null)
const sel = ref(null)          // 圖片座標 { x0, y0, x1, y1 }
const detected = ref(null)
let dragging = false

function loadImageFile(file) {
  if (!file || !file.type?.startsWith('image/')) return toast('請選擇圖片檔', 'warning')
  const url = URL.createObjectURL(file)
  const im = new Image()
  im.onload = async () => {
    if (img.value?.src) URL.revokeObjectURL(img.value.src)
    img.value = im
    sel.value = null
    detected.value = null
    await nextTick()
    draw()
  }
  im.onerror = () => { URL.revokeObjectURL(url); toast('讀不了這張圖片', 'warning') }
  im.src = url
}
function onFile(e) { loadImageFile(e.target.files?.[0]); e.target.value = '' }
function onPaste(e) {
  const item = [...(e.clipboardData?.items || [])].find(x => x.type.startsWith('image/'))
  if (item) loadImageFile(item.getAsFile())
}
function clearImage() {
  if (img.value?.src) URL.revokeObjectURL(img.value.src)
  img.value = null
  sel.value = null
  detected.value = null
}
onBeforeUnmount(clearImage)

function draw() {
  const c = canvasEl.value, im = img.value
  if (!c || !im) return
  c.width = im.naturalWidth
  c.height = im.naturalHeight
  const g = c.getContext('2d')
  g.drawImage(im, 0, 0)
  const s = sel.value
  if (s) {
    const x = Math.min(s.x0, s.x1), y = Math.min(s.y0, s.y1)
    g.lineWidth = Math.max(2, im.naturalWidth / 400)
    g.strokeStyle = '#ffb347'
    g.strokeRect(x, y, Math.abs(s.x1 - s.x0), Math.abs(s.y1 - s.y0))
    if (detected.value != null) {
      g.strokeStyle = '#4cd964'
      const fx = x + Math.abs(s.x1 - s.x0) * detected.value / 100
      g.beginPath(); g.moveTo(fx, y - 4); g.lineTo(fx, y + Math.abs(s.y1 - s.y0) + 4); g.stroke()
    }
  }
}
function toImage(e) {
  const c = canvasEl.value
  const r = c.getBoundingClientRect()
  return { x: (e.clientX - r.left) * c.width / r.width, y: (e.clientY - r.top) * c.height / r.height }
}
function onDown(e) {
  if (!img.value) return
  dragging = true
  e.target.setPointerCapture?.(e.pointerId)
  const p = toImage(e)
  sel.value = { x0: p.x, y0: p.y, x1: p.x, y1: p.y }
  detected.value = null
  draw()
}
function onMove(e) {
  if (!dragging) return
  const p = toImage(e)
  sel.value = { ...sel.value, x1: p.x, y1: p.y }
  draw()
}
function onUp() {
  if (!dragging) return
  dragging = false
  analyze()
}
function analyze() {
  const s = sel.value, c = canvasEl.value
  if (!s || !c) return
  const x = Math.round(Math.min(s.x0, s.x1)), y = Math.round(Math.min(s.y0, s.y1))
  const w = Math.round(Math.abs(s.x1 - s.x0)), h = Math.round(Math.abs(s.y1 - s.y0))
  if (w < 8 || h < 1) { detected.value = null; draw(); return }
  // 重新畫一次原圖再取像素（不要取到框線）
  const g = c.getContext('2d', { willReadFrequently: true })
  g.drawImage(img.value, 0, 0)
  const { data: px } = g.getImageData(x, y, w, h)
  const v = barPercent(px, w, h, threshold.value / 100)
  detected.value = v
  if (v != null) pct.value = Math.round(v * 10) / 10
  else toast('看不出進度條的分界，請框小一點（只框進度條本身）或直接輸入 %', 'warning')
  draw()
}
watch(threshold, () => { if (sel.value) analyze() })
</script>

<style scoped>
.rt-ranks { display: flex; flex-wrap: wrap; gap: .35rem; }
.rt-rank { display: inline-flex; align-items: baseline; gap: .35rem; min-height: 36px; }
.rt-rank__no { font-weight: 700; opacity: .7; }
.rt-rank__min { font-size: var(--sf-fs-xs); opacity: .75; }
.rt-upload { cursor: pointer; }
.rt-th { width: 9rem; }
.rt-th__val { min-width: 2ch; }
.rt-canvas-wrap { overflow: auto; max-height: 70vh; }
.rt-canvas { display: block; max-width: 100%; height: auto; cursor: crosshair; touch-action: none; border-radius: .25rem; }
.rt-drop { cursor: pointer; border-style: dashed; }
.rt-drop:focus { outline: 2px solid var(--sf-accent); }
.rt-result { display: grid; grid-template-columns: repeat(auto-fill, minmax(12rem, 1fr)); gap: .75rem; margin-bottom: .75rem; }
.rt-stat { display: flex; flex-direction: column; padding: .6rem .75rem; border: 1px solid var(--sf-border); border-radius: .5rem; background: var(--sf-inset); }
.rt-stat__label { font-size: var(--sf-fs-sm); color: var(--sf-text-muted); }
.rt-stat__value { font-size: var(--sf-fs-xl); font-weight: 700; color: var(--sf-text-strong); }
.rt-stat__sub { font-size: var(--sf-fs-xs); color: var(--sf-text-muted); }
.rt-bar { height: 10px; border-radius: 5px; background: var(--sf-inset); border: 1px solid var(--sf-border); overflow: hidden; }
.rt-bar__fill { display: block; height: 100%; background: var(--sf-accent); }
@media (pointer: coarse) { .rt-rank { min-height: 44px; } }
</style>
