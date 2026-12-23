<!--
  後台「系統設定 › Discord › 機器人」（只有 admin）：token 與伺服器 ID，不用改 .env、不用重啟容器。
  GET／PUT /data/discord/config（src/models/app_setting.py 的 DiscordBotSetting）。
  - token：只顯示末 4 碼與來源（後台／.env）；留空＝不改，「清除」＝改回用 .env
  - 伺服器 ID：空白＝用 .env 的（.env 也沒有就是全域指令，最久約一小時才出現）
  - AI 問答直接打字追問（message_content；回覆機器人的回答或 @機器人）：要 Message Content Intent，沒開的話機器人連線失敗
  - 機器人狀態：機器人每 30 秒回報一次（bot/main.py），存檔後它 30 秒內會用新設定重新連線；
    3 分鐘沒回報顯示「離線」（容器沒開）。這張卡每 15 秒更新一次狀態。
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-4">
      <h6 class="fw-semibold mb-3"><i class="bi bi-discord me-1"></i>Discord 機器人</h6>
      <div v-if="message" class="alert alert-danger py-2">{{ message }}</div>
      <div v-if="loading" class="text-muted small">載入中…</div>
      <template v-else-if="cfg">
        <div class="dbc-status mb-3">
          <span class="badge" :class="STATE[bot.state]?.cls || 'text-bg-secondary'">{{ STATE[bot.state]?.label || bot.state }}</span>
          <span v-if="bot.user" class="small">{{ bot.user }}</span>
          <span v-if="bot.state === 'online'" class="small text-muted">
            {{ bot.guild_id ? `伺服器 ${bot.guild_id}` : '全域指令' }}<template v-if="bot.synced !== null && bot.synced !== undefined"> · {{ bot.synced }} 個指令</template>
          </span>
          <span class="small text-muted ms-auto">最後回報：{{ fmtTime(bot.at) }}</span>
          <div v-if="bot.error" class="small text-danger w-100">{{ bot.error }}</div>
        </div>

        <div class="row g-3">
          <div class="col-12 col-md-7">
            <label class="form-label small fw-semibold mb-1" for="dbc-token">
              Bot token
              <span v-if="cfg.token.configured" class="text-muted fw-normal">目前：{{ cfg.token.masked }}（{{ SOURCE[cfg.token.source] }}）</span>
              <span v-else class="text-danger fw-normal">未設定</span>
            </label>
            <div class="d-flex gap-2">
              <input id="dbc-token" v-model="form.token" readonly @focus="unlockInput" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore class="form-control form-control-sm secret-input"
                :placeholder="cfg.token.configured ? '留空＝不改' : '貼上 Developer Portal → Bot → Reset Token 的 token'"
                :disabled="form.clearToken">
              <button v-if="cfg.token.source === 'admin'" type="button" class="btn btn-sm text-nowrap"
                :class="form.clearToken ? 'btn-secondary' : 'btn-outline-danger'" @click="form.clearToken = !form.clearToken">
                {{ form.clearToken ? '取消清除' : '清除' }}</button>
            </div>
            <div v-if="form.clearToken" class="small text-danger mt-1">儲存後清掉，改用 .env 的 DISCORD_TOKEN</div>
          </div>
          <div class="col-12 col-md-5">
            <label class="form-label small fw-semibold mb-1" for="dbc-guild">
              伺服器 ID <span v-if="cfg.guild_source === 'env'" class="text-muted fw-normal">（目前用 .env）</span>
            </label>
            <input id="dbc-guild" v-model="form.guild" type="text" inputmode="numeric" class="form-control form-control-sm"
              autocomplete="off" :placeholder="cfg.guild_source === 'env' ? `${cfg.guild_id}（.env）` : '空白＝全域指令（最久約一小時才出現）'">
          </div>
        </div>
        <div class="form-check form-switch mt-3 mb-0">
          <input id="dbc-mc" v-model="form.messageContent" class="form-check-input" type="checkbox" role="switch">
          <label class="form-check-label" for="dbc-mc">AI 問答直接打字追問（回覆機器人的回答或 @機器人）</label>
        </div>
        <div class="small text-muted">要先在 Developer Portal → Bot 打開 Message Content Intent；沒打開的話機器人會連線失敗。關掉時再用 /ask 追問。</div>
        <SettingsSaveBar class="mt-3" :dirty="dirty" :saving="saving" @save="save" @cancel="applyCfg(cfg)"
          :saved-text="cfg.updated_at ? `上次更新：${fmtTime(cfg.updated_at)}（${cfg.updated_by || '—'}）` : ''" />
      </template>
    </div>
  </div>
