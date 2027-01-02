<!--
  礦物參考查詢（唯讀）——掛在玩家頁 MyPlayerView 的「工具箱 › 礦物回波」（用 playerFetch）。
  後台的「礦物」頁是另一個東西（views/MiningView.vue：直接看礦物資料庫與中文
  對照），不用這個元件。取資料一律走 `fetcher` prop，不直接碰 api/index.js 的 miningApi。

  資料來源是 scunpacked-data（StarCitizenWiki 維護的解包資料集），由
  tasks/scdata_sync.py 定期同步，兩種東西都在裡面：

  - 礦床成分（parts）：某種礦床可能含哪些礦物、比例區間（%）、出現機率——
    右側「礦物訊號參考」用這個。
  - 單顆訊號值（signature）：船艦感測器掃到單顆這種礦床時回傳的雷達截面
    基準值（RS）。一叢礦石是這個值的整數倍（遊戲內一叢最多 10 顆），
    例如單顆 3000、掃到 3 顆一叢畫面上就會顯示 9000——左側「回波」就是
    拿玩家輸入的掃描值去反查「單顆值 × 1~10 顆」有沒有對得上。
    少數 FPS 徒手採礦專用的項目沒有這個值（船艦掃描器用不到），
    比對時會被排除。

  兩者都是**靜態**的遊戲設定值，隨改版由 scdata sync 更新，跟玩家實際
  掃描當下看到的畫面應該一致（除非該版本剛好還沒同步到）。

  礦物、礦床、地點的中文名稱都來自 src/sc_zh.py（社群翻譯包 + 少數標準地質/
  天文學術語），查不到就顯示英文名，不會讓畫面掛掉——詳見該檔案的檔頭說明。

  資料量小（目前約 270 個礦床、60 個地點群組），後端 /mining/deposits、
  /mining/locations 都是一次回全部、不分頁，左右兩側的比對/搜尋都在前端做。

  礦物卡片的售價（UEX，同步項目「UEX 價格」）：精煉品／原礦各自能賣的終端（/mining/sell-prices），
  資料是玩家回報的價格，附更新日期；沒有資料就顯示「—」，不自己估價。

  ⚠️ 同一種礦物在不同礦床/尺寸下，單顆基準訊號值常常不一樣（例如
  Hephaestanite 實際同時有 4000/4180/4210/4255/4700 好幾種）。這裡**不**
  合成單一「代表值」——訊號值本質上是「礦床尺寸/稀有度」的屬性，不是
  「礦物」的屬性，常見礦物幾乎都會被最常見的礦床尺寸吃到同一個基準值，
  選代表值等於沒有鑑別度（實測過，踩過這個坑）。改成老實列出每一筆
  真實礦床各自的資料，點開一列才展開那一列**自己的** 1~10 倍格子，
  不是綜合出來的數字。

  礦物卡片的精煉資料（UEX）：精煉產量加成（含近 7／30 天，整份資料沒有就不顯示該欄）與
  精煉站估算容量 %（/mining/refinery-capacities，用終端名稱對上）；精煉方式表列 UEX 全部方式的
  產率／成本／速度等級，有玩家紀錄才帶產出率等數值。精煉試算有玩家紀錄的產出率時算數字
  （含預估收入／利潤 vs 直接賣原礦，用售價表的最高賣價），沒有就只列站點 × 方式的推薦排序。
  售價、精煉這兩塊是共用元件（components/MineralSellPanel.vue、MineralRefinePanel.vue，資料與試算在
  composables/useMineralMarket.js），資料庫「礦物」每一列的「售價」「精煉」按鈕開的視窗也是它們。
