<!--
  玩家頁「LOG 解析」：讀玩家自己的 Game.log，整理成中文事件時間軸＋本次遊玩回顧。

  移植自 Other-Game/StarCitizen/gamelog_reader（解析規則在 utils/gameLogRules.json，
  程式在 utils/gameLog.js）。**解析完全在瀏覽器裡做，Game.log 不會上傳到伺服器**。

  讀檔兩種方式：
    - 「選擇 Game.log」：一般的檔案選擇（<input type=file>），所有瀏覽器都能用，讀當下那一份。
      ⚠️ 這是預設的方式：遊戲常裝在 C:\Program Files 底下，Chrome／Edge 的 File System Access
      API 會把這類「系統資料夾」整個擋掉（選檔視窗直接說含有系統檔案、不能開），一般檔案選擇不受影響。
    - 「選擇並監看」（只有 Chrome／Edge）：showOpenFilePicker 拿到檔案控制代碼，可以「重新讀取」
      與「持續監看」——每 2 秒看檔案有沒有變長，只讀新增的部分（遊戲重開會重寫 Game.log，
      檔案變短就整份重讀）。遊戲裝在系統資料夾時會被擋，就只能用上面那種。
    - 拖放：先試著拿控制代碼（拿得到就能監看），拿不到就當一般檔案讀。
    - 「貼上文字」：直接貼一段 log 文字解析（例如隊友傳來的片段），一樣只在瀏覽器裡解析。

  「你」是誰：log 裡有登入紀錄（Handle[...]）就用它，沒有的話（例如只貼一段）用玩家頁登入的遊戲ID
  （playerName）。用來判斷哪一筆死亡是你的、可能是被誰殺的、原因是什麼（規則見 gameLogRules.json 的
  「擊殺／死亡紀錄」）。
