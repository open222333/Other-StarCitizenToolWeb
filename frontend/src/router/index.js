import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { usePlayerAuthStore } from '@/stores/playerAuth'

// admin build（vite.config.js）沒設定這個變數時，維持原本的 /admin/ 前綴；
// web build（vite.config.web.js）會把它 define 成 '/'，讓路由掛在根路徑。
const ROUTER_BASE = import.meta.env.VITE_ROUTER_BASE || '/admin/'

// 這個 build 是不是玩家站（web build，掛在網域根路徑）
const PLAYER_BUILD = ROUTER_BASE === '/'

// ── 網址分層 ─────────────────────────────────────────────────────
// 後台頁面一律在 /admin/ 底下、玩家頁面一律在 /player/ 底下（兩套 build 看到的網址一致）：
//   - admin build：router base 本來就是 /admin/，後台路由不用再加前綴（ADMIN_PREFIX＝''）
//   - web build（玩家站，base '/'）：後台路由掛在 /admin 底下
// 前端網址也可能跟 API 前綴同名（/player/me 頁面 vs GET /player/me API），nginx 與 dev proxy
// 用 Sec-Fetch-Mode: navigate 區分「整頁導覽」跟 fetch（見 conf/nginx-web/default.conf）。
const ADMIN_PREFIX = PLAYER_BUILD ? '/admin' : ''
/** 後台頁面的路由路徑（'/users' → web build 的 '/admin/users'；admin build 不變） */
export const adminPath = path => `${ADMIN_PREFIX}${path}`
export const PLAYER_PREFIX = '/player'
/** 玩家頁面的路由路徑（'/me' → '/player/me'） */
export const playerPath = path => `${PLAYER_PREFIX}${path}`
export const PLAYER_HOME = playerPath('/me')
export const PLAYER_REGISTER_PATH = playerPath('/register')

// 後台登入成功後要去哪。玩家站上也有完整的後台頁面（同一份 SPA），
// 所以兩套 build 都要有一個「後台首頁」，不能用 '/'（見下面 HOME_REDIRECT）。
export const ADMIN_HOME = adminPath(PLAYER_BUILD ? '/players' : '/users')

// 根路徑導向。
//
// ⚠️ 玩家站的根路徑導到 /player/me（玩家自己的頁面），不是後台首頁 ——
// 原本兩套 build 都導到後台頁面（/players），而那個路由掛在 requiresAuth 底下，
// 所以任何人打開 https://<玩家網域>/ 都會被 guard 丟到**後台登入頁**。
// 玩家站的訪客十個有九個是玩家，讓他們第一眼看到管理員登入畫面是錯的
// （這也是 README 先前標註的待修 UX 問題）。
// 現在：未登入的玩家 → /player/me（不登入可用遊戲資料與工具分頁，會員功能分頁顯示登入提示）；
//       管理員請直接走 /admin/login（兩個登入頁互相有連結）。
const HOME_REDIRECT = PLAYER_BUILD ? PLAYER_HOME : '/users'

// 後台登入頁：兩套 build 最終網址都是 /admin/login（admin build 靠 router base、web build 靠 ADMIN_PREFIX）。
export const ADMIN_LOGIN_PATH = adminPath('/login')

// 玩家登入：/player/login 只剩導向（→ /player/me?login=1 打開登入視窗；舊網址 /login、/player-login 也導過來）。
export const PLAYER_LOGIN_PATH = playerPath('/login')

// 玩家頁使用說明：/player/help（公開，登入頁有連結）
export const PLAYER_HELP_PATH = playerPath('/help')

// 改成 /admin/、/player/ 分層前的舊網址 → 新網址（只有 web build 需要；admin build 的網址沒變）
const ADMIN_PAGES = 'users|logs|settings|sync-schedule|players|blueprints|inventory|items|mining|commodities|missions|factions|locations|tool-links|data|vehicles|api-docs|news|api-keys'
const keepQuery = path => to => ({ path: typeof path === 'function' ? path(to) : path, query: to.query, hash: to.hash })
const LEGACY_REDIRECTS = PLAYER_BUILD ? [
  { path: '/me', redirect: keepQuery(PLAYER_HOME) },
  { path: '/login', redirect: keepQuery(PLAYER_LOGIN_PATH) },
  { path: '/register', redirect: keepQuery(PLAYER_REGISTER_PATH) },
  { path: `/:page(${ADMIN_PAGES})/:rest(.*)*`, redirect: keepQuery(to => adminPath(to.path)) },
] : [
  { path: '/me', redirect: keepQuery(PLAYER_HOME) },
  { path: '/player-login', redirect: keepQuery(PLAYER_LOGIN_PATH) },
  { path: '/register', redirect: keepQuery(PLAYER_REGISTER_PATH) },
]

