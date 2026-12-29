<!--
  玩家頁資料列「更多」裡的「其他來源資料」按鈕＋跳出視窗（資料庫 › 物品、艦船）：
  多來源合併時畫面照來源優先順序（預設 Wiki 優先），沒採用的其他來源的值存在 _merge.values；
  物品另外列出同名、被藏起來的其他來源物品（砲塔版、測試版…，src/models/visibility.py「與 Wiki 同名」）。
  後端 GET /item/sources/<item|vehicle>/<id>（src/source_merge.py sources_of）；列表的 has_alt 為真才出現按鈕。
-->
<template>
  <button type="button" class="btn btn-sm btn-info" :aria-label="`${name} 的其他來源資料`" aria-haspopup="dialog" @click.stop="show">
    <i class="bi bi-layers me-1"></i>其他來源資料</button>
  <!-- 第一次按才掛上視窗（列表每列都有按鈕，不先建一堆隱藏的視窗） -->
  <Teleport v-if="mounted" to="body">
    <div class="scifi-page sdb-host">
      <SfModal :id="uid" v-model:open="open" :title="`${name} · 其他來源資料`" icon="bi bi-layers" width="860px">
        <SfState :loading="loading" :error="error" :empty="!loading && !error && !fields.length && !sameName.length"
          empty-text="沒有其他來源的資料。" @retry="load">
          <div v-if="fields.length" class="sdb-section">
            <h4 class="sdb-h">各來源的數值<span class="sdb-note">畫面採用標 ✓ 的來源</span></h4>
            <table class="table table-sm sf-stack mb-0">
              <thead><tr><th>欄位</th><th v-for="s in sourceCols" :key="s.key">{{ s.label }}</th></tr></thead>
              <tbody>
                <tr v-for="f in fields" :key="f.field" :class="{ 'sdb-diff': f.differs }">
                  <td class="sf-stack__title fw-semibold">{{ f.label }}<span v-if="f.differs" class="sf-chip sf-chip--warn ms-1 mb-0">不同</span></td>
                  <td v-for="s in sourceCols" :key="s.key" :data-label="s.label">
                    <template v-if="valueOf(f, s.key) !== undefined">
                      <span :class="{ 'fw-semibold': f.used === s.key }">{{ fmtField(f.field, valueOf(f, s.key), s.key) }}</span>
                      <i v-if="f.used === s.key" class="bi bi-check2 ms-1" title="畫面採用"></i>
                    </template>
                    <span v-else class="text-muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="sameName.length" class="sdb-section">
            <h4 class="sdb-h">同名的其他來源物品<span class="sdb-note">以 Wiki 那筆為主，這些不另外列出</span></h4>
            <ul class="sdb-list">
              <li v-for="s in sameName" :key="s._id" class="sdb-item">
                <div class="fw-semibold">{{ s.name_zh || s.name }}<span v-if="s.name_zh" class="sf-name__en">{{ s.name }}</span>
                  <span class="sf-chip ms-1 mb-0">{{ s.source_label }}</span></div>
                <div v-if="s.class_name" class="sdb-meta">{{ s.class_name }}</div>
                <div class="sdb-meta">{{ metaOf(s) }}</div>
              </li>
            </ul>
          </div>
        </SfState>
      </SfModal>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'
import SfModal from '@/components/SfModal.vue'
import SfState from '@/components/SfState.vue'
import { getJson } from '@/utils/getJson'
import { itemTypeLabel } from '@/utils/itemType'
import { fmtAuec } from '@/utils/uexCommodity'
import { manufacturerShort } from '@/utils/vehicle'

const props = defineProps({
  fetcher: { type: Function, required: true },
  /** item／vehicle */
  kind: { type: String, required: true },
  docId: { type: String, required: true },
  name: { type: String, default: '' },
})

const uid = `sdb-${Math.random().toString(36).slice(2, 8)}`
const open = ref(false)
const mounted = ref(false)
const loading = ref(false)
const error = ref('')
const fields = ref([])
const sameName = ref([])
let loaded = false

// 欄位表的來源欄：照第一次出現的順序（也就是優先順序）
const sourceCols = computed(() => {
  const seen = new Map()
  for (const f of fields.value) for (const v of f.values) if (!seen.has(v.source)) seen.set(v.source, v.label)
  return [...seen].map(([key, label]) => ({ key, label }))
})
const valueOf = (f, src) => f.values.find(v => v.source === src)?.value
const fmt = v => (typeof v === 'number' ? v.toLocaleString('en-US', { maximumFractionDigits: 3 }) : String(v))
// 類型、子類型、廠商有中文顯示中文（數字照原樣）
function fmtField(field, v, src) {
  if (typeof v !== 'string' || !v) return fmt(v)
  if (field === 'type') return itemTypeLabel(v)
  if (field === 'sub_type') return itemTypeLabel('', v)
  if (field === 'manufacturer_name') {
    // 廠商中文以代碼查：用同一個來源的廠商代碼
    const code = fields.value.find(x => x.field === 'manufacturer_code')
    return manufacturerShort(v, code ? valueOf(code, src) : '')
  }
  return v
}
function metaOf(s) {
  return [itemTypeLabel(s.type, s.sub_type), s.size != null ? `S${s.size}` : '', s.grade ? `等級 ${s.grade}` : '',
    s.manufacturer_name ? manufacturerShort(s.manufacturer_name, s.manufacturer_code) : '',
    s.uex_price?.buy_min ? `${fmtAuec(s.uex_price.buy_min)} 起` : ''].filter(Boolean).join(' · ')
}

async function load() {
  loading.value = true
  error.value = ''
  const { ok, data, message } = await getJson(props.fetcher,
    `/item/sources/${props.kind}/${encodeURIComponent(props.docId)}`, undefined, '讀取其他來源資料失敗')
  loading.value = false
  if (!ok) { error.value = message; return }
  fields.value = data.fields || []
  sameName.value = data.same_name || []
  loaded = true
}
async function show() {
  // 先掛上視窗、下一輪再打開：SfModal 的 useSheet 要看到「關 → 開」才會把焦點移進視窗、接 Esc
  if (!mounted.value) {
    mounted.value = true
    await nextTick()
  }
  open.value = true
  if (!loaded) load()
}
</script>

<style scoped>
.sdb-section + .sdb-section { margin-top: 1.25rem; }
.sdb-h { font-size: var(--sf-fs-md); font-weight: 700; margin-bottom: .5rem; }
.sdb-note { font-size: var(--sf-fs-sm); font-weight: 400; color: var(--sf-text-muted); margin-left: .5rem; }
.sdb-diff > td { background: rgba(var(--bs-warning-rgb), .08); }
.sdb-list { list-style: none; margin: 0; padding: 0; }
.sdb-item { padding: .5rem 0; border-bottom: 1px solid var(--sf-border); }
.sdb-item:last-child { border-bottom: 0; }
.sdb-meta { font-size: var(--sf-fs-sm); color: var(--sf-text-muted); }
</style>