-->
<template>
  <div class="mining-echo">
    <div class="row g-3 g-lg-4">
      <!-- ══ 左：回波（輸入掃描訊號值 → 反查礦床＋顆數）══ -->
      <div class="col-12 col-lg-6">
        <div class="mining-echo__label">
          <span>回波</span>
        </div>
        <div class="mining-echo__search mb-3">
          <i class="bi bi-search"></i>
          <input v-model="resonanceInput" type="number" min="0" step="1"
            placeholder="輸入掃描到的訊號值（RS）" aria-label="輸入掃描到的訊號值">
          <button type="button" class="btn btn-sm btn-warning mining-echo__clear"
            :disabled="resonanceInput === ''" @click="resonanceInput = ''">
            <i class="bi bi-x-lg me-1"></i>清除
          </button>
        </div>

        <div v-if="loadingDeposits" class="mining-echo__panel text-center py-4">
          <span class="spinner-border spinner-border-sm me-2"></span>載入中…
        </div>
        <div v-else-if="resonanceInput === ''" class="mining-echo__panel mining-echo__panel--empty text-center py-4">
          —
        </div>
        <div v-else-if="!signatureMatches.length" class="mining-echo__panel mining-echo__panel--empty text-center py-4">
          沒有礦床的「單顆訊號值 × 顆數」對得上 {{ resonanceInput }}
        </div>
        <template v-else>
          <div class="mining-echo__panel mining-echo__panel--result">
            <span class="mining-echo__pill">
              <i class="bi bi-check-lg"></i>MATCH ACQUIRED
            </span>
            <h3 class="mining-echo__title">{{ depositLabel(bestMatch) }}</h3>

            <div class="mining-echo__stats">
              <div class="mining-echo__stat">
                <div class="mining-echo__stat-label">CLUSTER SIZE</div>
                <div class="mining-echo__stat-value">{{ bestMatch.rock_count }} <small>RCKS</small></div>
              </div>
              <div class="mining-echo__stat mining-echo__stat--accent">
                <div class="mining-echo__stat-label">TARGET RS</div>
                <div class="mining-echo__stat-value">{{ fmtInt(bestMatch.expected) }} <small>SIG</small></div>
              </div>
              <div class="mining-echo__stat">
                <div class="mining-echo__stat-label">BASE RS</div>
                <div class="mining-echo__stat-value mining-echo__stat-value--ok">{{ fmtInt(bestMatch.signature) }} <small>× {{ bestMatch.rock_count }}</small></div>
              </div>
            </div>

            <!-- 可能礦物：每種一行 -->
            <div class="mining-echo__hint mb-0">
              <div>可能礦物：</div>
              <div v-for="(p, i) in bestMatch.parts || []" :key="i" class="mining-echo__part">{{ partLine(p) }}</div>
              <div v-if="!bestMatch.parts?.length">—</div>
            </div>
          </div>

          <button v-if="signatureMatches.length > 1" type="button"
            class="mining-echo__diagnostics-toggle" :aria-expanded="showDiagnostics ? 'true' : 'false'"
            :aria-controls="`${mineralListId}-diagnostics`" @click="showDiagnostics = !showDiagnostics">
            RUN FULL DIAGNOSTICS（還有 {{ signatureMatches.length - 1 }} 筆吻合）
            <i class="bi" :class="showDiagnostics ? 'bi-chevron-up' : 'bi-chevron-down'"></i>
          </button>

          <div v-show="showDiagnostics" :id="`${mineralListId}-diagnostics`" class="mining-echo__panel mining-echo__panel--table mt-2">
            <div style="overflow-x:auto">
              <table class="table table-hover align-middle mb-0 mining-echo__table">
                <thead>
                  <tr>
                    <SortTh :sort="matchSort" field="deposit" class="ps-3">礦床</SortTh>
                    <SortTh :sort="matchSort" field="tier">Tier</SortTh>
                    <SortTh :sort="matchSort" field="rock_count">顆數</SortTh>
                    <SortTh :sort="matchSort" field="expected">對應訊號值</SortTh>
                    <SortTh :sort="matchSort" field="signature">單顆訊號值</SortTh>
                    <SortTh :sort="matchSort" field="parts" class="pe-3">可能礦物</SortTh>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(m, idx) in matchSort.sorted.value" :key="idx">
                    <td class="ps-3 fw-semibold">{{ depositLabel(m) }}</td>
                    <td>
                      <span v-if="m.tier" class="sf-chip">{{ m.tier }}</span>
                      <span v-else>—</span>
                    </td>
                    <td>{{ m.rock_count }} 顆</td>
                    <td>{{ fmtInt(m.expected) }}</td>
                    <td>{{ fmtInt(m.signature) }}</td>
                    <td class="pe-3">
                      <div v-for="(p, i) in m.parts || []" :key="i" class="text-nowrap">{{ partLine(p) }}</div>
                      <span v-if="!m.parts?.length">—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </template>

      </div>

      <!-- ══ 右：礦物訊號參考（輸入名稱 → 列出每一筆真實礦床各自的數字）══ -->
      <div class="col-12 col-lg-6">
        <div class="mining-echo__label">
          <span>礦物訊號參考</span>
        </div>
        <!-- 跟「查詢 › 持有藍圖」的名稱欄位同一套互動：打部分文字 → 下拉列出可能的礦物 →
             點選或用方向鍵＋Enter 選定，下面才顯示那一種礦物（純打字不會顯示結果） -->
        <div class="mining-echo__search mb-3">
          <i class="bi bi-search"></i>
          <input :value="mineralQuery" type="text" placeholder="輸入礦物名稱或 UEX 縮寫…"
            role="combobox" aria-autocomplete="list" aria-label="礦物名稱"
            :aria-expanded="showMineralSuggest ? 'true' : 'false'" :aria-controls="mineralListId"
            :aria-activedescendant="mineralHighlight >= 0 ? `${mineralListId}-${mineralHighlight}` : undefined"
            autocomplete="off"
            @input="onMineralInput($event.target.value)" @focus="showMineralSuggest = !!mineralQuery.trim()"
            @keydown="onMineralKeydown" @blur="onMineralBlur">
          <button type="button" class="btn btn-sm btn-warning mining-echo__clear"
            :disabled="!mineralQuery && !selectedMineralKey" @mousedown.prevent="clearMineral">
            <i class="bi bi-x-lg me-1"></i>清除
          </button>
          <ul v-if="showMineralSuggest" :id="mineralListId" role="listbox" class="mining-echo__suggest">
            <li v-if="!mineralSuggestions.length" class="mining-echo__suggest-hint">沒有符合的礦物</li>
            <li v-for="(g, i) in mineralSuggestions" v-else :id="`${mineralListId}-${i}`" :key="g.resource_key"
              role="option" :aria-selected="i === mineralHighlight"
              class="mining-echo__suggest-item" :class="{ 'is-active': i === mineralHighlight }"
              @mousedown.prevent="pickMineral(g)" @mousemove="mineralHighlight = i">
              {{ mineralLabel(g) }}<span v-if="g.uex?.code" class="mining-echo__suggest-code">{{ g.uex.code }}</span>
            </li>
          </ul>
        </div>

        <!-- 打開後每張礦物卡片多列「包含這種礦物的礦床」（只列機率 100% 的；含量、單顆訊號值）；
             名稱有「小行星」「礦床」的（Asteroid／Deposit）預設不列，打開第二個才列 -->
        <div class="sf-pills mb-2">
          <SfToggle v-model="showContaining">顯示包含此礦物的礦床</SfToggle>
          <SfToggle v-if="showContaining" v-model="showGenericDeposits">包含小行星、礦床</SfToggle>
        </div>

        <div v-if="loadingDeposits" class="mining-echo__panel text-center py-4">
          <span class="spinner-border spinner-border-sm me-2"></span>載入中…
        </div>
        <!-- 沒有選定也沒有釘選時只顯示「—」（跟左側「回波」同樣的空狀態樣式；不放操作說明） -->
        <div v-else-if="!displayGroups.length" class="mining-echo__panel mining-echo__panel--empty text-center py-4">
          —
        </div>
        <div v-else class="mining-echo__mineral-list">
          <!-- 釘選的礦物常駐顯示（存在這台瀏覽器），後面接目前選定、還沒釘選的那一種 -->
          <div v-for="g in displayGroups" :key="g.resource_key" class="mining-echo__panel mb-2"
            :class="{ 'mining-echo__panel--pinned': isPinned(g) }">
            <!-- 每張卡片的資料只取一次（card(g) 是每種礦物各自快取的 computed，見 script） -->
            <template v-for="c in [card(g)]" :key="g.resource_key">
            <div class="d-flex align-items-start gap-2 mb-1">
            <h3 class="mining-echo__title mb-0 flex-grow-1" style="font-size: var(--sf-fs-md)">
              <i v-if="isPinned(g)" class="bi bi-pin-angle-fill me-1 mining-echo__pin-icon" aria-label="已釘選"></i>
              {{ mineralLabel(g) }}
              <!-- UEX 商品縮寫（交易／價格網站用的代碼，例如 QUAN） -->
              <span v-if="g.uex?.code" class="sf-chip sf-chip--accent ms-1" :title="`UEX：${g.uex.name || ''}`">{{ g.uex.code }}</span>
              <span v-if="c.own[0]?.tier" class="sf-chip ms-1">{{ c.own[0].tier }}</span>
            </h3>
            <button type="button" class="btn btn-sm text-nowrap" :class="isPinned(g) ? 'btn-warning' : 'btn-success'"
              :aria-pressed="isPinned(g) ? 'true' : 'false'" @click="togglePin(g)">
              <i class="bi me-1" :class="isPinned(g) ? 'bi-pin-angle-fill' : 'bi-pin-angle'"></i>{{ isPinned(g) ? '取消釘選' : '釘選' }}
            </button>
            </div>
            <p v-if="c.locations.length" class="mining-echo__hint mb-2">
              可能出現地點：
              <span v-for="loc in c.locations" :key="loc.system + '/' + loc.location_name"
                class="sf-chip sf-chip--accent me-1" :title="loc.system">
                {{ depositPlaceLabel(loc) }}
              </span>
            </p>
            <template v-if="c.own.length">
              <div v-for="own in c.own" :key="own.signature" class="mb-2">
                <!-- 極少數礦物（Carinite、Janalite）自己的礦床有兩種單顆值，才另外標出來 -->
                <div v-if="c.own.length > 1" class="mining-echo__hint mb-1">
                  單顆 {{ fmtInt(own.signature) }}
                </div>
                <div class="mining-echo__grid">
                  <div v-for="step in signatureSteps(own.signature)" :key="step.n" class="mining-echo__cell">
                    <div class="mining-echo__cell-mult">{{ step.n }}X</div>
                    <div class="mining-echo__cell-label">SIGNATURE</div>
                    <div class="mining-echo__cell-value">{{ fmtInt(step.value) }}</div>
                  </div>
                </div>
              </div>
            </template>
            <p v-else class="mining-echo__hint mb-0">
              單顆訊號值：—
            </p>
            <!-- 售價（UEX）：原礦與精煉品各自能賣的終端（components/MineralSellPanel.vue，資料庫「礦物」的「售價」視窗也用它） -->
            <MineralSellPanel :market="market" :group="g" class="mt-2" />
            <!-- 精煉產量加成、精煉方式、精煉試算（components/MineralRefinePanel.vue，資料庫「礦物」的「精煉」視窗也用它） -->
            <MineralRefinePanel :market="market" :group="g" class="mt-2" />
            <!-- 包含這種礦物的礦床（勾選「顯示包含此礦物的礦床」才列） -->
            <div v-if="showContaining" class="mt-2">
              <div class="mining-echo__hint mb-1">包含這種礦物的礦床（機率 100%，{{ c.contain.length }}）：</div>
              <div v-if="!c.contain.length" class="mining-echo__hint">—</div>
              <div v-else style="overflow-x:auto">
                <table class="table align-middle mb-0 mining-echo__table">
                  <thead>
                    <tr>
                      <SortTh :sort="containSort" field="deposit" class="ps-2">礦床</SortTh>
                      <SortTh :sort="containSort" field="tier">Tier</SortTh>
                      <SortTh :sort="containSort" field="range">含量</SortTh>
                      <SortTh :sort="containSort" field="signature" class="pe-2 text-end">單顆訊號值</SortTh>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="d in c.containRows" :key="d.key">
                      <td class="ps-2">{{ depositLabel(d) }}</td>
                      <td><span v-if="d.tier" class="sf-chip">{{ d.tier }}</span><span v-else>—</span></td>
                      <td class="text-nowrap">{{ fmtRange(d.min_percentage, d.max_percentage) }}</td>
                      <td class="pe-2 text-end">{{ fmtInt(d.signature) }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
            </template>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { placesOf } from '@/utils/mineralPlaces'
import SfToggle from '@/components/SfToggle.vue'
import { ref, computed, reactive, watch, effectScope, onScopeDispose } from 'vue'
import SortTh from '@/components/SortTh.vue'
import { useTableSort } from '@/composables/useTableSort'
import { ownSignatures as mineralOwnSignatures } from '@/utils/miningSignature'
import { useMineralMarket } from '@/composables/useMineralMarket'
import MineralSellPanel from '@/components/MineralSellPanel.vue'
import MineralRefinePanel from '@/components/MineralRefinePanel.vue'

const props = defineProps({
  /** 帶身分的 fetch（後台用 apiFetch、玩家頁用 playerFetch），回傳 Response 或 null */
  fetcher: { type: Function, required: true },
  /**
   * 是否為目前可見的分頁。玩家頁的分頁全部用 v-show（切分頁不重新掛載，
   * 保留使用者輸入到一半的內容），代表這個元件在玩家一進頁面時就已經
   * 掛載了——如果 onMounted 就無條件打兩支 API，等於每個玩家每次開
   * 個人頁都會抓一份礦物參考表，即使他根本沒點進「礦物回波」。
   * 所以資料改成「第一次變成可見時才載入」，之後切走再切回來不重載。
   * 預設值 true（獨立頁面掛載時一進頁就載入）。
   */
  active: { type: Boolean, default: true },
})

// 售價、精煉產量加成、精煉方式、精煉試算（composables/useMineralMarket.js）；loadData 會用到，要先建立
const market = useMineralMarket(props.fetcher)

// ── 資料載入（第一次 active 變 true 時才載入一次）───────────────────
const deposits = ref([])
const locations = ref([])
const loadingDeposits = ref(false)
let loaded = false

async function loadData() {
  if (loaded) return
  loaded = true
  loadingDeposits.value = true
  try {
    market.loadRefinery()   // 精煉資料（產量加成、方式、估算容量），跟礦床資料一起開始載
    const [depRes, locRes] = await Promise.all([
      props.fetcher('/mining/deposits'),
      props.fetcher('/mining/locations'),
    ])
    const depData = depRes ? await depRes.json().catch(() => null) : null
    deposits.value = depData?.success ? (depData.data || []) : []
    const locData = locRes ? await locRes.json().catch(() => null) : null
    locations.value = locData?.success ? (locData.data || []) : []
  } finally {
    loadingDeposits.value = false
  }
}

watch(() => props.active, (v) => { if (v) loadData() }, { immediate: true })

// ── 共用：把所有礦床的成分攤平成一份清單，帶著所屬礦床脈絡 ──────────
const flatParts = computed(() => {
  const rows = []
  for (const d of deposits.value) {
    for (const p of (d.parts || [])) {
      rows.push({
        deposit_id: d._id, deposit_name: d.deposit_name, deposit_name_zh: d.deposit_name_zh,
        tier: d.tier, signature: d.signature,
        resource_key: p.resource_key, resource_name: p.resource_name,
        resource_name_zh: p.resource_name_zh, uex: p.uex,
        min_percentage: p.min_percentage, max_percentage: p.max_percentage,
        probability: p.probability,
      })
    }
  }
  return rows
})

function mineralLabel(p) {
  if (p.resource_name_zh) return `${p.resource_name_zh}（${p.resource_name || p.resource_key}）`
  return p.resource_name || p.resource_key
}

// 「其他可能」表格（第一筆是最佳結果，另外顯示）
const otherMatches = computed(() => signatureMatches.value.slice(1))
const matchSort = useTableSort(otherMatches, { accessors: {
  deposit: m => depositLabel(m), parts: m => partsSummary(m.parts),
} })

function depositLabel(d) {
  if (d.deposit_name_zh) return `${d.deposit_name_zh}（${d.deposit_name}）`
  return d.deposit_name
}

// 礦床地點（傳地點物件，中文用後端給的 location_name_zh）；跟 utils/uexCommodity.js 的 locationLabel（傳名稱字串）不同
function depositPlaceLabel(loc) {
  if (loc.location_name_zh) return `${loc.location_name_zh}（${loc.location_name}）`
  return loc.location_name
}

function fmtRange(min, max) {
  if (min === null || min === undefined || max === null || max === undefined) return '—'
  return `${min}–${max}%`
}

function fmtInt(v) {
  if (v === null || v === undefined) return '—'
  return Math.round(v).toLocaleString('en-US')
}

/** 可能礦物的一行：「中文（English）10–30%」 */
function partLine(p) {
  return `${mineralLabel(p)} ${fmtRange(p.min_percentage, p.max_percentage)}`
}

function partsSummary(parts) {
  if (!parts || !parts.length) return '—'
  return parts.map(p => {
    const label = mineralLabel(p)
    const range = fmtRange(p.min_percentage, p.max_percentage)
    return `${label} ${range}`
  }).join('、')
}

// ── 左：回波 —— 輸入船艦掃描訊號值 → 反查「單顆基準值 × 1~10 顆」───────
//
// 遊戲內一叢礦石最多 10 顆，掃描器回傳的整叢訊號值（RS）是「單顆基準值 × 顆數」
// 的整數倍（例如鐵礦單顆 4,270，兩顆 8,540）——確定性的算式，不是有 ± 誤差的範圍，
// 所以只列「剛好等於」的組合（只容許 0.5 以內的小數捨入）。
const SIGNATURE_ROUNDING = 0.5

const resonanceInput = ref('')

// 使用者改輸入值時，先前展開的完整診斷區塊沒必要留著（結果已經不一樣了）。
const showDiagnostics = ref(false)
watch(resonanceInput, () => { showDiagnostics.value = false })

const signatureMatches = computed(() => {
  const v = parseFloat(resonanceInput.value)
  if (!v || Number.isNaN(v) || v <= 0) return []

  const seen = new Set()
  const matches = []
  for (const d of deposits.value) {
    const sig = d.signature
    if (!sig || sig <= 0) continue
    // 同一種礦床在資料集裡常常有好幾個變體（一般/大顆/小顆模型），
    // 成分與單顆訊號值完全一樣——用「礦床名稱＋Tier＋顆數」去重，
    // 不然畫面會出現好幾筆一模一樣的結果。
    const dedupeKey = `${d.deposit_name}__${d.tier}`
    for (let n = 1; n <= 10; n++) {
      const expected = sig * n
      if (Math.abs(v - expected) > SIGNATURE_ROUNDING) continue
      const key = `${dedupeKey}__${n}`
      if (seen.has(key)) continue
      seen.add(key)
      matches.push({
        deposit_name: d.deposit_name, deposit_name_zh: d.deposit_name_zh,
        tier: d.tier, rock_count: n, signature: sig,
        expected, parts: d.parts,
      })
    }
  }
  // 都是剛好吻合；顆數少的在前（一叢 2 顆比 8 顆常見），同顆數照礦床名稱
  matches.sort((a, b) => a.rock_count - b.rock_count
    || (a.deposit_name || '').localeCompare(b.deposit_name || ''))
  return matches
})

// 排序後的第一筆（顆數最少的吻合）放主結果卡。
const bestMatch = computed(() => signatureMatches.value[0] || null)

// ── 右：礦物訊號參考 —— 輸入名稱（中/英皆可）→ 依礦物分組列出礦床明細 ─
//
// 刻意不合成單一「代表值」：訊號值本質上是「礦床尺寸/稀有度」的屬性，
// 不是「礦物」的屬性，常見礦物在最常見的礦床尺寸下幾乎都收斂到同一個
// 基準值，選代表值等於沒有鑑別度（實測踩過這個坑）。所以這裡老實列出
// 「這種礦物」底下每一筆真實存在的礦床，各自的 tier／比例／機率／
// 單顆訊號值都是資料庫裡真實的那一筆，一個都沒有被合併或統計過。
const mineralQuery = ref('')

const mineralGroups = computed(() => {
  const byKey = new Map()
  for (const p of flatParts.value) {
    if (!byKey.has(p.resource_key)) {
      byKey.set(p.resource_key, {
        resource_key: p.resource_key, resource_name: p.resource_name,
        resource_name_zh: p.resource_name_zh, uex: p.uex, deposits: [],
      })
    }
    byKey.get(p.resource_key).deposits.push(p)
  }
  return Array.from(byKey.values())
    // 資料集裡還沒補名字的佔位項目（"<= PLACEHOLDER =>"）不列出
    .filter(g => !(g.resource_name || '').includes('PLACEHOLDER'))
    .sort((a, b) => mineralLabel(a).localeCompare(mineralLabel(b), 'zh-Hant'))
})

// 名稱欄位的候選：子字串「包含」比對（中文、英文、resource key、UEX 縮寫），最多列 20 筆。
// 開頭就對上的排前面，比較接近輸入的意思（打「Ti」先出 Titanium 而不是 Hephaestanite）。
const MINERAL_SUGGEST_MAX = 20
const mineralListId = `mining-mineral-${Math.random().toString(36).slice(2, 8)}`
const selectedMineralKey = ref('')
const showMineralSuggest = ref(false)
const mineralHighlight = ref(-1)

const mineralSuggestions = computed(() => {
  const raw = mineralQuery.value.trim()
  if (!raw) return []
  const q = raw.toLowerCase()
  const fields = g => [(g.resource_name || '').toLowerCase(), g.resource_name_zh || '',
    (g.resource_key || '').toLowerCase(), (g.uex?.code || '').toLowerCase()]
  return mineralGroups.value
    .filter(g => fields(g).some(f => f.includes(q) || f.includes(raw)))
    .map(g => ({ g, starts: fields(g).some(f => f.startsWith(q) || f.startsWith(raw)) }))
    .sort((a, b) => Number(b.starts) - Number(a.starts))
    .slice(0, MINERAL_SUGGEST_MAX)
    .map(x => x.g)
})

// 下面只顯示選定的那一種礦物；純打字（還沒選）不顯示結果
const filteredMineralGroups = computed(() =>
  mineralGroups.value.filter(g => g.resource_key === selectedMineralKey.value))

// ── 釘選：好幾種礦物常駐顯示（存在這台瀏覽器的 localStorage；讀寫失敗就只在這次有效）──
const PIN_KEY = 'sc_mining_pinned_minerals'
const CONTAINING_KEY = 'sc_mining_show_containing'
const PIN_MAX = 20
function readStore(key, fallback) {
  try {
    const raw = localStorage.getItem(key)
    return raw === null ? fallback : JSON.parse(raw)
  } catch { return fallback }
}
function writeStore(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* 私密視窗等情況存不了，忽略 */ }
}
const storedPins = readStore(PIN_KEY, [])
const pinnedKeys = ref(Array.isArray(storedPins) ? storedPins.filter(k => typeof k === 'string').slice(0, PIN_MAX) : [])
watch(pinnedKeys, v => writeStore(PIN_KEY, v), { deep: true })
const showContaining = ref(readStore(CONTAINING_KEY, false) === true)
watch(showContaining, v => writeStore(CONTAINING_KEY, v))
const GENERIC_KEY = 'sc_mining_show_generic_deposits'
const showGenericDeposits = ref(readStore(GENERIC_KEY, false) === true)
watch(showGenericDeposits, v => writeStore(GENERIC_KEY, v))
// 名稱有「小行星」「礦床」的礦床（英文 Asteroid／Deposit）：預設不列在「包含這種礦物的礦床」
const GENERIC_DEPOSIT_RE = /小行星|礦床|asteroid|deposit/i
function isGenericDeposit(d) {
  return GENERIC_DEPOSIT_RE.test(`${d.deposit_name_zh || ''} ${d.deposit_name || ''}`)
}

