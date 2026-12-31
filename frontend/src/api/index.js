import { useAuthStore } from '@/stores/auth'
import router, { ADMIN_LOGIN_PATH } from '@/router'

/**
 * 帶 JWT 的 fetch，401 時自動嘗試用 Refresh Token 換發後重試一次。
 * 換發失敗 → 清除登入狀態（頁面由 router guard 跳轉）。
 */
export async function apiFetch(path, options = {}, _retry = true) {
  const auth = useAuthStore()
  let res
  try {
    // ⚠️ headers 要在展開 options 之後再合併：反過來寫的話，呼叫端自帶
    // headers 就會把整欄蓋掉、Authorization 跟著消失 → 認證靜默失效。
    const { headers: extraHeaders, ...rest } = options
    res = await fetch(path, {
      ...rest,
      headers: {
        // 上傳檔案（FormData）讓瀏覽器自己帶 multipart 的 Content-Type（含 boundary）
        ...(rest.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        'Authorization': `Bearer ${auth.token}`,
        ...(extraHeaders || {}),
      },
    })
  } catch {
    return null
  }

  if (res.status === 401 && _retry) {
    const ok = await auth.tryRefresh()
    if (ok) return apiFetch(path, options, false)
    auth.clearAuth()
    // 登入過期：帶著目前的網址，重新登入後導回來（LoginView 讀 ?redirect=）
    router.push({ path: ADMIN_LOGIN_PATH, query: { redirect: router.currentRoute.value.fullPath } })
    return null
  }
  return res
}

// ── 使用者 & 模板 API ────────────────────────────────────────────
// ── 公開 API（不帶後台 token、401 也不導去後台登入；玩家頁訪客也會用）──
export const publicApi = {
  // 遊戲版本：本站資料版本、遊戲 LIVE／PTU（玩家頁頂端 GameVersionBadge）
  gameVersion: () => fetch('/item/game-version').catch(() => null),
}

export const userApi = {
  list:           ()         => apiFetch('/user/'),
  create:         (data)     => apiFetch('/user/',                 { method: 'POST',   body: JSON.stringify(data) }),
  update:         (id, data) => apiFetch(`/user/${id}`,           { method: 'PUT',    body: JSON.stringify(data) }),
  remove:         (id)       => apiFetch(`/user/${id}`,           { method: 'DELETE' }),

  listTemplates:  ()         => apiFetch('/user/templates/'),
  createTemplate: (data)     => apiFetch('/user/templates/',       { method: 'POST',   body: JSON.stringify(data) }),
  updateTemplate: (id, data) => apiFetch(`/user/templates/${id}`, { method: 'PUT',    body: JSON.stringify(data) }),
  removeTemplate: (id)       => apiFetch(`/user/templates/${id}`, { method: 'DELETE' }),
}

// ── 操作紀錄 API ─────────────────────────────────────────────────
export const logApi = {
  list:      (params) => apiFetch(`/log/${qs(params)}`),
  usernames: ()        => apiFetch('/log/usernames'),
  actions:   ()        => apiFetch('/log/actions'),
}

// ── 玩家 API ─────────────────────────────────────────────────────
// 對應規格書第 15.1 節 players 資料表；後端 Flask blueprint 待實作（建議路由 /player/）
export const playerApi = {
  // includeDeleted=true 會一併帶回已移除的玩家（文件上有 deleted_at），
  // 後台要看得到他們才能還原 —— 見 app/player/view.py 的 list_players()。
  list:   (includeDeleted = false) =>
    apiFetch(`/player/${includeDeleted ? '?include_deleted=1' : ''}`),
  get:    (id)        => apiFetch(`/player/${id}`),
  create: (data)      => apiFetch('/player/',      { method: 'POST', body: JSON.stringify(data) }),
  update: (id, data)  => apiFetch(`/player/${id}`, { method: 'PUT',  body: JSON.stringify(data) }),
  remove: (id)        => apiFetch(`/player/${id}`, { method: 'DELETE' }),
  // 還原被移除的玩家。庫存與藍圖是用 star_citizen_id 對應的，所以還原後
  // 原本的資料會自動回到他名下。
  restore: (id)       => apiFetch(`/player/${id}/restore`, { method: 'POST' }),
  // 後台重設玩家密碼：不需要舊密碼（role 本身就是背書），獨立路由、
  // 不走 update() —— 詳見 app/player/view.py 的 set_player_password()。
  setPassword: (id, newPassword) => apiFetch(`/player/${id}/password`, {
    method: 'PUT', body: JSON.stringify({ new_password: newPassword }),
  }),
}

// ── 玩家自助註冊 / 登入（公開，不需要登入）────────────────────────
// 跟上面 playerApi 不同：這裡故意不走 apiFetch()，因為 apiFetch 會帶著（可能是空的）
// 後台 admin JWT，401 時還會嘗試 refresh 並導去 /login，那套邏輯是給已登入的後台
// 操作用的，不適合給未登入的訪客，也不適合玩家自己的 token（玩家 token 是另一套
// 身分體系，見 app/player/view.py 的 additional_claims.type == 'player'）。
export async function registerPlayer({ nickname, star_citizen_id, password }) {
  try {
    const res = await fetch('/player/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      // player_name 目前後端仍要求必填，註冊頁面只收暱稱／遊戲ID／密碼，都帶給後端，
      // 若後端改成允許只填 nickname，前端這裡不用改。
      body: JSON.stringify({ nickname, star_citizen_id, password, player_name: nickname }),
    })
    return res
  } catch {
    return null
  }
}

