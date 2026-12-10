<!--
  艦船的解包船體數值（GET /item/vehicles/<uuid>/stats，資料來自同步項目「配裝」的 scunpacked-data）：
  尺寸與質量、船體與裝甲（船體／裝甲 HP、偏轉門檻、裝甲減傷、穿透倍率、各部位 HP）、護盾、飛行、燃料、預設火力。
  用在資料庫 › 艦船（VehicleDataBrowser）與艦長室 › 我的艦隊（MyPlayerView）的「詳細」；掛上去才查，同一艘查過就記著。
  沒有解包資料（概念船、地面載具等）就什麼都不顯示。
-->
<template>
  <div v-if="loading" class="vsp-muted small my-2">讀取船體數值…</div>
  <div v-else-if="s" class="vsp">
    <section v-for="g in groups" :key="g.title" class="vsp-group">
      <h4 class="vsp-group__title"><i :class="g.icon" class="me-1" aria-hidden="true"></i>{{ g.title }}</h4>
      <dl class="vsp-dl">
        <template v-for="r in g.rows" :key="r.label">
          <dt>{{ r.label }}</dt>
          <dd>
            <template v-if="r.chips">
              <span v-for="c in r.chips" :key="c.k" class="vsp-chip">{{ c.label }} <b :class="`vsp-c--${c.k}`">{{ c.text }}</b></span>
            </template>
            <template v-else>{{ r.value }}</template>
          </dd>
        </template>
      </dl>
    </section>
    <section v-if="parts.length" class="vsp-group vsp-group--wide">
      <button type="button" class="btn btn-sm btn-secondary" :aria-expanded="partsOpen ? 'true' : 'false'" @click="partsOpen = !partsOpen">
        <i class="bi me-1" :class="partsOpen ? 'bi-chevron-up' : 'bi-chevron-down'"></i>各部位 HP（{{ parts.length }}）</button>
      <div v-if="partsOpen" class="vsp-parts mt-2">
        <span v-for="p in parts" :key="p.name" class="vsp-chip">{{ p.name }} <b>{{ fmtNum(p.hp) }}</b></span>
      </div>
    </section>
    <div class="vsp-muted small vsp-source">船體數值來自遊戲解包資料（scunpacked-data），版本更新後可能有落差。</div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { getJson } from '@/utils/getJson'
import { fmtNum } from '@/utils/navFormat'
import { DMG_LABEL } from '@/utils/loadoutConst'

const props = defineProps({
  vehicleUuid: { type: String, required: true },
  fetcher: { type: Function, required: true },
})

// 同一艘查過就記著（展開、收起再展開不重查）
const cache = new Map()
const s = ref(null)
const loading = ref(false)
const partsOpen = ref(false)

async function load(uuid) {
  if (!uuid) return
  if (cache.has(uuid)) {
    s.value = cache.get(uuid)
    return
  }
  loading.value = true
  const r = await getJson(props.fetcher, `/item/vehicles/${encodeURIComponent(uuid)}/stats`)
  loading.value = false
  const data = r.ok ? r.data : null
  cache.set(uuid, data)
  if (uuid === props.vehicleUuid) s.value = data
}
watch(() => props.vehicleUuid, load, { immediate: true })

const CHIP_KEYS = ['physical', 'energy', 'distortion']
const dmgChips = d => CHIP_KEYS.filter(k => d?.[k]).map(k => ({ k, label: DMG_LABEL[k], text: fmtNum(d[k]) }))
const multChips = m => CHIP_KEYS.filter(k => m?.[k] != null && m[k] !== 1)
  .map(k => ({ k, label: DMG_LABEL[k], text: `${m[k] < 1 ? '-' : '+'}${fmtNum(Math.abs(1 - m[k]) * 100)}%` }))
const FACE_LABEL = { Quadrant: '四面護盾', Bubble: '單面護盾', FrontBack: '前後護盾' }
const has = v => v !== null && v !== undefined && v !== '' && !(typeof v === 'number' && Number.isNaN(v))
const unit = (v, u, d = 0) => (has(v) ? `${fmtNum(v, d)}${u ? ` ${u}` : ''}` : null)
const triple = (arr, u, d = 0) => (Array.isArray(arr) && arr.some(has) ? `${arr.map(v => (has(v) ? fmtNum(v, d) : '—')).join(' × ')} ${u}` : null)

