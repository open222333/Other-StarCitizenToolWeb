<!--
  航線規劃的「儲存路線」「我的路線」「分享」按鈕＋各自的跳出視窗（RoutePlanner.vue 表單底下的按鈕列用）。
  - 儲存／我的路線：存在這台瀏覽器（utils/savedRoutes.js），可以載入、用目前表單覆蓋、改名、刪除。
  - 分享：POST /starmap/nav/share 存一份表單快照（src/models/route_share.py），得到短網址
    ?tab=route&sub=plan&r=<代碼>；打開的人（不用登入）會填入表單並自動規劃（RoutePlanner.vue 讀 r）。
  snapshot：回傳目前表單（RoutePlanner 的 routeSnapshot）；載入時 emit('load', data)。
-->
<template>
  <button type="button" class="btn btn-sm btn-success" :disabled="!canSave" aria-haspopup="dialog" @click="openSave">
    <i class="bi bi-bookmark-plus me-1"></i>儲存路線</button>
  <button type="button" class="btn btn-sm btn-info" aria-haspopup="dialog" @click="listOpen = true">
    <i class="bi bi-list-ul me-1"></i>我的路線<span v-if="savedRoutes.length" class="ms-1">{{ savedRoutes.length }}</span></button>
  <button type="button" class="btn btn-sm btn-info" :disabled="!canSave || sharing" aria-haspopup="dialog" @click="share">
    <span v-if="sharing" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
    <i v-else class="bi bi-share me-1"></i>分享</button>

  <!-- 儲存：名稱（預設「起點 → 最後一站」），同名會覆蓋 -->
  <SfModal id="rss-save" v-model:open="saveOpen" title="儲存路線" icon="bi bi-bookmark-plus" width="520px">
    <form @submit.prevent="doSave">
      <label class="form-label small fw-semibold mb-1" for="rss-name">名稱</label>
      <input id="rss-name" v-model="saveName" type="text" class="form-control" :maxlength="NAME_MAX" required autocomplete="off">
      <div v-if="findByName(saveName)" class="small text-warning mt-1">已有同名的路線，儲存會覆蓋它。</div>
      <div class="d-flex justify-content-end gap-2 mt-3">
        <button type="button" class="btn btn-sm btn-secondary" @click="saveOpen = false">取消</button>
        <button type="submit" class="btn btn-sm btn-success" :disabled="!saveName.trim()">
          <i class="bi bi-check-lg me-1"></i>{{ findByName(saveName) ? '覆蓋' : '儲存' }}</button>
      </div>
    </form>
  </SfModal>

  <!-- 我的路線：載入（常用）＋更多（用目前表單覆蓋、改名、刪除） -->
  <SfModal id="rss-list" v-model:open="listOpen" title="我的路線" icon="bi bi-list-ul" width="820px">
    <SfState :empty="!savedRoutes.length" empty-text="還沒有儲存的路線（存在這台瀏覽器）。">
      <ul class="rss-list">
        <li v-for="r in savedRoutes" :key="r.id" class="rss-item">
          <div class="rss-item__main">
            <form v-if="renamingId === r.id" class="d-flex gap-2" @submit.prevent="doRename(r)">
              <input v-model="renameText" type="text" class="form-control form-control-sm" :maxlength="NAME_MAX"
                :aria-label="`${r.name} 的新名稱`" autocomplete="off">
              <button type="submit" class="btn btn-sm btn-success text-nowrap">確定</button>
              <button type="button" class="btn btn-sm btn-secondary text-nowrap" @click="renamingId = ''">取消</button>
            </form>
            <template v-else>
              <div class="fw-semibold rss-item__name">{{ r.name }}</div>
              <div class="small text-muted">{{ summary(r.data) }} · {{ fmtTime(r.saved_at) }}</div>
            </template>
          </div>
          <div v-if="confirmDel === r.id" class="rss-item__actions">
            <span class="small">確定刪除？</span>
            <button type="button" class="btn btn-sm btn-danger" @click="doRemove(r)">刪除</button>
            <button type="button" class="btn btn-sm btn-secondary" @click="confirmDel = ''">取消</button>
          </div>
          <div v-else-if="renamingId !== r.id" class="rss-item__actions">
            <RowActions :label="r.name">
              <button type="button" class="btn btn-sm btn-primary" @click="load(r)"><i class="bi bi-box-arrow-in-down me-1"></i>載入</button>
              <template #more>
                <button type="button" class="btn btn-sm btn-warning" :disabled="!canSave" @click="doOverwrite(r)">
                  <i class="bi bi-arrow-repeat me-1"></i>用目前表單覆蓋</button>
                <button type="button" class="btn btn-sm btn-info" @click="startRename(r)"><i class="bi bi-pencil-square me-1"></i>改名</button>
                <button type="button" class="btn btn-sm btn-danger" @click="confirmDel = r.id"><i class="bi bi-trash me-1"></i>刪除</button>
              </template>
            </RowActions>
          </div>
        </li>
      </ul>
    </SfState>
  </SfModal>

  <!-- 分享：短網址 -->
  <SfModal id="rss-share" v-model:open="shareOpen" title="分享路線" icon="bi bi-share" width="640px">
    <div class="d-flex gap-2">
      <input :value="shareUrl" type="text" readonly class="form-control form-control-sm" aria-label="分享連結" @focus="e => e.target.select()">
      <button type="button" class="btn btn-sm btn-primary text-nowrap" @click="copyText(shareUrl, { okText: '已複製分享連結' })">
        <i class="bi bi-clipboard me-1"></i>複製</button>
    </div>
  </SfModal>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { PLAYER_HOME } from '@/router'