-->
<template>
  <!-- 整個分頁都可以拖放 Game.log 進來 -->
  <div class="gamelog" :class="{ 'gamelog-drop': dragging }"
    @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="onDrop">
    <!-- 工具列：功能按鈕放最上面（比照倉庫／藍圖／艦隊） -->
    <div class="sf-toolbar align-items-center">
      <button type="button" class="btn btn-sm btn-primary" :disabled="loading" aria-label="選擇 Game.log" @click="fileInput?.click()">
        <i class="bi bi-file-earmark-text me-1"></i><span class="sf-btn-text">選擇 Game.log</span>
      </button>
      <template v-if="supportsPicker && !handle">
        <button type="button" class="btn btn-sm btn-success" :disabled="loading" aria-label="選擇並監看" @click="pickWatchFile">
          <i class="bi bi-broadcast me-1"></i><span class="sf-btn-text">選擇並監看</span>
        </button>
      </template>
      <template v-if="handle">
        <button type="button" class="btn btn-sm btn-primary" :disabled="loading" aria-label="重新讀取" @click="reload">
          <i class="bi bi-arrow-clockwise me-1"></i><span class="sf-btn-text">重新讀取</span>
        </button>
        <button type="button" class="btn btn-sm" :class="watching ? 'btn-secondary' : 'btn-success'"
          :disabled="loading" :aria-pressed="watching ? 'true' : 'false'" :aria-label="watching ? '停止監看' : '持續監看'" @click="toggleWatch">
          <i class="bi me-1" :class="watching ? 'bi-pause-fill' : 'bi-broadcast'"></i><span class="sf-btn-text">{{ watching ? '停止監看' : '持續監看' }}</span>
        </button>
      </template>
      <button type="button" class="btn btn-sm" :class="pasteOpen ? 'btn-secondary' : 'btn-info'"
        :aria-expanded="pasteOpen ? 'true' : 'false'" :aria-label="pasteOpen ? '收起貼上' : '貼上文字'" @click="pasteOpen = !pasteOpen">
        <i class="bi me-1" :class="pasteOpen ? 'bi-x-lg' : 'bi-clipboard'"></i><span class="sf-btn-text">{{ pasteOpen ? '收起貼上' : '貼上文字' }}</span>
      </button>
      <button v-if="fileName" type="button" class="btn btn-sm btn-warning" :disabled="loading" aria-label="清除" @click="clearAll"><i class="bi bi-eraser me-1"></i><span class="sf-btn-text">清除</span></button>
      <input ref="fileInput" type="file" accept=".log,.txt,text/plain" class="d-none" @change="onInputFile">
    </div>

    <!-- 貼上文字：直接貼一段 log 解析 -->
    <div v-if="pasteOpen" class="sf-drawer">
      <h3 class="sf-drawer__title"><i class="bi bi-clipboard me-1"></i>貼上文字</h3>
      <textarea v-model="pasteText" class="form-control font-monospace gamelog-paste" rows="8"
        placeholder="貼上 Game.log 的內容…" aria-label="貼上 Game.log 的內容" spellcheck="false"></textarea>
      <div class="d-flex flex-wrap align-items-center gap-2 mt-2">
        <button type="button" class="btn btn-sm btn-primary" :disabled="loading || !pasteText.trim()" @click="parsePasted">
          <i class="bi bi-play-fill me-1"></i>解析
        </button>
        <button type="button" class="btn btn-sm btn-warning" :disabled="!pasteText" @click="pasteText = ''">清除</button>
        <span class="gamelog-meta">{{ pasteLineCount }} 行</span>
      </div>
    </div>

    <div v-if="fileName || loading || error" :class="[cardClass, 'mb-3']">
      <div class="card-body py-2">
        <div v-if="fileName" class="gamelog-meta">
          <i class="bi bi-file-earmark me-1"></i>{{ fileName }} · {{ fmtSize(fileSize) }}
          <span v-if="readAt"> · 讀取於 {{ fmtClock(readAt) }}</span>
          <span v-if="watching" class="ms-2 gamelog-live"><i class="bi bi-circle-fill me-1"></i>監看中</span>
          <span v-if="playerId"> · 你的遊戲 ID：{{ playerId }}</span>
        </div>
        <div v-if="loading" class="progress my-1" role="progressbar" :aria-valuenow="Math.round(progress * 100)"
          aria-valuemin="0" aria-valuemax="100" style="height: 6px">
          <div class="progress-bar" :style="{ width: `${Math.round(progress * 100)}%` }"></div>
        </div>
        <div v-if="error" class="alert alert-danger py-2 my-1">{{ error }}</div>
      </div>
    </div>
    <div v-else class="gamelog-dropzone">
      <i class="bi bi-file-earmark-arrow-down me-1"></i>Game.log
    </div>

    <template v-if="fileName && !loading">
      <!-- 本次遊玩回顧 -->
      <div :class="[cardClass, 'mb-3']">
        <div class="card-body">
          <h3 class="sf-drawer__title"><i class="bi bi-journal-text me-1"></i>本次遊玩回顧</h3>
          <ul v-if="summary.length" class="mb-0 gamelog-summary">
            <li v-for="(s, i) in summary" :key="i">{{ s }}</li>
          </ul>
          <div v-else>這份 Game.log 裡沒有認得的事件。</div>
        </div>
      </div>

      <template v-if="events.length">
        <div class="sf-search sf-search--inline d-flex flex-wrap align-items-center gap-2 mb-2">
          <input v-model="query" type="search" class="form-control" style="max-width: 18rem"
            placeholder="搜尋事件" aria-label="搜尋事件">
          <select v-model="category" class="form-select w-auto" aria-label="分類">
            <option value="">全部分類</option>
            <option v-for="c in categoryOptions" :key="c.value" :value="c.value">{{ c.label }}</option>
          </select>
          <button v-if="query || category" type="button" class="btn btn-sm btn-warning" @click="query = ''; category = ''">清除篩選</button>
          <span class="ms-auto gamelog-meta">{{ rows.length }} 件</span>
        </div>

        <div :class="cardClass">
          <div class="card-body p-0">
            <div style="overflow-x: auto">
              <table class="table table-hover align-middle mb-0">
                <thead class="table-light">
                  <tr>
                    <SortTh :sort="logSort" field="when" class="ps-3" style="width: 9rem">時間</SortTh>
                    <SortTh :sort="logSort" field="text" class="pe-3">事件</SortTh>
                  </tr>
                </thead>
                <tbody>
                  <tr v-if="!rows.length"><td colspan="2" class="ps-3 text-muted">沒有符合條件的事件。</td></tr>
                  <tr v-for="(r, i) in shownRows" :key="i">
                    <td class="ps-3 text-nowrap">
                      <div>{{ casualTime(r.ev.when) }}</div>
                      <div class="gamelog-meta">{{ casualDate(r.ev.when) }}</div>
                    </td>
                    <td class="pe-3">
                      <div class="d-flex flex-wrap align-items-start gap-2">
                        <span class="flex-grow-1">
                          <span class="me-1">{{ r.ev.icon }}</span>{{ r.ev.text }}
                          <span v-if="r.count > 1" class="sf-tree-chip ms-1">連續 {{ r.count }} 次</span>
                        </span>
                        <button v-if="r.ev.line" type="button" class="btn btn-sm btn-info"
                          :aria-expanded="openLine === r.ev ? 'true' : 'false'" @click="openLine = openLine === r.ev ? null : r.ev">
                          {{ openLine === r.ev ? '收起原文' : '原始紀錄' }}
                        </button>
                      </div>
                      <!-- 明確數據：每個抓到的欄位；美化／對照過的附上 log 原文 -->
                      <dl v-if="r.ev.details?.length" class="gamelog-details mb-0 mt-1">
                        <div v-for="d in r.ev.details" :key="d.label" class="gamelog-detail">
                          <dt>{{ d.label }}</dt>
                          <dd>{{ d.value }}<code v-if="d.raw" class="ms-1">{{ d.raw }}</code></dd>
                        </div>
                      </dl>
                      <pre v-if="openLine === r.ev" class="gamelog-raw mb-0 mt-1">{{ r.ev.line }}</pre>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
        <div v-if="rows.length > shownCount" class="text-center mt-2">
          <button type="button" class="btn btn-sm btn-primary" @click="shownCount += PAGE">顯示更多</button>
        </div>
      </template>
    </template>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import SortTh from '@/components/SortTh.vue'