export async function loginPlayer({ star_citizen_id, password }) {
  try {
    const res = await fetch('/player/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ star_citizen_id, password }),
    })
    return res
  } catch {
    return null
  }
}

// ── 藍圖 API ─────────────────────────────────────────────────────
// 對應規格書第 15.3 節 blueprints 資料表；後端待實作（建議路由 /blueprint/）
export const blueprintApi = {
  // ── 玩家藍圖名冊（誰擁有哪張藍圖，人填的）──
  list:   (params)   => apiFetch(`/blueprint/${qs(params)}`),
  get:    (id)        => apiFetch(`/blueprint/${id}`),
  create: (data)      => apiFetch('/blueprint/',      { method: 'POST', body: JSON.stringify(data) }),
  update: (id, data)  => apiFetch(`/blueprint/${id}`, { method: 'PUT',  body: JSON.stringify(data) }),
  remove: (id)        => apiFetch(`/blueprint/${id}`, { method: 'DELETE' }),

  // ── 製造藍圖主檔（遊戲資料，1,600+ 筆配方，唯讀）──
  // 由 tasks/scdata_sync.py 從 Star Citizen Wiki API 同步進 blueprint_master。
  // 跟上面的名冊是兩種不同性質的資料，見 app/blueprint/view.py 檔頭。
  masterList:     (params) => apiFetch(`/blueprint/master${qs(params)}`),
  masterSearch:   (q, limit = 25) => apiFetch(`/blueprint/master/search${qs({ q, limit })}`),
  masterTypes:    ()       => apiFetch('/blueprint/master/types'),
  masterGet:      (uuid)   => apiFetch(`/blueprint/master/${uuid}`),
  masterForItem:  (itemUuid) => apiFetch(`/blueprint/master/for-item/${itemUuid}`),
}

// ⚠️ 這裡原本有一整套 lootApi（/loot/*）—— 後端從來沒有實作過那個藍圖，
//    所以每一支都是打到 SPA fallback、回 HTML 的死路徑。前端那一整套
//    （LootListView / LootFormModal / stores/loot.js / RarityTag）已一併移除。
//    「誰有什麼東西」目前是由庫存（/inventory/*）與藍圖（/blueprint/*）
//    這兩套實際存在的 API 表達，要重新引入戰利品分配功能請先實作後端。