function isPinned(g) { return pinnedKeys.value.includes(g.resource_key) }
function togglePin(g) {
  if (isPinned(g)) pinnedKeys.value = pinnedKeys.value.filter(k => k !== g.resource_key)
  else pinnedKeys.value = [...pinnedKeys.value, g.resource_key].slice(-PIN_MAX)
}
// 釘選的（照釘選順序）＋目前選定但還沒釘選的
const displayGroups = computed(() => {
  const byKey = new Map(mineralGroups.value.map(g => [g.resource_key, g]))
  const out = pinnedKeys.value.map(k => byKey.get(k)).filter(Boolean)
  for (const g of filteredMineralGroups.value) if (!isPinned(g)) out.push(g)
  return out
})

// ── 售價、精煉產量加成、精煉方式、精煉試算：composables/useMineralMarket.js（資料庫「礦物」的視窗也用同一套）──
watch(displayGroups, groups => market.loadSellFor(groups), { immediate: true })

// ── 每張礦物卡片的資料快取：每種礦物（resource_key）一組 computed，只在自己的依賴變了才重算 ──
//    （售價、精煉的部分在 MineralSellPanel／MineralRefinePanel，各自用 market.card()）
const cardScope = effectScope()
onScopeDispose(() => cardScope.stop())
const cardCache = new Map()   // resource_key → { group, view }
function card(group) {
  const hit = cardCache.get(group.resource_key)
  if (hit && hit.group === group) return hit.view
  const view = cardScope.run(() => {
    const contain = computed(() => containingDeposits(group))
    return reactive({
      own: computed(() => ownSignatures(group)),
      locations: computed(() => locationsFor(group)),
      contain,
      containRows: computed(() => containSort.sortList(contain.value)),
    })
  })
  cardCache.set(group.resource_key, { group, view })
  return view
}

