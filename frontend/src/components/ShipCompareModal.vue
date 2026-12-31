<!--
  資料庫 › 艦船的「比較」視窗（composables/useShipCompare.js 的清單，最多 4 艘）：
  一艘一欄，列出圖、廠商、角色、尺寸、載員、載貨、質量、價格，再加上解包船體數值
  （GET /item/vehicles/<uuid>/stats，跟 VehicleStatsPanel 同一份資料：船體／裝甲 HP、護盾、飛行、燃料、尺寸、預設火力）。
  數字列標出最好的那艘（價格越低越好，其他越高越好）；「只看不同」藏起每艘都一樣的列。
  v-model:open 控制開關；每欄可以移除，也可以全部清除。
-->
<template>
  <Teleport to="body">
    <SfModal id="ship-compare" :open="open" title="艦船比較" icon="bi bi-distribute-horizontal" width="1280px"
      @update:open="v => emit('update:open', v)">
      <template #head>
        <SfToggle v-model="diffOnly" class="ms-3">只看不同</SfToggle>
        <button v-if="ships.length" type="button" class="btn btn-sm btn-warning ms-2" @click="clear">
          <i class="bi bi-eraser me-1"></i>清除</button>
      </template>
      <div v-if="!ships.length" class="scm-empty">還沒有加入比較的船艦。</div>
      <div v-else class="scm-scroll">
        <table class="table align-middle mb-0 scm-table">
          <thead>
            <tr>
              <th class="scm-label-col"></th>
              <th v-for="s in ships" :key="s._id" class="scm-ship">
                <ShipImage :image="s.image" size="thumb" :alt="s.name_zh || s.name" class="ship-img--card" />
                <div class="scm-name">
                  <span class="fw-semibold">{{ s.name_zh || s.name }}</span>
                  <span v-if="s.name_zh" class="sf-name__en">{{ s.name }}</span>
                </div>
                <button type="button" class="btn btn-sm btn-danger mt-1" :aria-label="`從比較移除 ${s.name_zh || s.name}`"
                  @click="remove(s._id)"><i class="bi bi-x-lg me-1"></i>移除</button>
              </th>
            </tr>
          </thead>
          <tbody>
            <template v-for="g in shownGroups" :key="g.title">
              <tr class="scm-group"><th :colspan="ships.length + 1">{{ g.title }}</th></tr>
              <tr v-for="r in g.rows" :key="r.label">
                <th scope="row" class="scm-label-col">{{ r.label }}</th>
                <td v-for="(c, i) in r.cells" :key="ships[i]._id" :class="{ 'scm-best': r.best.has(i) }">{{ c.text }}<BuyPlace :at="c.at" /></td>
              </tr>
            </template>
            <tr v-if="loadingStats"><td :colspan="ships.length + 1" class="scm-muted">讀取船體數值…</td></tr>
          </tbody>
        </table>
      </div>
    </SfModal>
  </Teleport>
</template>

<script setup>
import BuyPlace from '@/components/BuyPlace.vue'
import { computed, ref, watch } from 'vue'
import SfModal from '@/components/SfModal.vue'
import ShipImage from '@/components/ShipImage.vue'
import { useShipCompare } from '@/composables/useShipCompare'
import { FACE_LABEL, hasValue, loadVehicleStats } from '@/utils/vehicleStats'
import { fmtNum } from '@/utils/navFormat'
import { fmtAuec, fmtUsd, auecPerUsd, fmtAuecPerUsd } from '@/utils/uexCommodity'
import SfToggle from '@/components/SfToggle.vue'
import { componentSizeSections, componentSizesText, manufacturerShort, vehicleRoleLabel, vehicleSizeLabel, vehicleTypeLabel } from '@/utils/vehicle'

const props = defineProps({
  open: { type: Boolean, default: false },
  /** 帶身分的 fetch（玩家頁傳 playerFetch） */
  fetcher: { type: Function, required: true },
})
const emit = defineEmits(['update:open'])

const { ships, remove, clear } = useShipCompare()
const diffOnly = ref(false)

// 解包船體數值：打開視窗時才查，同一艘查過就記著（utils/vehicleStats.js，跟艦船詳細共用）
const stats = ref({})
const loadingStats = ref(false)
async function loadStats() {
  const need = ships.value.map(s => s._id).filter(id => !(id in stats.value))
  if (!need.length) return
  loadingStats.value = true
  const results = await Promise.all(need.map(id => loadVehicleStats(props.fetcher, id)))
  loadingStats.value = false
  stats.value = { ...stats.value, ...Object.fromEntries(need.map((id, i) => [id, results[i]])) }
}
watch(() => [props.open, ships.value.length], ([o]) => { if (o) loadStats() }, { immediate: true })

const has = hasValue
const num = (v, u = '', d = 0) => (has(v) ? `${fmtNum(v, d)}${u ? ` ${u}` : ''}` : '—')
const crew = s => (!s.crew_max ? '—' : s.crew_min && s.crew_min !== s.crew_max ? `${s.crew_min}–${s.crew_max} 人` : `${s.crew_max} 人`)