// ── 庫存 API ─────────────────────────────────────────────────────
// 對應 app/inventory/view.py，管理主控台可操作任何歸屬（guild／player），
// 寫入（add/remove/move）需要 admin 或 operator 角色。
export const inventoryApi = {
  list:      (params)  => apiFetch(`/inventory/${qs(params)}`),
  locations: ()         => apiFetch('/inventory/locations'),
  whereItem: (itemId)   => apiFetch(`/inventory/where/${itemId}`),
  capacity:  (params)   => apiFetch(`/inventory/capacity${qs(params)}`),
  history:   (params)   => apiFetch(`/inventory/history${qs(params)}`),
  add:       (data)     => apiFetch('/inventory/add',    { method: 'POST', body: JSON.stringify(data) }),
  remove:    (data)     => apiFetch('/inventory/remove', { method: 'POST', body: JSON.stringify(data) }),
  move:      (data)     => apiFetch('/inventory/move',   { method: 'POST', body: JSON.stringify(data) }),
}

// ── 礦物參考查詢 API（唯讀）─────────────────────────────────
// 對應 app/mining/view.py。資料是靜態的礦床成分/機率參考表（來源
// scunpacked-data），不是玩家實際掃描到的即時回波——資料量小，三支都
// 一次回全部，不分頁，前端自己篩選/排序（比照使用者模板頁的作法）。
export const miningApi = {
  listDeposits:  () => apiFetch('/mining/deposits'),
  listLocations: () => apiFetch('/mining/locations'),
  listSystems:   () => apiFetch('/mining/systems'),
  // UEX 商品縮寫（AGRI、QUAN…）與礦物的關聯；uex_id：id＝指定、''＝不關聯、null＝改回自動比對
  uexCommodities: () => apiFetch('/mining/uex-commodities'),
  // 後台「商品資料庫」：含類別、參考價、屬性與關聯礦物
  uexCommodityDetail: () => apiFetch('/mining/uex-commodities/detail'),
  setMineralUex:  (key, uexId) => apiFetch(`/mining/minerals/${encodeURIComponent(key)}/uex`,
    { method: 'PUT', body: JSON.stringify({ uex_id: uexId }) }),
  // 後台「商品資料庫 › 商品價格」（分頁；params：q、commodity、star_system、side、limit、offset）
  uexCommodityPrices: (params = {}) => {
    const sp = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v !== '' && v !== null && v !== undefined) sp.append(k, v)
    return apiFetch(`/mining/uex-commodity-prices?${sp.toString()}`)
  },
  // 後台「商品資料庫 › 交易終端」
  uexTerminals: () => apiFetch('/mining/uex-terminals'),
  // 礦物取得方式（後台手動填寫，src/models/mineral_source.py）
  sources:      () => apiFetch('/mining/sources'),
  setSource:    (key, body) => apiFetch(`/mining/sources/${encodeURIComponent(key)}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteSource: (key) => apiFetch(`/mining/sources/${encodeURIComponent(key)}`, { method: 'DELETE' }),
}

// ── 任務／勢力資料庫 API（遊戲資料，唯讀）─────────────────────────
// 對應 app/mission/view.py，由 tasks/scdata_sync.py 從 Star Citizen Wiki API
// 同步進 mission_master／faction_master。
export const missionApi = {
  list:         (params) => apiFetch(`/mission/${qs(params)}`),
  get:          (id)     => apiFetch(`/mission/${id}`),
  facets:       ()       => apiFetch('/mission/facets'),
  forBlueprint: (uuid)   => apiFetch(`/mission/for-blueprint/${uuid}`),
  factions:     ()       => apiFetch('/mission/factions'),
  faction:      (id)     => apiFetch(`/mission/factions/${id}`),
}

// ── 地點資料庫 API（星圖，唯讀，後台）─────────────────────────────
// 對應 app/starmap/view.py，由「地點」同步項目從 scunpacked-data starmap.json 同步。
// ── 遊戲資料「玩家頁面顯示」（app/item/view.py 的 /item/visibility*，見 src/models/visibility.py）──
// dataset：blueprints／missions／mining_deposits／minerals／mining_locations／vehicles／locations
export const visibilityApi = {
  // value：true／false／null（回到依名稱自動判斷）
  set: (dataset, id, value) => apiFetch(`/item/visibility/${dataset}/${encodeURIComponent(id)}`,
    { method: 'PUT', body: JSON.stringify({ player_visible: value }) }),
  minerals: () => apiFetch('/item/visibility/minerals'),
}

export const starmapApi = {
  list:   (params) => apiFetch(`/starmap/${qs(params)}`),
  get:    (id)     => apiFetch(`/starmap/${encodeURIComponent(id)}`),
  facets: ()       => apiFetch('/starmap/facets'),
  // value：true／false／null（回到自動判斷）
  setStorage: (id, value) => apiFetch(`/starmap/${encodeURIComponent(id)}/storage`,
    { method: 'PUT', body: JSON.stringify({ can_store: value }) }),
  // value：true／false／null（回到預設清單判斷）
  setHome: (id, value) => apiFetch(`/starmap/${encodeURIComponent(id)}/home`,
    { method: 'PUT', body: JSON.stringify({ is_home: value }) }),
  // names：完整的設施英文名稱清單；null = 回到同步的資料
  setAmenities: (id, names) => apiFetch(`/starmap/${encodeURIComponent(id)}/amenities`,
    { method: 'PUT', body: JSON.stringify({ amenities: names }) }),
}

// ── 艦船主檔 API（遊戲資料，唯讀）───────────────────────────────
// 對應 app/item/view.py 的 /item/vehicles*，由 tasks/scdata_sync.py 從
// Star Citizen Wiki API 同步進 vehicle_master。篩選/排序/分頁比照藍圖
// 登記管理那批全站搜尋優化計畫的做法。
export const vehicleApi = {
  list:          (params) => apiFetch(`/item/vehicles${qs(params)}`),
  careers:       () => apiFetch('/item/vehicles/careers'),
  roles:         () => apiFetch('/item/vehicles/roles'),
  manufacturers: () => apiFetch('/item/vehicles/manufacturers'),
  sizeClasses:   () => apiFetch('/item/vehicles/size-classes'),
  // 一次拿齊篩選選項；roles 是 [{value, label}]，label 含中文
  facets:        () => apiFetch('/item/vehicles/facets'),
  // 後台手寫的說明（玩家頁會顯示），空字串 = 清掉
  setNote:       (id, note) => apiFetch(`/item/vehicles/${encodeURIComponent(id)}/note`,
    { method: 'PUT', body: JSON.stringify({ note }) }),
  // 統一名稱（船廠 船名 其他），空字串＝清掉
  setDisplayName: (id, displayName) => apiFetch(`/item/vehicles/${encodeURIComponent(id)}/display-name`,
    { method: 'PUT', body: JSON.stringify({ display_name: displayName }) }),
  // 後台「玩家擁有艦船」：玩家登記的船（每筆登記一列）
  playerFleet:   (params) => apiFetch(`/item/fleet${qs(params)}`),
  // 後台玩家詳細：某位玩家的艦隊合計（玩家 _id 精確比對）
  playerFleetSummary: (playerId) => apiFetch(`/item/fleet/summary${qs({ player_id: playerId })}`),
  // 遊戲內購買價／租船價（UEX）：某艘船的地點清單；後台價格表原始內容（kind：purchase／rental）
  prices:        (id) => apiFetch(`/item/vehicles/${encodeURIComponent(id)}/prices`),
  uexPrices:     (params) => apiFetch(`/item/uex-vehicle-prices${qs(params)}`),
}

// ── 工具網站連結（後台維護，玩家頁「工具網站」分頁顯示）──────────
// 戰術小隊分配表（後台：全部的表、唯讀內容、刪除、關閉分享；app/player/squad_view.py 的 /player/squads/admin…）
export const squadAdminApi = {
  list:    ()   => apiFetch('/player/squads/admin'),
  get:     (id) => apiFetch(`/player/squads/admin/${id}`),
  remove:  (id) => apiFetch(`/player/squads/admin/${id}`, { method: 'DELETE' }),
  unshare: (id) => apiFetch(`/player/squads/admin/${id}/share`, { method: 'DELETE' }),
}

export const toolLinkApi = {
  list:   ()         => apiFetch('/links/'),
  create: (data)     => apiFetch('/links/',      { method: 'POST',   body: JSON.stringify(data) }),
  update: (id, data) => apiFetch(`/links/${id}`, { method: 'PUT',    body: JSON.stringify(data) }),
  remove: (id)       => apiFetch(`/links/${id}`, { method: 'DELETE' }),
  // JSON 批量匯入／匯出：importAll 帶 { data: <匯出檔內容或陣列>, replace: bool }
  exportAll: ()       => apiFetch('/links/export'),
  // 標籤管理：順序（玩家頁分組順序）、玩家頁顯示與否；saveTags 帶 [{name, hidden}]（陣列順序＝新順序）
  tags:     ()        => apiFetch('/links/tags'),
  saveTags: (tags)    => apiFetch('/links/tags', { method: 'PUT', body: JSON.stringify({ tags }) }),
  importAll: (body)   => apiFetch('/links/import', { method: 'POST', body: JSON.stringify(body) }),
}

// ── 軟體下載（後台「工具網站」頁；app/links/view.py 的 /links/software*）──────────
export const softwareApi = {
  list:   ()         => apiFetch('/links/software'),
  create: (data)     => apiFetch('/links/software', { method: 'POST', body: JSON.stringify(data) }),
  update: (id, data) => apiFetch(`/links/software/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  remove: (id)       => apiFetch(`/links/software/${id}`, { method: 'DELETE' }),
  updateRelease: (id, rid, data) => apiFetch(`/links/software/${id}/releases/${rid}`, { method: 'PUT', body: JSON.stringify(data) }),
  removeRelease: (id, rid) => apiFetch(`/links/software/${id}/releases/${rid}`, { method: 'DELETE' }),
  /**
   * 新增版本（multipart：platform、version、notes、file 或 url）。大檔要顯示進度，用 XMLHttpRequest（fetch 沒有上傳進度）；
   * onProgress(0～1)。回傳 { status, body }；連線失敗 status 0。登入過期（401）先換 token 再送一次。
   */
  async addRelease(id, form, onProgress) {
    const auth = useAuthStore()
    const send = () => new Promise((resolve) => {
      const xhr = new XMLHttpRequest()
      xhr.open('POST', `/links/software/${id}/releases`)
      xhr.setRequestHeader('Authorization', `Bearer ${auth.token}`)
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total) }
      xhr.onload = () => {
        let body = null
        try { body = JSON.parse(xhr.responseText) } catch { body = null }
        resolve({ status: xhr.status, body })
      }
      xhr.onerror = () => resolve({ status: 0, body: null })
      xhr.send(form)
    })
    let res = await send()
    if (res.status === 401 && await auth.tryRefresh()) res = await send()
    return res
  },
}

