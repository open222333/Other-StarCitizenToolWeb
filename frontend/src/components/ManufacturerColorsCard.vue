<!--
  後台「系統設定 › 船廠代表色」（全站設定，GET／PUT /item/manufacturer-colors，存在 app_settings 的 manufacturer_colors；待辦 K2）。
  每家一列：代碼（manufacturer_code，對不到時用英文全名比對）、英文全名（可多個，逗號分隔）、代表色名稱、色票＋HEX、視覺定位。
  預覽：深色底（玩家頁預設底色）上的色點與名稱；相對亮度低於 0.08 的標「太暗」（畫面上的色點會自動加淺色外框，見 MfrTag.vue）。
  按「儲存」才送出；「恢復預設」＝程式預設（src/models/app_setting.py 的 DEFAULT_MANUFACTURER_COLORS）。
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-4">
      <h6 class="fw-semibold mb-3"><i class="bi bi-eyedropper me-1"></i>船廠代表色</h6>
      <div v-if="message && messageType === 'danger'" class="alert alert-danger py-2">{{ message }}</div>
      <div v-if="loading" class="text-muted small">載入中…</div>
      <template v-else>
        <div class="table-responsive mb-3">
          <table class="table table-sm align-middle mb-0 mfc">
            <thead class="table-light">
              <tr>
                <th>代碼</th>
                <th>英文全名</th>
                <th>代表色名稱</th>
                <th>色票／HEX</th>
                <th>視覺定位</th>
                <th>預覽</th>
                <th v-if="canWrite"></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(r, i) in rows" :key="r.key">
                <td>
                  <input v-model="r.code" type="text" maxlength="12" class="form-control form-control-sm mfc-code" :disabled="!canWrite"
                    :aria-label="`第 ${i + 1} 筆代碼`" placeholder="RSI" @input="message = ''">
                  <div v-if="zhOf(r)" class="small text-body-secondary mt-1">{{ zhOf(r) }}</div>
                </td>
                <td>
                  <input v-model="r.namesText" type="text" class="form-control form-control-sm" :disabled="!canWrite"
                    :aria-label="`第 ${i + 1} 筆英文全名`" placeholder="Roberts Space Industries" @input="message = ''">
                </td>
                <td>
                  <input v-model="r.label" type="text" maxlength="12" class="form-control form-control-sm mfc-label" :disabled="!canWrite"
                    :aria-label="`第 ${i + 1} 筆代表色名稱`" @input="message = ''">
                </td>
                <td>
                  <div class="d-flex align-items-center gap-1">
                    <input v-model="r.hex" type="color" class="form-control form-control-color form-control-sm" :disabled="!canWrite"
                      :aria-label="`第 ${i + 1} 筆色票`" @input="message = ''">
                    <input v-model="r.hex" type="text" maxlength="7" class="form-control form-control-sm mfc-hex font-monospace"
                      :class="{ 'is-invalid': !validHex(r.hex) }" :disabled="!canWrite" :aria-label="`第 ${i + 1} 筆 HEX`" @input="message = ''">
                  </div>
                </td>
                <td>
                  <input v-model="r.role" type="text" maxlength="30" class="form-control form-control-sm" :disabled="!canWrite"
                    :aria-label="`第 ${i + 1} 筆視覺定位`" @input="message = ''">
                </td>
                <td>
                  <span class="mfc-preview">
                    <span class="mfc-dot" :class="{ 'mfc-dot--dark': tooDark(r) }" :style="{ background: validHex(r.hex) ? r.hex : 'transparent' }"></span>
                    {{ zhOf(r) || r.code || firstName(r) || '—' }}
                  </span>
                  <span v-if="tooDark(r)" class="badge text-bg-warning ms-1">太暗</span>
                </td>
                <td v-if="canWrite" class="text-end">
                  <button type="button" class="btn btn-sm btn-outline-danger" :aria-label="`刪除第 ${i + 1} 筆`"
                    @click="rows.splice(i, 1); message = ''"><i class="bi bi-trash"></i></button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <button v-if="canWrite" type="button" class="btn btn-outline-success btn-sm mb-3" :disabled="rows.length >= MAX_ROWS"
          @click="rows.push(newRow()); message = ''"><i class="bi bi-plus-lg me-1"></i>加廠商</button>
        <SettingsSaveBar v-if="canWrite" :dirty="dirty" :saving="saving" resettable :can-reset="custom"
          reset-warning="換回程式預設的代表色" @save="save(payload())" @cancel="reset" @reset="save([])" />
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import SettingsSaveBar from '@/components/SettingsSaveBar.vue'
import { useAuthStore } from '@/stores/auth'
import { hexLuminance, setManufacturerColors } from '@/utils/manufacturerColors'
import { toast } from '@/utils/toast'
import { manufacturerZh } from '@/utils/vehicle'