// ── 包含這種礦物的礦床：只列機率 100%（這種礦床一定含有這種礦物）的那幾筆，
//    同名同 Tier 同數字的變體去重 ──
function containingDeposits(group) {
  const seen = new Set()
  const rows = []
  for (const d of group.deposits) {
    if (!(d.probability >= 1)) continue
    if (!showGenericDeposits.value && isGenericDeposit(d)) continue
    const key = [d.deposit_name, d.tier, d.signature, d.min_percentage, d.max_percentage, d.probability].join('|')
    if (seen.has(key)) continue
    seen.add(key)
    rows.push({ ...d, key })
  }
  return rows.sort((a, b) => (b.max_percentage || 0) - (a.max_percentage || 0)
    || depositLabel(a).localeCompare(depositLabel(b), 'zh-Hant'))
}
const containSort = useTableSort(null, { accessors: {
  deposit: d => depositLabel(d), range: d => d.max_percentage,
} })


function onMineralInput(value) {
  mineralQuery.value = value
  selectedMineralKey.value = ''   // 文字改了就撤銷上一次的選定
  mineralHighlight.value = -1
  showMineralSuggest.value = !!value.trim()
}

function pickMineral(g) {
  if (!g) return
  mineralQuery.value = mineralLabel(g)
  selectedMineralKey.value = g.resource_key
  showMineralSuggest.value = false
}