// ── 資料庫檢視（唯讀，見 app/data/view.py）──────────────────────────
export const dataApi = {
  collections: () => apiFetch('/data/collections'),
  // params：field（空＝全部欄位）、q、sort_by、sort_dir、limit、offset
  list: (name, params = {}) => {
    const sp = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v !== '' && v !== null && v !== undefined) sp.append(k, v)
    return apiFetch(`/data/collections/${encodeURIComponent(name)}?${sp.toString()}`)
  },
  doc: (name, id) => apiFetch(`/data/collections/${encodeURIComponent(name)}/doc?id=${encodeURIComponent(id)}`),
  // API 文件（Swagger 規格，只給 admin；views/ApiDocsView.vue）
  apiSpec: () => apiFetch('/data/api-spec'),
}

// ── 系統設定頁各卡片（views/SettingsView.vue；只給後台）──────────────────
const put = data => ({ method: 'PUT', body: JSON.stringify(data) })
const post = data => ({ method: 'POST', ...(data === undefined ? {} : { body: JSON.stringify(data) }) })
export const discordApi = {
  config: () => apiFetch('/data/discord/config'),
  saveConfig: data => apiFetch('/data/discord/config', put(data)),
  newsWebhook: () => apiFetch('/data/discord/news-webhook'),
  saveNewsWebhook: data => apiFetch('/data/discord/news-webhook', put(data)),
  testNewsWebhook: () => apiFetch('/data/discord/news-webhook/test', post()),
  pendingNews: (limit = 30) => apiFetch(`/data/discord/news-webhook/pending?limit=${limit}`),
  resendNews: ids => apiFetch('/data/discord/news-webhook/resend', post({ ids })),
}
export const aiApi = {
  config: () => apiFetch('/data/ai/config'),
  saveConfig: data => apiFetch('/data/ai/config', put(data)),
  models: () => apiFetch('/data/ai/models'),
  syncModels: () => apiFetch('/data/ai/models/sync', post()),
  test: data => apiFetch('/data/ai/test', post(data)),
  searchTest: data => apiFetch('/data/ai/search-test', post(data)),
  logs: (limit = 30) => apiFetch(`/data/ai/logs?limit=${limit}`),
}
export const backupApi = {
  sets: () => apiFetch('/data/backup/sets'),
  // keys：要匯出的資料組（回應是 gzip 檔，呼叫端自己讀 blob）
  export: keys => apiFetch(`/data/backup/export?${keys.map(k => `set=${encodeURIComponent(k)}`).join('&')}`),
  // 匯入（先讀摘要 dry_run，再勾要還原的）：FormData
  import: formData => apiFetch('/data/backup/import', { method: 'POST', body: formData }),
}
export const settingsApi = {
  typeGroups: () => apiFetch('/item/type-groups'),
  saveTypeGroups: groups => apiFetch('/item/type-groups', put({ groups })),
  itemTypes: () => apiFetch('/item/types'),
  manufacturerColors: () => apiFetch('/item/manufacturer-colors'),
  saveManufacturerColors: colors => apiFetch('/item/manufacturer-colors', put({ colors })),
  tabOrder: () => apiFetch('/player/settings/tab-order'),
  saveTabOrder: data => apiFetch('/player/settings/tab-order', put(data)),
}

