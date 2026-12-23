<!--
  後台「系統設定 › 備份 › 雲端備份」（只有 admin）：會員資料（會員＋會員資料，跟上面「備份」同格式，可以直接還原）
  定期上傳到 Google 雲端硬碟。src/cloud_backup.py、/data/cloud-backup*（api/index.js 的 cloudBackupApi）。
  - OAuth 用戶端 ID／密鑰（密鑰只顯示末 4 碼，留空＝不改）、保留份數
  - 重新導向 URI：要原封不動登記到 Google Cloud 的 OAuth 用戶端（複製按鈕）
  - 連結 Google 帳號：整頁導到 Google 授權，授權完導回這頁（?tab=backup&cloud=ok|error|cancel，toast 後清掉）
  - 立即備份、最近 20 次結果；排程在「資料同步排程」的「雲端備份」（排程另外會傳軟體下載的檔案，立即備份不傳）
  - 加密密碼（可選，src/backup_crypto.py）：設了之後雲端上的檔案是 .json.gz.enc，在「資料備份」匯入時要輸入密碼
  - 失敗通知：Discord Webhook（只顯示遮蔽過的，留空＝不改、「清除」刪掉）＋天數；「發送測試通知」
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-4">
      <h6 class="fw-semibold mb-3"><i class="bi bi-cloud-upload me-1"></i>雲端備份（Google 雲端硬碟）</h6>
      <div v-if="message" class="alert alert-danger py-2">{{ message }}</div>
      <div v-if="loading" class="text-muted small">載入中…</div>
      <template v-else-if="cfg">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-3">
          <span v-if="cfg.connected" class="badge text-bg-success"><i class="bi bi-check-circle me-1"></i>已連結</span>
          <span v-else class="badge text-bg-secondary">未連結</span>
          <span v-if="cfg.connected" class="small">{{ cfg.email || 'Google 帳號' }}</span>
          <a v-if="cfg.folder_url" :href="cfg.folder_url" target="_blank" rel="noopener" class="btn btn-sm btn-outline-secondary">
            <i class="bi bi-folder2-open me-1"></i>開啟備份資料夾</a>
        </div>

        <div class="row g-3">
          <div class="col-12">
            <label class="form-label small fw-semibold mb-1" for="cb-redirect">已授權的重新導向 URI</label>
            <div class="d-flex gap-2">
              <input id="cb-redirect" :value="cfg.redirect_uri" readonly type="text" class="form-control form-control-sm font-monospace">
              <button type="button" class="btn btn-sm btn-outline-secondary text-nowrap" @click="copyText(cfg.redirect_uri)">
                <i class="bi bi-clipboard me-1"></i>複製</button>
            </div>
          </div>
          <div class="col-12 col-lg-6">
            <label class="form-label small fw-semibold mb-1" for="cb-cid">OAuth 用戶端 ID</label>
            <input id="cb-cid" v-model="form.client_id" type="text" autocomplete="off" autocapitalize="off" spellcheck="false"
              class="form-control form-control-sm" placeholder="….apps.googleusercontent.com">
          </div>
          <div class="col-12 col-lg-4">
            <label class="form-label small fw-semibold mb-1" for="cb-secret">
              用戶端密鑰
              <span v-if="cfg.has_client_secret" class="text-muted fw-normal">目前：{{ cfg.masked_client_secret }}</span>
              <span v-else class="text-danger fw-normal">未設定</span>
            </label>
            <input id="cb-secret" v-model="form.client_secret" readonly type="text" autocomplete="off" autocapitalize="off"
              spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore class="form-control form-control-sm secret-input"
              :placeholder="cfg.has_client_secret ? '留空＝不改' : 'GOCSPX-…'" @focus="unlockInput">
          </div>
          <div class="col-6 col-lg-2">
            <label class="form-label small fw-semibold mb-1" for="cb-keep">保留份數</label>
            <input id="cb-keep" v-model.number="form.keep" type="number" min="1" max="365" class="form-control form-control-sm">
          </div>
          <div class="col-12 col-lg-8">
            <label class="form-label small fw-semibold mb-1" for="cb-alert">
              失敗通知 Discord Webhook
              <span v-if="cfg.has_alert_webhook" class="text-muted fw-normal">目前：{{ cfg.masked_alert_webhook }}</span>
            </label>
            <div class="d-flex gap-2">
              <input id="cb-alert" v-model="form.alert_webhook" readonly type="text" autocomplete="off" autocapitalize="off"
                spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore class="form-control form-control-sm secret-input"
                :placeholder="cfg.has_alert_webhook ? '留空＝不改' : 'https://discord.com/api/webhooks/…'" :disabled="form.clearAlert"
                @focus="unlockInput">
              <button v-if="cfg.has_alert_webhook" type="button" class="btn btn-sm text-nowrap"
                :class="form.clearAlert ? 'btn-secondary' : 'btn-outline-danger'" @click="form.clearAlert = !form.clearAlert">
                {{ form.clearAlert ? '取消清除' : '清除' }}</button>
            </div>
          </div>
          <div class="col-12 col-lg-8">
            <label class="form-label small fw-semibold mb-1" for="cb-enc">
              備份加密密碼
              <span class="fw-normal" :class="cfg.encrypted ? 'text-success' : 'text-muted'">{{ cfg.encrypted ? '目前：已設定' : '目前：不加密' }}</span>
            </label>
            <div class="d-flex gap-2">
              <input id="cb-enc" v-model="form.encrypt_password" type="password" autocomplete="new-password"
                class="form-control form-control-sm" :disabled="form.clearEnc" maxlength="200"
                :placeholder="cfg.encrypted ? '留空＝不改' : '8 個字以上；留空＝不加密'">
              <button v-if="cfg.encrypted" type="button" class="btn btn-sm text-nowrap"
                :class="form.clearEnc ? 'btn-secondary' : 'btn-outline-danger'" @click="form.clearEnc = !form.clearEnc">
                {{ form.clearEnc ? '取消' : '不加密' }}</button>
            </div>
          </div>
          <div class="col-6 col-lg-4">
            <label class="form-label small fw-semibold mb-1" for="cb-alert-days">超過幾天沒有成功備份就通知</label>
            <input id="cb-alert-days" v-model.number="form.alert_days" type="number" min="1" max="30" class="form-control form-control-sm">
          </div>
        </div>
        <SettingsSaveBar class="mt-3" :dirty="dirty" :saving="saving" @save="save" @cancel="applyCfg(cfg)"
          :saved-text="cfg.updated_at ? `上次更新：${fmtTime(cfg.updated_at)}（${cfg.updated_by || '—'}）` : ''" />
        <hr>
        <div class="d-flex flex-wrap align-items-center gap-2">
          <button type="button" class="btn btn-sm btn-primary" :disabled="busy || dirty || !cfg.client_id || !cfg.has_client_secret"
            @click="connect">
            <i class="bi bi-google me-1"></i>{{ cfg.connected ? '重新連結 Google 帳號' : '連結 Google 帳號' }}</button>
          <button type="button" class="btn btn-sm btn-success" :disabled="busy || !cfg.connected" @click="runNow">
            <span v-if="running" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-cloud-arrow-up me-1"></i>立即備份</button>
          <button v-if="cfg.connected" type="button" class="btn btn-sm btn-outline-danger" :disabled="busy" @click="disconnect">
            <i class="bi bi-x-circle me-1"></i>中斷連結</button>
          <button type="button" class="btn btn-sm btn-secondary" :disabled="busy || dirty || !cfg.has_alert_webhook" @click="testAlert">
            <i class="bi bi-send me-1"></i>發送測試通知</button>
        </div>
        <div class="small text-muted mt-2">
          上次成功：{{ fmtTime(cfg.last_ok_at) }}<template v-if="cfg.last_alert_at"> · 上次通知：{{ fmtTime(cfg.last_alert_at) }}</template>
        </div>

        <div v-if="cfg.history?.length" class="table-responsive mt-3 cb-history">
          <table class="table table-sm align-middle mb-0">
            <thead><tr><th class="text-nowrap">時間</th><th>結果</th><th class="text-nowrap">來源</th></tr></thead>
            <tbody>
              <tr v-for="h in cfg.history" :key="`${h.at}-${h.name}`">
                <td class="small text-nowrap">{{ fmtTime(h.at) }}</td>
                <td class="small">
                  <template v-if="h.ok">
                    <i class="bi bi-check-circle text-success me-1"></i>{{ h.name }}（{{ fmtSize(h.size) }}）
                    <span v-if="h.removed" class="text-muted">，清掉 {{ h.removed }} 份舊的</span>
                    <span v-if="h.software?.uploaded" class="text-muted">，軟體檔案 {{ h.software.uploaded }} 個（{{ fmtSize(h.software.bytes) }}）</span>
                    <span v-if="h.software?.error" class="text-danger">，軟體檔案失敗：{{ h.software.error }}</span>
                  </template>
                  <span v-else class="text-danger"><i class="bi bi-x-circle me-1"></i>{{ h.error }}</span>
                </td>
                <td class="small text-nowrap">{{ h.by === 'schedule' ? '排程' : h.by }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>
    <ConfirmModal ref="confirmRef" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { cloudBackupApi } from '@/api'
import ConfirmModal from '@/components/ConfirmModal.vue'
import SettingsSaveBar from '@/components/SettingsSaveBar.vue'
import { copyText } from '@/utils/clipboard'
import { dateTime, fileSize } from '@/utils/format'
import { getJson } from '@/utils/getJson'
import { unlockInput } from '@/utils/secretInput'
import { toast } from '@/utils/toast'

const route = useRoute()
const router = useRouter()
const cfg = ref(null)
const form = ref({ client_id: '', client_secret: '', keep: 14, alert_webhook: '', clearAlert: false, alert_days: 3,
  encrypt_password: '', clearEnc: false })
const loading = ref(true)
const saving = ref(false)
const running = ref(false)
const working = ref(false)
const busy = computed(() => saving.value || running.value || working.value)
const message = ref('')
const confirmRef = ref(null)

function applyCfg(data) {
  cfg.value = data
  form.value = { client_id: data.client_id || '', client_secret: '', keep: data.keep || 14,
    alert_webhook: '', clearAlert: false, alert_days: data.alert_days || 3, encrypt_password: '', clearEnc: false }
}
const dirty = computed(() => !!cfg.value && (form.value.client_id.trim() !== (cfg.value.client_id || '')
  || !!form.value.client_secret.trim() || Number(form.value.keep) !== cfg.value.keep
  || !!form.value.alert_webhook.trim() || form.value.clearAlert || Number(form.value.alert_days) !== cfg.value.alert_days
  || !!form.value.encrypt_password || form.value.clearEnc))
const emit = defineEmits(['dirty'])
watch(dirty, v => emit('dirty', v))

async function call(promise) {
  return (await getJson(() => promise, '')).body
}

async function load() {
  loading.value = true
  const data = await call(cloudBackupApi.get())
  loading.value = false
  if (!data?.success) {
    message.value = data?.message || '讀取失敗。'
    return
  }
  applyCfg(data.data)
}

async function save() {
  saving.value = true
  const f = form.value
  const body = { client_id: f.client_id.trim(), keep: Number(f.keep) }
  if (f.client_secret.trim()) body.client_secret = f.client_secret.trim()
  body.alert_days = Number(f.alert_days)
  if (f.clearEnc) body.encrypt_password = ''
  else if (f.encrypt_password) body.encrypt_password = f.encrypt_password
  if (f.clearAlert) body.alert_webhook = ''
  else if (f.alert_webhook.trim()) body.alert_webhook = f.alert_webhook.trim()
  const data = await call(cloudBackupApi.update(body))
  saving.value = false
  if (!data?.success) {
    toast(data?.message || '儲存失敗。', 'danger')
    return
  }
  applyCfg(data.data)
  toast('已儲存。')
}

async function connect() {
  working.value = true
  const data = await call(cloudBackupApi.authUrl())
  if (!data?.success) {
    working.value = false
    toast(data?.message || '無法產生授權網址。', 'danger')
    return
  }
  // 整頁導過去：授權完 Google 會導回 /data/cloud-backup/google/callback，再回到這頁
  window.location.assign(data.data.url)
}

async function disconnect() {
  if (!await confirmRef.value?.confirm('確定中斷 Google 帳號連結？排程會停止上傳（雲端上已備份的檔案不會刪）。',
    { title: '中斷連結' })) return
  working.value = true
  const data = await call(cloudBackupApi.disconnect())
  working.value = false
  if (!data?.success) {
    toast(data?.message || '中斷連結失敗。', 'danger')
    return
  }
  applyCfg(data.data)
  toast('已中斷連結。')
}

async function testAlert() {
  working.value = true
  const data = await call(cloudBackupApi.alertTest())
  working.value = false
  if (!data?.success) return toast(data?.message || '發送失敗。', 'danger')
  toast('已發送測試通知，到 Discord 頻道看看。')
}

async function runNow() {
  running.value = true
  const data = await call(cloudBackupApi.run())
  running.value = false
  if (data?.data?.status || data?.data?.history) applyCfg(data.data.status || data.data)
  if (!data?.success) {
    toast(data?.message || '備份失敗。', 'danger')
    return
  }
  toast(`已上傳 ${data.data.result.name}（${fmtSize(data.data.result.size)}）。`)
}

/** Google 授權導回來：?cloud=ok|error|cancel（&msg=原因）→ toast，然後從網址拿掉 */
function handleReturn() {
  const r = route.query.cloud
  if (!r) return
  if (r === 'ok') toast('已連結 Google 帳號。')
  else if (r === 'cancel') toast('已取消連結。', 'warning')
  else toast(String(route.query.msg || '連結失敗。'), 'danger')
  const { cloud: _c, msg: _m, ...rest } = route.query
  router.replace({ query: rest })
}

const fmtTime = v => dateTime(v, { empty: '—', utc: true })
const fmtSize = n => fileSize(n)   // utils/format.js

onMounted(() => {
  handleReturn()
  load()
})
</script>

<style scoped>
.cb-history { max-height: 20rem; overflow-y: auto; }
</style>