/** 一列：label、每艘的 { text, value（比大小用，沒有就不比） }、better：'high'／'low'／null */
function row(label, pick, better = 'high') {
  const cells = ships.value.map(s => pick(s, stats.value[s._id] || null))
  const values = cells.map(c => (typeof c.value === 'number' && Number.isFinite(c.value) ? c.value : null))
  const best = new Set()
  const valid = values.filter(v => v !== null)
  if (better && valid.length >= 2 && new Set(valid).size > 1) {
    const target = better === 'low' ? Math.min(...valid) : Math.max(...valid)
    values.forEach((v, i) => { if (v === target) best.add(i) })
  }
  const same = new Set(cells.map(c => c.text)).size <= 1
  return { label, cells, best, same, empty: cells.every(c => c.text === '—') }
}
const n = (v, u, d) => ({ text: num(v, u, d), value: has(v) ? Number(v) : null })
const t = text => ({ text: has(text) ? String(text) : '—' })

const groups = computed(() => [
  { title: '基本', rows: [
    row('廠商', s => t(manufacturerShort(s.manufacturer_name, s.manufacturer_code)), null),
    row('類型', s => t(vehicleTypeLabel(s.vehicle_type)), null),
    row('角色', s => t(vehicleRoleLabel(s.role, s.role_zh)), null),
    row('尺寸', s => ({ text: vehicleSizeLabel(s.size_class) || '—', value: s.size_class ?? null }), null),
    row('載員', s => ({ text: crew(s), value: s.crew_max ?? null }), null),
    row('載貨', s => n(s.cargo_capacity_scu, 'SCU')),
    row('質量', (s, st) => n(st?.mass ?? s.mass_hull, 'kg'), null),
  ] },
  { title: '價格', rows: [
    row('官網售價', s => ({ text: fmtUsd(s.msrp), value: s.msrp || null }), 'low'),
    row('遊戲內購買', s => ({ text: fmtAuec(s.uex_price?.buy_min), value: s.uex_price?.buy_min || null, at: s.uex_price?.buy_at }), 'low'),
    row('租船', s => ({ text: fmtAuec(s.uex_price?.rent_min), value: s.uex_price?.rent_min || null }), 'low'),
    row('aUEC／美金', s => ({ text: fmtAuecPerUsd(auecPerUsd(s)), value: auecPerUsd(s) || null }), 'low'),
  ] },
  { title: '船體與護盾', rows: [
    row('船體 HP', (s, st) => n(st?.hull?.hp)),
    row('裝甲 HP', (s, st) => n(st?.hull?.armor_hp)),
    row('扭曲上限', (s, st) => n(st?.distortion_pool)),
    row('護盾形式', (s, st) => t(FACE_LABEL[st?.shield_face] || st?.shield_face), null),
    row('預設護盾 HP', (s, st) => n(st?.baseline?.shield_hp)),
  ] },
  { title: '飛行', rows: [
    row('SCM', (s, st) => n(st?.flight?.scm, 'm/s')),
    row('加力', (s, st) => n(st?.flight?.boost_forward, 'm/s')),
    row('最高速', (s, st) => n(st?.flight?.max, 'm/s')),
    row('俯仰', (s, st) => n(st?.flight?.pitch, '°/s')),
    row('偏航', (s, st) => n(st?.flight?.yaw, '°/s')),
    row('翻滾', (s, st) => n(st?.flight?.roll, '°/s')),
    row('氫燃料', (s, st) => n(st?.fuel?.hydrogen)),
    row('量子燃料', (s, st) => n(st?.fuel?.quantum)),
  ] },
  { title: '尺寸', rows: [
    row('長 × 寬 × 高', (s, st) => t(Array.isArray(st?.dimensions) && st.dimensions.some(has)
      ? `${st.dimensions.map(v => (has(v) ? fmtNum(v, 1) : '—')).join(' × ')} m` : null), null),
  ] },
  { title: '預設火力', rows: [
    row('駕駛 DPS', (s, st) => n(st?.baseline?.pilot_dps)),
    row('駕駛單發', (s, st) => n(st?.baseline?.pilot_alpha)),
    row('砲塔 DPS', (s, st) => n(st?.baseline?.turret_dps)),
    row('飛彈總傷害', (s, st) => n(st?.baseline?.missiles)),
  ] },
  { title: '配件尺寸', rows: componentSizeSections(ships.value.map(s => stats.value[s._id]?.component_sizes)).map(([key, label]) => row(label, (s, st) => {
    const g = (st?.component_sizes || []).find(x => x.key === key)
    return t(g ? componentSizesText(g.sizes) : null)
  }, null)) },
])

const shownGroups = computed(() => groups.value
  .map(g => ({ ...g, rows: g.rows.filter(r => !r.empty && !(diffOnly.value && ships.value.length > 1 && r.same)) }))
  .filter(g => g.rows.length))
</script>

<style scoped>
.scm-empty, .scm-muted { color: var(--sf-text-muted); padding: .5rem 0; }
.scm-scroll { overflow-x: auto; }
.scm-table { min-width: 36rem; font-size: var(--sf-fs-base); }
.scm-table th, .scm-table td { border-color: var(--sf-border); }
.scm-label-col { width: 9rem; min-width: 7rem; color: var(--sf-text-muted); font-weight: 600; white-space: nowrap;
  position: sticky; left: 0; background: var(--sf-panel); z-index: 1; }
.scm-ship { vertical-align: top; min-width: 11rem; font-weight: 400; }
.scm-name { margin-top: .4rem; overflow-wrap: anywhere; }
.scm-group th { background: var(--sf-panel-2); color: var(--sf-text-strong); font-size: var(--sf-fs-sm); font-weight: 800;
  position: static; }
.scm-best { color: var(--sf-accent); font-weight: 700; }
</style>