function clearMineral() {
  mineralQuery.value = ''
  selectedMineralKey.value = ''
  showMineralSuggest.value = false
}

function onMineralKeydown(event) {
  if (event.key === 'Escape') { showMineralSuggest.value = false; return }
  const list = mineralSuggestions.value
  if (!showMineralSuggest.value || !list.length) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    mineralHighlight.value = (mineralHighlight.value + 1) % list.length
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    mineralHighlight.value = mineralHighlight.value <= 0 ? list.length - 1 : mineralHighlight.value - 1
  } else if (event.key === 'Enter') {
    event.preventDefault()
    pickMineral(list[mineralHighlight.value >= 0 ? mineralHighlight.value : 0])
  }
}

function onMineralBlur() {
  // 延遲關閉，讓候選的 mousedown 先選定（跟 AutocompleteField.vue 同樣的理由）
  setTimeout(() => { showMineralSuggest.value = false }, 120)
}

// 每種礦物「自己那個礦床」的單顆訊號值 —— 礦床名稱跟礦物名稱相同的那一筆
// （例如「Hephaestanite (R)」礦床，成分 100% 是 Hephaestanite），也就是
// 掃描器掃到一顆純的這種礦石時讀到的值。其他礦床（Shale／Gneiss／小行星…）
// 的訊號值是那個礦床本身的屬性，跟「查的是哪種礦物」無關，列出來只會讓
// 畫面變成一長串幾乎都是 4000 的數字，所以不顯示。
//
// 同名礦床常有好幾筆（成分比例區間不同的變體），但單顆訊號值相同，依值去重；
// 真的有兩種值的（Carinite、Janalite：3000／4000）兩組都列。
// 名稱寫法不一致的（Stileron (Ore) ↔ Stileron、Raw Ouratite ↔ Ouratite）
// 由 utils/miningSignature.js 處理，後台礦物資料庫頁共用同一份。
function ownSignatures(group) {
  return mineralOwnSignatures(group.resource_name, group.deposits)
}