// 跟後端 src/models/app_setting.py 一致
const MAX_ROWS = 80

const auth = useAuthStore()
const canWrite = computed(() => auth.role === 'admin' || auth.role === 'operator')

let keySeq = 0
const splitNames = text => [...new Set((text || '').split(/[,，、]/).map(t => t.trim()).filter(Boolean))]
const newRow = (c = {}) => ({ key: ++keySeq, code: c.code || '', namesText: (c.names || []).join(', '),
  label: c.label || '', hex: c.hex || '#75B8D0', role: c.role || '' })
const plain = r => ({ code: r.code.trim().toUpperCase(), names: splitNames(r.namesText), label: r.label.trim(),
  hex: (r.hex || '').trim().toUpperCase(), role: r.role.trim() })
const validHex = h => /^#[0-9a-f]{6}$/i.test(h || '')
const firstName = r => splitNames(r.namesText)[0] || ''
const zhOf = r => (r.code ? manufacturerZh('', r.code) : '')
// 太暗：跟 MfrTag 同一條線（相對亮度 < 0.08，畫面上的色點會加淺色外框）
const tooDark = r => validHex(r.hex) && hexLuminance(r.hex) < 0.08

const saved = ref([])
const custom = ref(false)
const rows = ref([])
const loading = ref(true)
const saving = ref(false)
const message = ref('')
const messageType = ref('success')
watch([message, messageType], ([m, t]) => {
  if (m && t !== 'danger') { toast(m, t); message.value = '' }
})
const payload = () => rows.value.map(plain)
const dirty = computed(() => JSON.stringify(payload()) !== JSON.stringify(saved.value))
const emit = defineEmits(['dirty'])
watch(dirty, v => emit('dirty', v))

function applyData(data) {
  saved.value = (data.colors || []).map(c => plain(newRow(c)))
  custom.value = !!data.custom
  setManufacturerColors(saved.value)
  reset()
}
function reset() { rows.value = saved.value.map(newRow) }

async function load() {
  loading.value = true
  const res = await apiFetch('/item/manufacturer-colors')
  const data = res ? await res.json().catch(() => null) : null
  loading.value = false
  if (!res?.ok || !data?.success) { messageType.value = 'danger'; message.value = data?.message || '讀取失敗。'; return }
  applyData(data.data)
}

async function save(colors) {
  saving.value = true
  message.value = ''
  const res = await apiFetch('/item/manufacturer-colors', { method: 'PUT', body: JSON.stringify({ colors }) })
  const data = res ? await res.json().catch(() => null) : null
  saving.value = false
  if (!res?.ok || !data?.success) { messageType.value = 'danger'; message.value = data?.message || '儲存失敗。'; return }
  applyData(data.data)
  messageType.value = 'success'
  message.value = colors.length ? '已儲存。' : '已恢復預設代表色。'
}

onMounted(load)
</script>

<style scoped>
.mfc-code { width: 6rem; text-transform: uppercase; }
.mfc-label { width: 8rem; }
.mfc-hex { width: 6.5rem; }
.mfc-preview {
  display: inline-flex; align-items: center; gap: .4rem; padding: .2rem .6rem; border-radius: .35rem;
  background: #121a2b; color: #dce6f2; white-space: nowrap;
}
.mfc-dot { width: .75rem; height: .75rem; border-radius: 50%; box-shadow: 0 0 0 1px rgba(0, 0, 0, .35); }
.mfc-dot--dark { box-shadow: 0 0 0 1.5px rgba(255, 255, 255, .55); }
</style>