const parts = computed(() => s.value?.hull?.parts || [])

const groups = computed(() => {
  const v = s.value
  if (!v) return []
  const h = v.hull || {}
  const f = v.flight || {}
  const b = v.baseline || {}
  const row = (label, value) => (has(value) ? { label, value } : null)
  const chipRow = (label, chips) => (chips.length ? { label, chips } : null)
  const pen = [h.pen_multiplier?.fuse != null && `保險絲 ×${fmtNum(h.pen_multiplier.fuse, 2)}`,
    h.pen_multiplier?.components != null && `內部配件 ×${fmtNum(h.pen_multiplier.components, 2)}`].filter(Boolean).join(' · ')
  const out = [
    { title: '船體與裝甲', icon: 'bi bi-shield-shaded', rows: [
      row('船體 HP', unit(h.hp)), row('裝甲 HP', unit(h.armor_hp)),
      chipRow('偏轉門檻', dmgChips(h.deflection)), chipRow('裝甲減傷', multChips(h.armor_damage)),
      row('穿透倍率', pen || null), row('扭曲上限', unit(v.distortion_pool)),
    ] },
    { title: '護盾', icon: 'bi bi-shield-fill', rows: [
      row('護盾形式', FACE_LABEL[v.shield_face] || v.shield_face), row('同時運作', unit(v.shield_slots, '個')),
      row('預設護盾 HP', unit(b.shield_hp)),
    ] },
    { title: '飛行', icon: 'bi bi-rocket-takeoff', rows: [
      row('SCM／加力', has(f.scm) ? `${fmtNum(f.scm)} ／ ${fmtNum(f.boost_forward)} m/s` : null),
      row('最高速', unit(f.max, 'm/s')),
      row('俯仰／偏航／翻滾', has(f.pitch) ? `${fmtNum(f.pitch)} ／ ${fmtNum(f.yaw)} ／ ${fmtNum(f.roll)} °/s` : null),
      row('氫燃料', unit(v.fuel?.hydrogen)), row('量子燃料', unit(v.fuel?.quantum)),
    ] },
    { title: '尺寸', icon: 'bi bi-rulers', rows: [
      row('長 × 寬 × 高', triple(v.dimensions, 'm', 1)), row('質量', unit(v.mass, 'kg')),
      row('截面', triple(v.cross_section, '', 1)),
    ] },
    { title: '預設火力', icon: 'bi bi-crosshair', rows: [
      row('駕駛 DPS', unit(b.pilot_dps)), row('駕駛單發', unit(b.pilot_alpha)), row('砲塔 DPS', unit(b.turret_dps)),
      row('飛彈', unit(b.missiles, '枚')),
    ] },
  ]
  return out.map(g => ({ ...g, rows: g.rows.filter(Boolean) })).filter(g => g.rows.length)
})
</script>

<style scoped>
.vsp { display: grid; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); gap: .75rem 1.25rem; margin: .75rem 0; }
.vsp-group { min-width: 0; }
.vsp-group--wide, .vsp-source { grid-column: 1 / -1; }
.vsp-group__title { font-size: var(--sf-fs-sm); font-weight: 800; color: var(--sf-text-strong); margin: 0 0 .35rem; }
.vsp-dl { display: grid; grid-template-columns: auto 1fr; gap: .2rem .75rem; margin: 0; font-size: var(--sf-fs-sm); }
.vsp-dl dt { font-weight: 600; color: var(--sf-text-muted); white-space: nowrap; }
.vsp-dl dd { margin: 0; color: var(--sf-text); min-width: 0; }
.vsp-chip { display: inline-block; margin: 0 .35rem .2rem 0; padding: .05rem .45rem; border: 1px solid var(--sf-border);
  border-radius: 999px; font-size: var(--sf-fs-xs); white-space: nowrap; }
.vsp-parts { display: flex; flex-wrap: wrap; }
.vsp-muted { color: var(--sf-text-muted); }
.vsp-c--physical { color: var(--sf-dmg-physical); }
.vsp-c--energy { color: var(--sf-dmg-energy); }
.vsp-c--distortion { color: var(--sf-dmg-distortion); }
</style>