// ── 雲端備份（Google 雲端硬碟，只給 admin；app/data/view.py、src/cloud_backup.py）──────
export const cloudBackupApi = {
  get: () => apiFetch('/data/cloud-backup'),
  // data：client_id、client_secret（沒帶＝不動）、keep
  update: data => apiFetch('/data/cloud-backup', { method: 'PUT', body: JSON.stringify(data) }),
  authUrl: () => apiFetch('/data/cloud-backup/google/auth-url', { method: 'POST' }),
  disconnect: () => apiFetch('/data/cloud-backup/google', { method: 'DELETE' }),
  run: () => apiFetch('/data/cloud-backup/run', { method: 'POST' }),
  alertTest: () => apiFetch('/data/cloud-backup/alert-test', { method: 'POST' }),
}

// ── 新聞 API（後台；app/news/view.py）───────────────────────────────
export const newsApi = {
  // params：q、tag（陣列，取聯集）、limit、offset（後端篩選＋分頁）
  listAdmin: (params = {}) => {
    const sp = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) {
      for (const x of (Array.isArray(v) ? v : [v])) if (x !== '' && x !== null && x !== undefined) sp.append(k, x)
    }
    return apiFetch(`/news/admin?${sp.toString()}`)
  },
  create: data => apiFetch('/news/admin', { method: 'POST', body: JSON.stringify(data) }),
  update: (id, data) => apiFetch(`/news/admin/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(data) }),
  remove: id => apiFetch(`/news/admin/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  // 標籤上架／下架（見 components/NewsTagSettings.vue）
  tagSettings: () => apiFetch('/news/admin/tag-settings'),
  setTag: data => apiFetch('/news/admin/tag-settings', { method: 'PUT', body: JSON.stringify(data) }),
}