</template>

<script setup>
import { getJson } from '@/utils/getJson'
import { unlockInput } from '@/utils/secretInput'
import SettingsSaveBar from '@/components/SettingsSaveBar.vue'
import { toast } from '@/utils/toast'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import { dateTime } from '@/utils/format'

const STATE = {
  online: { label: '已連線', cls: 'text-bg-success' },
  connecting: { label: '連線中', cls: 'text-bg-info' },
  waiting: { label: '等待 token', cls: 'text-bg-warning' },
  login_failed: { label: 'token 無效', cls: 'text-bg-danger' },
  error: { label: '連線失敗', cls: 'text-bg-danger' },
  offline: { label: '離線（機器人容器沒開）', cls: 'text-bg-secondary' },
}
const SOURCE = { admin: '後台設定', env: '.env' }

const cfg = ref(null)
const form = ref({ token: '', clearToken: false, guild: '', messageContent: false })
const loading = ref(true)
const saving = ref(false)
const message = ref('')
const bot = computed(() => cfg.value?.bot || { state: 'offline' })

const savedGuild = ref('')
function applyCfg(data) {
  cfg.value = data
  savedGuild.value = data.guild_source === 'admin' ? data.guild_id : ''
  form.value = { token: '', clearToken: false, guild: savedGuild.value, messageContent: !!data.message_content }
}
const dirty = computed(() => !!cfg.value && (!!form.value.token.trim() || form.value.clearToken
  || form.value.guild.trim() !== savedGuild.value || form.value.messageContent !== !!cfg.value.message_content))
const emit = defineEmits(['dirty'])
watch(dirty, v => emit('dirty', v))

async function fetchCfg() {
  return (await getJson(apiFetch, '/data/discord/config')).body
}
async function load() {
  loading.value = true
  const data = await fetchCfg()
  loading.value = false
  if (!data?.success) {
    message.value = data?.message || '讀取失敗。'
    return
  }
  applyCfg(data.data)
}

// 只更新機器人狀態，不蓋掉還沒儲存的表單
async function refreshStatus() {
  const data = await fetchCfg()
  if (data?.success && cfg.value) cfg.value = { ...cfg.value, bot: data.data.bot }
}
// 機器人狀態每 15 秒更新一次，只在這張卡看得到（設定頁停在 Discord 分頁、瀏覽器分頁在前景）時才打；
// 切回來時先更新一次。原本整個設定頁開著就一直打（其他分頁、背景分頁也是）。
const props = defineProps({ active: { type: Boolean, default: true } })
let timer = null
const visible = () => props.active && document.visibilityState === 'visible'
function syncPolling() {
  if (visible() && !timer) {
    if (cfg.value) refreshStatus()
    timer = setInterval(refreshStatus, 15000)
  } else if (!visible() && timer) {
    clearInterval(timer)
    timer = null
  }
}
watch(() => props.active, syncPolling)
onMounted(() => {
  load()
  syncPolling()
  document.addEventListener('visibilitychange', syncPolling)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  document.removeEventListener('visibilitychange', syncPolling)
})

async function save() {
  saving.value = true
  message.value = ''
  const body = {}
  if (form.value.clearToken) body.token = ''
  else if (form.value.token.trim()) body.token = form.value.token.trim()
  if (form.value.guild.trim() !== savedGuild.value) body.guild_id = form.value.guild.trim()
  if (form.value.messageContent !== !!cfg.value.message_content) body.message_content = form.value.messageContent
  const { body: data } = await getJson(apiFetch, '/data/discord/config', { method: 'PUT', body: JSON.stringify(body) })
  saving.value = false
  if (!data?.success) {
    message.value = data?.message || '儲存失敗。'
    return
  }
  applyCfg(data.data)
  toast('已儲存，機器人 30 秒內會用新設定重新連線。')
}

/** 後端的時間是 UTC：ISO 沒帶時區時補 Z */
const fmtTime = v => dateTime(v, { empty: '—', utc: true })
</script>

<style scoped>
.dbc-status { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; padding: .6rem .75rem;
  border: 1px solid var(--bs-border-color); border-radius: .5rem; }
</style>
