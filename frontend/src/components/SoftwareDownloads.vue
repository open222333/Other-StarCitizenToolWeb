<!--
  玩家頁「工具網站」分頁上方的「軟體下載」（不用登入）：後台上傳的工具軟體（GET /player/software，src/models/software.py）。
  一個軟體一張卡：說明、每個平台（Windows／Android／iOS）的最新版本與下載按鈕，舊版本收在「其他版本」裡。
  上傳的檔案走 /player/software/download/<版本 id>（下載次數會記）；外部網址（App Store 之類）開新分頁。
  跟這台裝置一樣的平台排最前面、標「這台裝置」。沒有任何軟體時整塊不顯示。
-->
<template>
  <section v-if="items.length" class="sw-section mb-4" aria-label="軟體下載">
    <h3 class="sw-title"><i class="bi bi-download me-2" aria-hidden="true"></i>軟體下載</h3>
    <div class="row g-3">
      <div v-for="sw in items" :key="sw._id" class="col-12 col-lg-6 col-xxl-4">
        <div class="card scifi-card h-100">
          <div class="card-body d-flex flex-column gap-2">
            <div class="sw-name">{{ sw.name }}</div>
            <div v-if="sw.description" class="sw-desc">{{ sw.description }}</div>
            <div v-for="g in groupsOf(sw)" :key="g.platform" class="sw-platform">
              <div class="sw-platform__head">
                <i :class="PLATFORM_ICON[g.platform]" class="me-1" aria-hidden="true"></i>
                <span class="fw-semibold">{{ g.label }}</span>
                <span v-if="g.platform === myPlatform" class="sf-chip sf-chip--accent mb-0 ms-1">這台裝置</span>
              </div>
              <div class="sw-release">
                <div class="min-w-0">
                  <div class="sw-release__ver">{{ g.latest.version }}</div>
                  <div class="sw-release__meta">{{ metaText(g.latest) }}</div>
                  <div v-if="g.latest.notes" class="sw-release__notes">{{ g.latest.notes }}</div>
                </div>
                <a :href="hrefOf(g.latest)" class="btn btn-sm btn-success text-nowrap" v-bind="linkAttrs(g.latest)"
                  :aria-label="`下載 ${sw.name} ${g.label} ${g.latest.version}`">
                  <i class="bi me-1" :class="g.latest.url ? 'bi-box-arrow-up-right' : 'bi-download'" aria-hidden="true"></i>下載</a>
              </div>
              <template v-if="g.older.length">
                <button type="button" class="btn btn-sm btn-secondary mt-2" :aria-expanded="isOpen(sw, g) ? 'true' : 'false'"
                  @click="toggle(sw, g)">
                  <i class="bi me-1" :class="isOpen(sw, g) ? 'bi-chevron-down' : 'bi-chevron-right'"></i>其他版本 {{ g.older.length }}</button>
                <div v-if="isOpen(sw, g)" class="mt-2">
                  <div v-for="r in g.older" :key="r.id" class="sw-release sw-release--old">
                    <div class="min-w-0">
                      <div class="sw-release__ver">{{ r.version }}</div>
                      <div class="sw-release__meta">{{ metaText(r) }}</div>
                    </div>
                    <a :href="hrefOf(r)" class="btn btn-sm btn-secondary text-nowrap" v-bind="linkAttrs(r)"
                      :aria-label="`下載 ${sw.name} ${g.label} ${r.version}`"><i class="bi bi-download me-1" aria-hidden="true"></i>下載</a>
                  </div>
                </div>
              </template>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { reactive, ref, watch } from 'vue'
import { getJson } from '@/utils/getJson'
import { ymd } from '@/utils/format'

const props = defineProps({
  fetcher: { type: Function, required: true },
  active: { type: Boolean, default: true },
})

const PLATFORM_ORDER = ['windows', 'android', 'ios']
const PLATFORM_ICON = { windows: 'bi bi-windows', android: 'bi bi-android2', ios: 'bi bi-apple' }

// 這台裝置的平台（iPad 會自稱 Mac：有觸控的 Mac 當成 iOS）
function detectPlatform() {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent || '' : ''
  if (/Android/i.test(ua)) return 'android'
  if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'ios'
  if (/Windows/i.test(ua)) return 'windows'
  return ''
}
const myPlatform = detectPlatform()

const items = ref([])
async function load() {
  const r = await getJson(props.fetcher, '/player/software', undefined, '')
  if (r.ok) items.value = r.data || []
}
watch(() => props.active, (v) => { if (v) load() }, { immediate: true })

// 每個平台：最新的一版＋其他版本；這台裝置的平台排第一
function groupsOf(sw) {
  const byPf = new Map()
  for (const r of sw.releases || []) {
    if (!byPf.has(r.platform)) byPf.set(r.platform, [])
    byPf.get(r.platform).push(r)
  }
  const order = [...PLATFORM_ORDER].sort((a, b) => (b === myPlatform) - (a === myPlatform))
  return order.filter(p => byPf.has(p)).map((p) => {
    const list = byPf.get(p)
    return { platform: p, label: list[0].platform_label, latest: list[0], older: list.slice(1) }
  })
}

const fmtSize = (n) => {
  if (!n) return ''
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(2)} GB`
  if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(1)} MB`
  return `${Math.max(1, Math.round(n / 1024))} KB`
}
const metaText = r => [ymd(r.created_at), r.file ? fmtSize(r.file.size) : '外部下載'].filter(Boolean).join(' · ')
const hrefOf = r => (r.url ? r.url : `/player/software/download/${encodeURIComponent(r.id)}`)
// 外部網址開新分頁；上傳的檔案直接下載
const linkAttrs = r => (r.url ? { target: '_blank', rel: 'noopener noreferrer' } : { download: '' })

const openKeys = reactive(new Set())
const keyOf = (sw, g) => `${sw._id}:${g.platform}`
const isOpen = (sw, g) => openKeys.has(keyOf(sw, g))
function toggle(sw, g) {
  const k = keyOf(sw, g)
  if (openKeys.has(k)) openKeys.delete(k)
  else openKeys.add(k)
}
</script>

<style scoped>
.sw-title { font-size: var(--sf-fs-md); font-weight: 700; color: var(--sf-text-strong); margin: 0 0 .75rem;
  padding-bottom: .35rem; border-bottom: 1px solid var(--sf-border); }
.sw-name { font-weight: 700; font-size: var(--sf-fs-md); color: var(--sf-text-strong); overflow-wrap: anywhere; }
.sw-desc { font-size: var(--sf-fs-sm); color: var(--sf-text); white-space: pre-line; }
.sw-platform { padding: .6rem .75rem; border: 1px solid var(--sf-border); border-radius: .5rem; background: var(--sf-inset); }
.sw-platform__head { display: flex; align-items: center; margin-bottom: .35rem; color: var(--sf-text-strong); }
.sw-release { display: flex; align-items: center; justify-content: space-between; gap: .75rem; }
.sw-release--old + .sw-release--old { margin-top: .5rem; }
.sw-release__ver { font-weight: 600; color: var(--sf-text-strong); }
.sw-release__meta { font-size: var(--sf-fs-xs); color: var(--sf-text-muted); }
.sw-release__notes { font-size: var(--sf-fs-sm); color: var(--sf-text); white-space: pre-line; margin-top: .2rem; }
.sw-release .btn { min-height: 36px; }
@media (pointer: coarse) { .sw-release .btn { min-height: 44px; } }
.min-w-0 { min-width: 0; }
</style>