/** 登入後要回去的網址（?redirect=）：只接受站內路徑，避免被拿來導到別的網站 */
export function safeRedirect(value, prefix = '/') {
  return typeof value === 'string' && value.startsWith(prefix) && !value.startsWith('//') && !value.includes('\\')
    ? value : ''
}

const router = createRouter({
  history: createWebHistory(ROUTER_BASE),
  routes: [
    { path: '/', redirect: HOME_REDIRECT },

    {
      path: ADMIN_LOGIN_PATH,
      component: () => import('@/views/LoginView.vue'),
      meta: { guest: true },
    },

    // 玩家登入／註冊沒有獨立頁面了：直接進玩家頁，用右上角的跳出視窗（components/PlayerAuthModal.vue）。
    // 舊網址（書籤、後台登入頁的連結）導到玩家頁並打開視窗，?redirect= 照帶（登入後回去）
    { path: PLAYER_LOGIN_PATH, name: 'player-login', redirect: to => ({ path: PLAYER_HOME, query: { ...to.query, login: '1' } }) },
    { path: PLAYER_REGISTER_PATH, name: 'register', redirect: to => ({ path: PLAYER_HOME, query: { ...to.query, register: '1' } }) },

    {
      // 玩家頁使用說明（公開頁面，玩家頁右上角「說明」按鈕）
      path: PLAYER_HELP_PATH,
      name: 'player-help',
      component: () => import('@/views/PlayerHelpView.vue'),
    },

    {
      // 戰術小隊分配表的分享連結（公開、唯讀；分享碼由建立者在「工具箱 › 戰術小隊」開啟，見 src/models/squad.py）
      path: playerPath('/squad/:token'),
      name: 'squad-shared',
      component: () => import('@/views/SquadSharedView.vue'),
    },

    {
      // 玩家個人頁，需要玩家自己登入（不是後台 admin/operator/viewer 登入）
      path: PLAYER_HOME,
      name: 'my-player',
      component: () => import('@/views/MyPlayerView.vue'),
      // 不登入也能進：遊戲資料與工具分頁公開，倉庫／藍圖／艦隊／查詢持有資訊／個人資料
      // 在頁面裡顯示「登入後才能使用」（見 utils/playerTabs.js 的 member）
    },

    {
      // 需登入的頁面共用 DashboardLayout（web build 掛在 /admin 底下，見上面 ADMIN_PREFIX）
      path: ADMIN_PREFIX || '/',
      component: () => import('@/layouts/DashboardLayout.vue'),
      meta: { requiresAuth: true },
      children: [
        // 直接開 /admin（web build）時導到後台首頁，不要停在空白的版面
        { path: '', redirect: ADMIN_HOME },
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/UsersView.vue'),
          meta: { requiresAdmin: true },
        },
        {
          path: 'logs',
          name: 'logs',
          component: () => import('@/views/LogsView.vue'),
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('@/views/SettingsView.vue'),
        },
        {
          // 資料同步狀態／自動排程／歷史紀錄（原本擠在 settings 頁裡，太長了獨立出來）
          path: 'sync-schedule',
          name: 'sync-schedule',
          component: () => import('@/views/SyncScheduleView.vue'),
        },

        // ── 玩家／藍圖／戰利品管理（規格書第 4、5、6 節）───────────
        {
          path: 'players',
          name: 'players',
          component: () => import('@/views/PlayerListView.vue'),
        },
        {
          path: 'players/:id',
          name: 'player-detail',
          component: () => import('@/views/PlayerDetailView.vue'),
        },
        {
          path: 'blueprints',
          name: 'blueprints',
          component: () => import('@/views/BlueprintListView.vue'),
        },
        {
          path: 'inventory',
          name: 'inventory',
          component: () => import('@/views/InventoryListView.vue'),
        },
        {
          // 物品資料庫（唯讀，遊戲主檔 item_master，見 ItemListView.vue 檔頭）
          path: 'items',
          name: 'items',
          component: () => import('@/views/ItemListView.vue'),
        },
        {
          // 礦物資料庫（唯讀：礦物／礦床／地點與中文對照，見 MiningView.vue 檔頭）
          path: 'mining',
          name: 'mining',
          component: () => import('@/views/MiningView.vue'),
        },
        {
          // 商品資料庫（唯讀：UEX 商品縮寫、參考價、關聯礦物，見 CommodityListView.vue 檔頭）
          path: 'commodities',
          name: 'commodities',
          component: () => import('@/views/CommodityListView.vue'),
        },
        {
          // 任務資料庫（唯讀，見 MissionListView.vue 檔頭）；?id= 直接展開某個任務
          path: 'missions',
          name: 'missions',
          component: () => import('@/views/MissionListView.vue'),
        },
        {
          // 勢力資料庫（唯讀）；?id= 直接展開某個勢力
          path: 'factions',
          name: 'factions',
          component: () => import('@/views/FactionListView.vue'),
        },
        {
          // 地點資料庫（星圖，唯讀，見 StarmapView.vue 檔頭）；?id= 直接展開某個地點
          path: 'locations',
          name: 'locations',
          component: () => import('@/views/StarmapView.vue'),
        },
        {
          // 戰術小隊分配表（玩家在「工具箱 › 戰術小隊」建立；後台只看、刪除、關閉分享）
          path: 'squads',
          name: 'squads',
          component: () => import('@/views/SquadAdminView.vue'),
        },
        {
          // 工具網站連結（顯示在玩家頁「工具網站」分頁）
          path: 'tool-links',
          name: 'tool-links',
          component: () => import('@/views/ToolLinksView.vue'),
        },
        {
          // 資料庫檢視（唯讀）：資料表依類別列出（全部欄位、可加條件篩選），見 DataBrowserView.vue 檔頭；?c= 直接打開某個資料表
          path: 'data',
          name: 'data-browser',
          component: () => import('@/views/DataBrowserView.vue'),
        },
        {
          // 新聞（玩家頁「新聞」分頁與「艦長室」上方公告，見 NewsListView.vue 檔頭）
          path: 'news',
          name: 'news',
          component: () => import('@/views/NewsListView.vue'),
        },
        {
          // API 金鑰（只給 admin，外部程式寫入用；後端 /data/api-keys，見 ApiKeysView.vue 檔頭）
          path: 'api-keys',
          name: 'api-keys',
          component: () => import('@/views/ApiKeysView.vue'),
          meta: { requiresAdmin: true },
        },
        {
          // API 文件（只給 admin，後端 GET /data/api-spec；見 ApiDocsView.vue 檔頭）
          path: 'api-docs',
          name: 'api-docs',
          component: () => import('@/views/ApiDocsView.vue'),
          meta: { requiresAdmin: true },
        },
        {
          // 艦船基本資料（唯讀，遊戲主檔，見 VehicleListView.vue 檔頭）
          path: 'vehicles',
          name: 'vehicles',
          component: () => import('@/views/VehicleListView.vue'),
        },
      ],
    },
    // 舊網址（改分層前的書籤、分享連結）導到新位置，查詢參數照帶
    ...LEGACY_REDIRECTS,
  ],
})

router.beforeEach((to) => {
  const auth = useAuthStore()

  // 尚未登入 → 導向登入頁
  // 帶著原本要去的網址，登入完導回去（LoginView 讀 ?redirect=；玩家頁的登入視窗見 MyPlayerView 的 authRedirect）
  if (to.meta.requiresAuth && !auth.isLoggedIn) return { path: ADMIN_LOGIN_PATH, query: { redirect: to.fullPath } }

  // 已登入卻訪問 guest-only 頁面（後台登入頁）→ 後台首頁。
  // 不能用 '/'：玩家站的 '/' 導到 /player/me，會把已登入的管理員丟到玩家登入頁。
  if (to.meta.guest && auth.isLoggedIn) return ADMIN_HOME

  // 需要 admin 但不是 admin → 操作紀錄（最低權限頁）
  if (to.meta.requiresAdmin && !auth.isAdmin) return adminPath('/logs')

  // 玩家個人頁：需要玩家自己的登入狀態（跟後台 admin 登入分開）
  if (to.meta.requiresPlayerAuth) {
    const playerAuth = usePlayerAuthStore()
    if (!playerAuth.isLoggedIn) return { path: PLAYER_HOME, query: { login: '1', redirect: to.fullPath } }
  }
})

export default router