// ── API 金鑰（後台「API 金鑰」頁，只有 admin；app/api_key/view.py）────────────
export const apiKeyApi = {
  list:   () => apiFetch('/data/api-keys'),
  create: data => apiFetch('/data/api-keys', { method: 'POST', body: JSON.stringify(data) }),
  revoke: id => apiFetch(`/data/api-keys/${encodeURIComponent(id)}`, { method: 'DELETE' }),
}

// ── 遊戲主檔同步 API ─────────────────────────────────────────────
// 對應 app/item/view.py 的 /item/sync-status、/item/sync、/item/sync-jobs
// （每個資料庫一個同步項目，各自排程；syncNow 帶 { jobs: [...] } 只同步那幾項）
export const itemApi = {
  // 物品資料（item_master）：列表（q／type／manufacturer_code／size／grade／acquire／player_visible…，見 app/item/view.py）
  list:          (params)    => apiFetch(`/item/${qs(params)}`),
  facets:        ()          => apiFetch('/item/facets'),
  buyAreas:      ()          => apiFetch('/item/buy-areas'),
  syncStatus:    ()          => apiFetch('/item/sync-status'),
  // filters：{ offset, ok: '1'|'0'|'', job: [key…] }
  syncRuns:      (limit, filters = {}) => {
    const qs = new URLSearchParams({ limit: String(limit || 20) })
    if (filters.offset) qs.set('offset', String(filters.offset))
    if (filters.ok === '1' || filters.ok === '0') qs.set('ok', filters.ok)
    if (filters.job?.length) qs.set('job', filters.job.join(','))
    return apiFetch(`/item/sync-runs?${qs}`)
  },
  // 單輪同步的完整紀錄（含 stats 逐資源明細與全部錯誤）
  syncRun:       (id)        => apiFetch(`/item/sync-runs/${encodeURIComponent(id)}`),
  syncNow:       (data)      => apiFetch('/item/sync', { method: 'POST', body: JSON.stringify(data || {}) }),
  syncJobs:      ()          => apiFetch('/item/sync-jobs'),
  updateSyncJob: (key, data) => apiFetch(`/item/sync-jobs/${key}`, { method: 'PUT', body: JSON.stringify(data || {}) }),
  // 一次改好幾項（全部儲存）：{key: {cron, enabled}}，全部驗證通過才寫入
  updateSyncJobs: (jobs)     => apiFetch('/item/sync-jobs', { method: 'PUT', body: JSON.stringify({ jobs }) }),
  cancelSyncJob: (key)       => apiFetch(`/item/sync-jobs/${key}/cancel`, { method: 'POST' }),
  // 多來源合併的來源優先順序（src/source_merge.py）：各欄位群組的順序、改順序（存完立刻重新合併）、各來源值不同的資料
  sourcePriority:    ()             => apiFetch('/item/source-priority'),
  setSourcePriority: (group, order) => apiFetch(`/item/source-priority/${group}`, { method: 'PUT', body: JSON.stringify({ order }) }),
  sourceConflicts:   (group)        => apiFetch(`/item/source-priority/${group}/conflicts`),
  // 對接來源檢查（src/source_watch.py）：上游欄位的變動、有給但沒讀的欄位
  sourceWatch:       ()             => apiFetch('/item/source-watch'),
  // UEX 對應檢查（src/uex_check.py）：價格不見、共用 UUID、名稱不一致、對不到
  uexCheck:          ()             => apiFetch('/item/uex-check'),
  // scunpacked 解包資料的來源（官方或同格式鏡像，src/scunpacked_source.py）：設定、立刻重新檢查各鏡像版本
  scunpackedSource:      ()     => apiFetch('/item/scunpacked-source'),
  setScunpackedSource:   (data) => apiFetch('/item/scunpacked-source', { method: 'PUT', body: JSON.stringify(data || {}) }),
  checkScunpackedSource: ()     => apiFetch('/item/scunpacked-source/check', { method: 'POST' }),
  // 自己解包的資料（src/scdump.py）：目前那一份、刪除、下載解包助手（填好這個網站的網址）
  scdump:                ()     => apiFetch('/item/scdump'),
  deleteScdump:          ()     => apiFetch('/item/scdump', { method: 'DELETE' }),
  scdumpHelper:          (server) => apiFetch(`/item/scdump/helper?server=${encodeURIComponent(server)}`),
  // UEX API token（只有 admin）：GET 只回有沒有設定與末 4 碼；PUT {token}，空字串 = 清掉改用環境變數
  uexToken:      ()          => apiFetch('/item/sync-uex-token'),
  setUexToken:   (token)     => apiFetch('/item/sync-uex-token', { method: 'PUT', body: JSON.stringify({ token }) }),
}

// ── 共用：把物件轉成 query string（略過 undefined／空字串） ──────
function qs(params) {
  if (!params) return ''
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    // 多選篩選（陣列）要變成重複帶同一個 key（?a=1&a=2），不是逗號字串
    // （?a=1,2）—— 後端用 request.args.getlist() 讀，只認前者。
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item !== undefined && item !== null && item !== '') sp.append(key, item)
      }
    } else {
      sp.append(key, value)
    }
  }
  const str = sp.toString()
  return str ? '?' + str : ''
}