import { useTableSort } from '@/composables/useTableSort'
import { CATEGORY_LABELS, GameLogParser, casualDate, casualTime, summaryLines, timeline } from '@/utils/gameLog'

const props = defineProps({
  cardClass: { type: String, default: 'card' },
  /** 玩家頁登入的遊戲ID：log 裡沒有登入紀錄時，用它判斷哪一筆死亡／擊殺是「你」 */
  playerName: { type: String, default: '' },
})

const WATCH_MS = 2000
const PAGE = 200

let parser = null
const supportsPicker = typeof window !== 'undefined' && 'showOpenFilePicker' in window

const fileInput = ref(null)
const handle = shallowRef(null)      // FileSystemFileHandle（Chrome／Edge 才有）
const fileName = ref('')
const fileSize = ref(0)
const readAt = ref(null)
const events = shallowRef([])
const loading = ref(false)
const progress = ref(0)
const error = ref('')
const dragging = ref(false)
const watching = ref(false)
const query = ref('')
const category = ref('')
const shownCount = ref(PAGE)
const playerId = ref('')
const openLine = shallowRef(null)   // 正在看「原始紀錄」的事件
const pasteOpen = ref(false)
const pasteText = ref('')
const pasteLineCount = computed(() => (pasteText.value ? pasteText.value.split(/\r?\n/).filter(l => l.trim()).length : 0))

let offset = 0                       // 已經讀到第幾個 byte（只會停在換行之後）
let watchTimer = null
let polling = false

function newParser() {
  try {
    parser = new GameLogParser(undefined, { player: props.playerName })
    return true
  } catch (e) {
    error.value = `解析規則有問題：${e.message}`
    return false
  }
}

/** 整份重新解析：source 是 File（讀檔）或 { text, name }（貼上的文字） */
async function readWhole(source) {
  error.value = ''
  if (!newParser()) return
  loading.value = true
  progress.value = 0
  try {
    const text = typeof source.text === 'function' ? await source.text() : source.text
    const size = source.size ?? new Blob([text]).size
    await parser.parseText(text, p => { progress.value = p })
    offset = size
    fileName.value = source.name
    fileSize.value = size
    readAt.value = new Date()
    events.value = [...parser.events]
    playerId.value = parser.player || ''
    shownCount.value = PAGE
  } catch (e) {
    error.value = `讀取失敗：${e.message || e}`
  } finally {
    loading.value = false
  }
}

async function parsePasted() {
  if (!pasteText.value.trim()) return
  stopWatch()
  handle.value = null
  await readWhole({ text: pasteText.value, name: '貼上的文字' })
}

// 選檔後直接開始監看（Chrome／Edge 的 File System Access API；系統資料夾會被瀏覽器擋，見檔頭）
async function pickWatchFile() {
  try {
    const [h] = await window.showOpenFilePicker({
      types: [{ description: 'Game.log', accept: { 'text/plain': ['.log', '.txt'] } }],
    })
    stopWatch()
    handle.value = h
    await readWhole(await h.getFile())
    if (!error.value) toggleWatch()
  } catch (e) {
    if (e?.name !== 'AbortError') error.value = `無法開啟檔案：${e.message || e}`
  }
}

async function onInputFile(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  stopWatch()
  handle.value = null
  await readWhole(file)
}

async function onDrop(e) {
  dragging.value = false
  const item = e.dataTransfer?.items?.[0]
  stopWatch()
  // Chrome／Edge 拖放也拿得到檔案控制代碼，之後一樣可以重新讀取、持續監看
  if (item?.getAsFileSystemHandle) {
    try {
      const h = await item.getAsFileSystemHandle()
      if (h?.kind === 'file') {
        handle.value = h
        await readWhole(await h.getFile())
        return
      }
    } catch { /* 退回一般檔案 */ }
  }
  const file = e.dataTransfer?.files?.[0]
  if (file) {
    handle.value = null
    await readWhole(file)
  }
}

