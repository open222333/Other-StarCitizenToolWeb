<!--
  後台「系統設定 › Discord › 新聞通知」（只有 admin）：新增新聞時用 Discord Webhook 發到頻道，每則新聞一張卡片。
  GET／PUT /data/discord/news-webhook、POST /data/discord/news-webhook/test（src/models/discord_news.py）。
  - Webhook 網址：只顯示遮蔽過的；留空＝不改，「清除」＝刪掉
  - 只發這些標籤：空＝全部（選項是新聞用過的標籤）
  - 網站網址：卡片標題連到網站上的那則新聞（沒填＝儲存時用目前網站的網址）
  - 發送測試訊息、最後一次發送結果
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-4">
      <h6 class="fw-semibold mb-3"><i class="bi bi-broadcast me-1"></i>Webhook</h6>
      <div v-if="message" class="alert alert-danger py-2">{{ message }}</div>
      <div v-if="loading" class="text-muted small">載入中…</div>
      <template v-else-if="cfg">
        <div class="form-check form-switch mb-3">
          <input id="dnw-on" v-model="form.enabled" class="form-check-input" type="checkbox" role="switch">
          <label class="form-check-label" for="dnw-on">新增新聞時發到 Discord</label>
        </div>
        <div class="row g-3">
          <div class="col-12 col-lg-7">
            <label class="form-label small fw-semibold mb-1" for="dnw-url">
              Webhook 網址
              <span v-if="cfg.configured" class="text-muted fw-normal">目前：{{ cfg.masked_url }}</span>
              <span v-else class="text-danger fw-normal">未設定</span>
            </label>
            <div class="d-flex gap-2">
              <input id="dnw-url" v-model="form.url" readonly type="text" autocomplete="off" autocapitalize="off" spellcheck="false"
                data-1p-ignore data-lpignore="true" data-bwignore class="form-control form-control-sm secret-input"
                :placeholder="cfg.configured ? '留空＝不改' : 'https://discord.com/api/webhooks/…'" :disabled="form.clearUrl"
                @focus="unlockInput">
              <button v-if="cfg.configured" type="button" class="btn btn-sm text-nowrap"
                :class="form.clearUrl ? 'btn-secondary' : 'btn-outline-danger'" @click="form.clearUrl = !form.clearUrl">
                {{ form.clearUrl ? '取消清除' : '清除' }}</button>
            </div>
          </div>
          <div class="col-12 col-lg-5">
            <label class="form-label small fw-semibold mb-1" for="dnw-site">網站網址</label>
            <input id="dnw-site" v-model="form.site_url" type="url" class="form-control form-control-sm" :placeholder="origin">
          </div>
          <div class="col-12 col-lg-7">
            <label class="form-label small fw-semibold mb-1" for="dnw-tags">只發這些標籤</label>
            <MultiSelectFilter id="dnw-tags" v-model="form.tags" :options="tagOptions" label="標籤" placeholder="全部" block searchable />
          </div>
        </div>
        <SettingsSaveBar class="mt-3" :dirty="dirty" :saving="saving" @save="save" @cancel="applyCfg(cfg)"
          :saved-text="cfg.updated_at ? `上次更新：${fmtTime(cfg.updated_at)}（${cfg.updated_by || '—'}）` : ''" />
        <hr>
        <div class="d-flex flex-wrap align-items-center gap-2">
          <button type="button" class="btn btn-sm btn-success" :disabled="testing || !cfg.configured" @click="test">
            <span v-if="testing" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-send-fill me-1"></i>發送測試訊息</button>
          <span class="small text-muted">最後發送：{{ fmtTime(cfg.last_sent_at) }}</span>
          <span v-if="cfg.last_error" class="small text-danger w-100">最後錯誤：{{ cfg.last_error }}</span>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import SettingsSaveBar from '@/components/SettingsSaveBar.vue'
import { unlockInput } from '@/utils/secretInput'
import { toast } from '@/utils/toast'
import { computed, onMounted, ref, watch } from 'vue'
import { apiFetch } from '@/api'

const origin = window.location.origin
const cfg = ref(null)
const form = ref({ enabled: false, url: '', clearUrl: false, tags: [], site_url: '' })
const loading = ref(true)
const saving = ref(false)
const testing = ref(false)
const message = ref('')
const tagOptions = ref([])

function applyCfg(data) {
  cfg.value = data
  form.value = { enabled: !!data.enabled, url: '', clearUrl: false, tags: [...(data.tags || [])],
    site_url: data.site_url || '' }
}
const key = f => JSON.stringify([f.enabled, f.url.trim(), f.clearUrl, [...f.tags].sort(), (f.site_url || '').trim()])
const dirty = computed(() => !!cfg.value && key(form.value) !== key({ enabled: !!cfg.value.enabled, url: '', clearUrl: false,
  tags: cfg.value.tags || [], site_url: cfg.value.site_url || '' }))
const emit = defineEmits(['dirty'])
watch(dirty, v => emit('dirty', v))

async function json(res) {
  return res ? await res.json().catch(() => null) : null
}

async function load() {
  loading.value = true
  const [data, tags] = await Promise.all([json(await apiFetch('/data/discord/news-webhook')),
    json(await apiFetch('/news/admin/tag-settings'))])
  loading.value = false
  if (!data?.success) {
    message.value = data?.message || '讀取失敗。'
    return
  }
  tagOptions.value = (tags?.success ? tags.data : []).map(t => ({ value: t.tag, label: `${t.tag}（${t.count}）` }))
  applyCfg(data.data)
}

async function save() {
  saving.value = true
  message.value = ''
  const f = form.value
  // 網站網址沒填：用目前網站的網址（卡片標題才連得回來）
  const body = { enabled: f.enabled, tags: f.tags, site_url: (f.site_url || '').trim() || origin }
  if (f.clearUrl) body.url = ''
  else if (f.url.trim()) body.url = f.url.trim()
  const data = await json(await apiFetch('/data/discord/news-webhook', { method: 'PUT', body: JSON.stringify(body) }))
  saving.value = false
  if (!data?.success) {
    message.value = data?.message || '儲存失敗。'
    return
  }
  applyCfg(data.data)
  toast('已儲存。')
}

async function test() {
  testing.value = true
  const data = await json(await apiFetch('/data/discord/news-webhook/test', { method: 'POST' }))
  testing.value = false
  if (data?.data) cfg.value = { ...cfg.value, ...data.data }
  if (!data?.success) {
    toast(data?.message || '發送失敗。', 'danger')
    return
  }
  toast('已發送測試訊息，到 Discord 頻道看看。')
}

function fmtTime(v) {
  if (!v) return '—'
  const iso = typeof v === 'string' && /^\d{4}-\d{2}-\d{2}T[\d:.]+$/.test(v)
  const d = new Date(iso ? `${v}Z` : v)
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString('zh-TW', { hour12: false })
}

onMounted(load)
</script>