/** 單顆訊號值 × 1~10 顆（整叢掃描值），用的是礦物自己礦床的真實值，不是合成的。 */
function signatureSteps(signature) {
  return Array.from({ length: 10 }, (_, i) => ({ n: i + 1, value: signature * (i + 1) }))
}

function locationsFor(group) {
  const depositIds = new Set(group.deposits.map(d => d.deposit_id))
  const seen = new Set()
  const result = []
  for (const loc of locations.value) {
    let hit = false
    for (const g of (loc.groups || [])) {
      for (const dep of (g.deposits || [])) {
        if (depositIds.has(dep.resource_uuid)) { hit = true; break }
      }
      if (hit) break
    }
    if (!hit) continue
    for (const { system, name, name_zh } of placesOf(loc)) {
      const key = `${system}/${name}`
      if (!name || seen.has(key)) continue
      seen.add(key)
      result.push({ system, location_name: name, location_name_zh: name_zh })
    }
  }
  return result.sort((a, b) => (a.system || '').localeCompare(b.system || '') || a.location_name.localeCompare(b.location_name))
}
</script>

<style scoped>
/* 「終端機」風格的卡片：版面自成一體，但顏色跟著網站主題（--sf-*）。 */
.mining-echo {
  /* 顏色一律取網站主題（assets/scifi-theme.css 的 --sf-*），換強調色、切亮底會跟著變 */
  --me-bg: var(--sf-bg-2);
  --me-panel: var(--sf-panel);
  /* 大區塊（搜尋框、結果面板）半透明，透出頁面背景，跟其他分頁的卡片一致；下拉選單維持不透明 */
  --me-panel-glass: linear-gradient(165deg, rgba(var(--sf-panel-rgb, 18, 26, 43), .55) 0%, rgba(var(--sf-panel-2-rgb, 12, 18, 32), .45) 100%);
  --me-border: rgba(var(--sf-accent-rgb), .35);
  --me-border-hi: rgba(var(--sf-accent-rgb), .7);
  --me-accent: var(--sf-accent);
  --me-text: var(--sf-text);
  --me-text-dim: var(--sf-text-muted);
  font-variant-numeric: tabular-nums;
}
:root[data-sf-mode='light'] .mining-echo {
  --me-panel-glass: linear-gradient(165deg, rgba(var(--sf-panel-rgb, 255, 255, 255), .78) 0%, rgba(var(--sf-panel-2-rgb, 246, 248, 252), .70) 100%);
}