async function reload() {
  if (!handle.value) return
  try {
    await readWhole(await handle.value.getFile())
  } catch (e) {
    error.value = `重新讀取失敗：${e.message || e}`
  }
}

/** 只讀新增的部分：讀到最後一個換行為止，沒寫完的那一行留到下一次 */
async function pollOnce() {
  if (polling || !handle.value) return
  polling = true
  try {
    const file = await handle.value.getFile()
    if (file.size < offset) {         // 遊戲重開，Game.log 被重寫
      await readWhole(file)
      return
    }
    if (file.size === offset) return
    const bytes = new Uint8Array(await file.slice(offset).arrayBuffer())
    const lastNl = bytes.lastIndexOf(10)
    if (lastNl < 0) return
    const text = new TextDecoder('utf-8').decode(bytes.subarray(0, lastNl + 1))
    offset += lastNl + 1
    let added = false
    for (const line of text.split(/\r?\n/)) if (parser.parseLine(line)) added = true
    fileSize.value = file.size
    readAt.value = new Date()
    if (added) events.value = [...parser.events]
    playerId.value = parser.player || ''
  } catch (e) {
    error.value = `監看中斷：${e.message || e}`
    stopWatch()
  } finally {
    polling = false
  }
}

function toggleWatch() {
  if (watching.value) {
    stopWatch()
    return
  }
  watching.value = true
  pollOnce()
  watchTimer = setInterval(pollOnce, WATCH_MS)
}

function stopWatch() {
  watching.value = false
  clearInterval(watchTimer)
  watchTimer = null
}

function clearAll() {
  stopWatch()
  handle.value = null
  parser = null
  offset = 0
  fileName.value = ''
  fileSize.value = 0
  readAt.value = null
  events.value = []
  playerId.value = ''
  error.value = ''
  query.value = ''
  category.value = ''
}

onBeforeUnmount(stopWatch)

const summary = computed(() => summaryLines(events.value))

const categoryOptions = computed(() => [...new Set(events.value.map(e => e.category))]
  .map(c => ({ value: c, label: CATEGORY_LABELS[c] || c })))

// 新的在上面；連續重複的同一句合併成「連續 N 次」
const rows = computed(() => {
  const q = query.value.trim().toLowerCase()
  const list = events.value.filter(e => (!category.value || e.category === category.value)
    && (!q || e.text.toLowerCase().includes(q)))
  return timeline(list).reverse()
})
const logSort = useTableSort(rows, { accessors: {
  when: r => (r.ev.when ? new Date(r.ev.when).getTime() : null), text: r => r.ev.text,
} })
const shownRows = computed(() => logSort.sorted.value.slice(0, shownCount.value))

function fmtSize(n) {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  return `${Math.max(1, Math.round(n / 1024))} KB`
}

const fmtClock = d => d.toLocaleTimeString('zh-TW', { hour12: false })
</script>

<style scoped>
.gamelog-meta { color: var(--sf-text-muted); font-size: var(--sf-fs-sm); }
.gamelog-live { color: rgb(var(--bs-success-rgb)); }
.gamelog-live .bi { font-size: .6rem; vertical-align: middle; }
.gamelog-summary li { margin-bottom: .25rem; }
.gamelog-paste { font-size: var(--sf-fs-base); min-height: 10rem; }
.gamelog-details { display: flex; flex-wrap: wrap; gap: .25rem 1rem; font-size: var(--sf-fs-base); }
.gamelog-detail { display: flex; gap: .4rem; }
.gamelog-detail dt { font-weight: 400; color: var(--sf-text-muted); }
.gamelog-detail dd { margin: 0; color: var(--sf-text-strong); font-weight: 600; }
.gamelog-detail code { color: var(--sf-text-muted); font-weight: 400; font-size: .95em; }
.gamelog-raw {
  white-space: pre-wrap; word-break: break-all; font-size: var(--sf-fs-base);
  padding: .5rem .7rem; border-radius: 6px;
  background: var(--sf-panel-2); border: 1px solid var(--sf-border); color: var(--sf-text);
}
.gamelog { min-height: 12rem; border-radius: 10px; }
.gamelog-drop { outline: 2px dashed var(--sf-accent); outline-offset: 4px; }
.gamelog-dropzone {
  border: 2px dashed var(--sf-border); border-radius: 10px;
  padding: 2rem 1rem; text-align: center; font-size: var(--sf-fs-md); color: var(--sf-text-muted);
}
</style>