import SfModal from '@/components/SfModal.vue'
import SfState from '@/components/SfState.vue'
import RowActions from '@/components/RowActions.vue'
import { copyText } from '@/utils/clipboard'
import { toast } from '@/utils/toast'
import { findByName, MAX_SAVED, NAME_MAX, overwriteRoute, removeRoute, renameRoute, saveRoute, savedRoutes } from '@/utils/savedRoutes'

const props = defineProps({
  fetcher: { type: Function, required: true },
  /** () => 目前表單（RoutePlanner 的 routeSnapshot） */
  snapshot: { type: Function, required: true },
  /** 有起點才能儲存／分享 */
  canSave: { type: Boolean, default: false },
  /** 地點 id → 顯示名稱（找不到回空字串） */
  placeName: { type: Function, default: () => '' },
})
const emit = defineEmits(['load'])
const router = useRouter()

// 地點名稱：先用地點資料（中文（英文）），找不到才用表單上的文字
const placeText = p => (props.placeName(p?.id) || p?.text || '').trim()
function summary(d) {
  const on = (d?.stops || []).filter(s => s.id && s.on !== false).length
  const end = d?.endMode === 'start' ? '回到起點' : d?.endMode === 'fixed' && placeText(d.end) ? `終點 ${placeText(d.end)}` : ''
  return [placeText(d?.start) || '（未選起點）', `${on} 站`, end, d?.shipText].filter(Boolean).join(' · ')
}
const fmtTime = iso => {
  const t = new Date(iso)
  return Number.isNaN(t.getTime()) ? '' : t.toLocaleString('zh-TW', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

// ── 儲存 ──
const saveOpen = ref(false)
const saveName = ref('')
function openSave() {
  const d = props.snapshot()
  const last = [...(d.stops || [])].reverse().find(s => s.id && s.on !== false)
  saveName.value = [placeText(d.start), placeText(last)].filter(Boolean).join(' → ').slice(0, NAME_MAX)
  saveOpen.value = true
}
function doSave() {
  const res = saveRoute(saveName.value, props.snapshot())
  if (res.full) return toast(`最多只能存 ${MAX_SAVED} 條路線，請先刪掉一些`, 'warning')
  if (!res.ok) return toast('儲存失敗（瀏覽器可能不允許儲存）', 'danger')
  saveOpen.value = false
  toast(res.overwritten ? '已覆蓋同名路線' : '已儲存路線')
}

// ── 我的路線 ──
const listOpen = ref(false)
const renamingId = ref('')
const renameText = ref('')
const confirmDel = ref('')
function load(r) {
  emit('load', JSON.parse(JSON.stringify(r.data)))
  listOpen.value = false
  toast(`已載入：${r.name}`)
}
function doOverwrite(r) {
  if (overwriteRoute(r.id, props.snapshot())) toast(`已用目前表單覆蓋：${r.name}`)
  else toast('覆蓋失敗', 'danger')
}
function startRename(r) {
  renamingId.value = r.id
  renameText.value = r.name
}
function doRename(r) {
  if (!renameRoute(r.id, renameText.value)) return toast('名稱不能空白，也不能跟其他路線重複', 'warning')
  renamingId.value = ''
  toast('已改名')
}
function doRemove(r) {
  removeRoute(r.id)
  confirmDel.value = ''
  toast(`已刪除：${r.name}`)
}

// ── 分享 ──
const sharing = ref(false)
const shareOpen = ref(false)
const shareUrl = ref('')
async function share() {
  sharing.value = true
  try {
    const res = await props.fetcher('/starmap/nav/share', { method: 'POST', body: JSON.stringify(props.snapshot()) })
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) return toast(body?.message || '分享失敗，請稍後再試', 'danger')
    const href = router.resolve({ path: PLAYER_HOME, query: { tab: 'route', sub: 'plan', r: body.data.code } }).href
    shareUrl.value = new URL(href, window.location.origin).toString()
    shareOpen.value = true
  } finally {
    sharing.value = false
  }
}
</script>

<style scoped>
.rss-list { list-style: none; margin: 0; padding: 0; }
.rss-item { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1rem; padding: .6rem 0; border-bottom: 1px solid var(--sf-border); }
.rss-item:last-child { border-bottom: 0; }
.rss-item__main { flex: 1 1 16rem; min-width: 0; }
.rss-item__name { overflow-wrap: anywhere; }
.rss-item__actions { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; margin-left: auto; }
</style>