.mining-echo__label {
  display: flex;
  align-items: center;
  gap: .5rem;
  font-size: var(--sf-fs-sm);
  font-weight: 700;
  letter-spacing: .12em;
  color: var(--me-accent);
  margin-bottom: .6rem;
}
.mining-echo__label::before,
.mining-echo__label::after {
  content: '';
  flex: 1 1 auto;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--me-border-hi), transparent);
}

.mining-echo__search {
  position: relative;
  display: flex;
  align-items: center;
  gap: .5rem;
  background: var(--me-panel-glass);
  border: 1px solid var(--me-border);
  border-radius: .4rem;
  padding: .55rem .75rem;
  color: var(--me-text);
}
.mining-echo__search > i:first-child { color: var(--me-accent); }
.mining-echo__search input {
  flex: 1 1 auto;
  min-width: 0;
  background: transparent;
  border: 0;
  color: var(--me-text);
  font-weight: 600;
  outline: none;
}
.mining-echo__search input::placeholder { color: var(--me-text-dim); }
/* 輸入框本身沒有外框（outline: none），聚焦時改由外層搜尋框顯示全站同款 focus 外框 */
.mining-echo__search:focus-within { outline: 2px solid var(--sf-accent); outline-offset: 1px; }
.mining-echo__chevron { color: var(--me-text-dim); }
/* 搜尋框右側的「清除」按鈕（btn-warning，配色由 scifi-theme.css 統一） */
.mining-echo__clear {
  flex: 0 0 auto;
  white-space: nowrap;
  font-size: var(--sf-fs-base);
}

.mining-echo__suggest {
  position: absolute;
  z-index: 30;
  top: calc(100% + .25rem);
  left: 0;
  right: 0;
  max-height: min(26rem, 60vh);
  overflow-y: auto;
  margin: 0;
  padding: .3rem;
  list-style: none;
  background: var(--me-panel);
  border: 1px solid var(--me-border);
  border-radius: .4rem;
  box-shadow: 0 .5rem 1.2rem var(--sf-shadow);
}
.mining-echo__suggest-item {
  min-height: 44px;
  padding: .65rem .7rem;
  border-radius: .3rem;
  cursor: pointer;
  color: var(--me-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mining-echo__suggest-item:hover,
.mining-echo__suggest-item.is-active { background: rgba(var(--sf-accent-rgb), .12); }
.mining-echo__suggest-code { margin-left: .5rem; color: var(--me-accent); font-family: var(--bs-font-monospace); font-size: .9em; }
.mining-echo__suggest-hint {
  padding: .4rem .6rem;
  color: var(--me-text-dim);
  font-size: .95em;
}

.mining-echo__panel {
  background: var(--me-panel-glass);
  border: 1px solid var(--me-border);
  border-radius: .5rem;
  color: var(--me-text);
  padding: 1.1rem 1.25rem;
}
.mining-echo__panel--empty { color: var(--me-text-dim); }
.mining-echo__panel--result { border-color: var(--me-border-hi); }
.mining-echo__panel--table { padding: 0; }
.mining-echo__panel--table table { color: var(--me-text); }

.mining-echo__pill {
  display: inline-flex;
  align-items: center;
  gap: .35rem;
  font-size: var(--sf-fs-sm);
  font-weight: 700;
  letter-spacing: .08em;
  color: var(--me-accent);
  background: rgba(var(--sf-accent-rgb), .12);
  border: 1px solid var(--me-border);
  border-radius: .3rem;
  padding: .25rem .55rem;
  margin-bottom: .75rem;
}
.mining-echo__pill--muted {
  color: var(--me-text-dim);
  background: var(--sf-hover-bg);
}

.mining-echo__title {
  font-weight: 800;
  letter-spacing: .02em;
  margin-bottom: 1rem;
  word-break: break-word;
}

.mining-echo__stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: .6rem;
  margin-bottom: .75rem;
}
.mining-echo__stat {
  background: var(--sf-inset);
  border: 1px solid var(--me-border);
  border-radius: .4rem;
  padding: .6rem .5rem;
  text-align: center;
}
.mining-echo__stat--accent { border-color: var(--me-border-hi); }
.mining-echo__stat-label {
  font-size: var(--sf-fs-sm);
  letter-spacing: .08em;
  color: var(--me-text-dim);
  margin-bottom: .2rem;
}
.mining-echo__stat-value {
  font-size: var(--sf-fs-lg);
  font-weight: 800;
  overflow-wrap: anywhere;
}
.mining-echo__stat-value small { font-size: .7em; font-weight: 600; opacity: .75; }
.mining-echo__stat-value--ok { color: rgb(var(--bs-success-rgb)); }

.mining-echo__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: .5rem;
  margin-bottom: .75rem;
}
/* 手機（< 576px）兩欄，字放大後 5 欄在 390px 會擠出格子 */
@media (min-width: 576px) {
  .mining-echo__grid { grid-template-columns: repeat(5, minmax(0, 1fr)); }
}
.mining-echo__cell {
  background: var(--sf-inset);
  border: 1px solid var(--me-border);
  border-radius: .4rem;
  padding: .5rem .4rem;
  text-align: center;
}
.mining-echo__cell-mult {
  font-size: var(--sf-fs-sm);
  font-weight: 700;
  color: var(--me-text-dim);
}
.mining-echo__cell { min-width: 0; }
.mining-echo__cell-label {
  font-size: var(--sf-fs-sm);
  color: var(--me-text-dim);
  overflow-wrap: anywhere;
}
.mining-echo__cell-value {
  font-size: var(--sf-fs-md);
  overflow-wrap: anywhere;
  font-weight: 800;
}

.mining-echo__hint { color: var(--me-text-dim); font-size: var(--sf-fs-sm); }

.mining-echo__diagnostics-toggle {
  width: 100%;
  background: var(--me-panel-glass);
  border: 1px dashed var(--me-border);
  border-radius: .4rem;
  color: var(--me-text-dim);
  font-size: var(--sf-fs-sm);
  letter-spacing: .04em;
  padding: .5rem .75rem;
  margin-top: .6rem;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: .4rem;
}
.mining-echo__diagnostics-toggle:hover { color: var(--me-text); border-color: var(--me-border-hi); }


.mining-echo__table thead th {
  color: var(--me-text-dim);
  font-size: var(--sf-fs-sm);
  letter-spacing: .05em;
  border-bottom-color: var(--me-border);
  background: transparent;
}
.mining-echo__table tbody td {
  border-color: var(--me-border);
}
.mining-echo__table tbody tr:hover { background: rgba(var(--sf-accent-rgb), .06); }
.mining-echo__part { padding-left: .75rem; }
.mining-echo__panel--pinned { border-color: var(--me-border-hi); }
.mining-echo__pin-icon { color: var(--me-accent); }
</style>
