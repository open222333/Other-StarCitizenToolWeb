<template>
  <div class="layout-wrapper">

    <!-- ── Top Navbar ── -->
    <nav :class="['navbar', theme.isLight ? 'navbar-light' : 'navbar-dark', 'px-4', 'top-navbar']">
      <div class="d-flex align-items-center gap-2">
        <button type="button" class="btn btn-sm btn-outline-secondary hamburger-btn"
          @click="sidebarOpen = !sidebarOpen" aria-label="選單" :aria-expanded="sidebarOpen ? 'true' : 'false'">
          <i class="bi bi-list fs-5" aria-hidden="true"></i>
        </button>
        <span class="navbar-brand fw-bold mb-0" style="color: var(--nb-brand)">
          <i :class="`bi ${appIcon} me-2`"></i>{{ appTitle }}
        </span>
      </div>
      <div class="d-flex align-items-center gap-2">
        <i class="bi bi-person-circle d-none d-sm-inline" style="color: var(--nb-text)"></i>
        <span class="small" style="color: var(--nb-text)">
          {{ auth.username }}
          <span :class="`badge bg-${roleColor} ms-1`">{{ roleLabel }}</span>
        </span>
        <button class="btn btn-outline-danger btn-sm ms-2" @click="logout">
          <i class="bi bi-box-arrow-right me-1"></i>
          <span class="d-none d-sm-inline">登出</span>
        </button>
      </div>
    </nav>

    <!-- ── Sidebar backdrop (mobile) ── -->
    <Transition name="fade">
      <div v-if="sidebarOpen" class="sidebar-backdrop" @click="sidebarOpen = false"></div>
    </Transition>

    <div class="main-body">
      <!-- ── Sidebar ── -->
      <aside class="sidebar" :class="{ open: sidebarOpen }">
        <div class="d-flex align-items-center justify-content-between px-3 pt-3 pb-1 d-md-none">
          <span class="small fw-semibold" style="color: var(--sb-section)">選單</span>
          <button type="button" class="btn btn-sm btn-outline-secondary" aria-label="關閉選單" @click="sidebarOpen = false">
            <i class="bi bi-x-lg" aria-hidden="true"></i>
          </button>
        </div>

        <div class="nav-section">Star Citizen 工具</div>
        <RouterLink class="nav-link" :to="adminPath('/players')" @click="sidebarOpen = false">
          <i class="bi bi-person-badge"></i>玩家
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/blueprints')" @click="sidebarOpen = false">
          <i class="bi bi-journal-bookmark"></i>藍圖
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/inventory')" @click="sidebarOpen = false">
          <i class="bi bi-box-seam"></i>庫存
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/items')" @click="sidebarOpen = false">
          <i class="bi bi-database"></i>物品
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/mining')" @click="sidebarOpen = false">
          <i class="bi bi-gem"></i>礦物
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/commodities')" @click="sidebarOpen = false">
          <i class="bi bi-boxes"></i>商品
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/missions')" @click="sidebarOpen = false">
          <i class="bi bi-flag"></i>任務
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/factions')" @click="sidebarOpen = false">
          <i class="bi bi-people"></i>勢力
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/locations')" @click="sidebarOpen = false">
          <i class="bi bi-geo-alt"></i>地點
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/vehicles')" @click="sidebarOpen = false">
          <i class="bi bi-rocket-takeoff"></i>艦船
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/news')" @click="sidebarOpen = false">
          <i class="bi bi-newspaper"></i>新聞
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/squads')" @click="sidebarOpen = false">
          <i class="bi bi-diagram-3"></i>戰術小隊
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/tool-links')" @click="sidebarOpen = false">
          <i class="bi bi-link-45deg"></i>工具網站
        </RouterLink>

        <div class="nav-section">管理</div>
        <RouterLink v-if="auth.isAdmin"
          class="nav-link" :to="adminPath('/users')" @click="sidebarOpen = false">
          <i class="bi bi-people"></i>使用者管理
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/logs')" @click="sidebarOpen = false">
          <i class="bi bi-journal-text"></i>操作紀錄
        </RouterLink>

        <div class="nav-section">系統</div>
        <RouterLink class="nav-link" :to="adminPath('/sync-schedule')" @click="sidebarOpen = false">
          <i class="bi bi-arrow-repeat"></i>資料同步排程
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/data')" @click="sidebarOpen = false">
          <i class="bi bi-database"></i>資料庫檢視
        </RouterLink>
        <RouterLink v-if="auth.isAdmin" class="nav-link" :to="adminPath('/api-keys')" @click="sidebarOpen = false">
          <i class="bi bi-key"></i>API 金鑰
        </RouterLink>
        <RouterLink v-if="auth.isAdmin" class="nav-link" :to="adminPath('/api-docs')" @click="sidebarOpen = false">
          <i class="bi bi-braces"></i>API 文件
        </RouterLink>
        <RouterLink class="nav-link" :to="adminPath('/settings')" @click="sidebarOpen = false">
          <i class="bi bi-palette"></i>系統設定
        </RouterLink>

        <div class="sidebar-footer">
          <i class="bi bi-circle-fill text-success me-1" style="font-size:.5rem"></i>
          服務運行中
        </div>
      </aside>

      <!-- ── Main content ── -->
      <div class="content-area">
        <RouterView />
      </div>
    </div>

  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { ADMIN_LOGIN_PATH, adminPath } from '@/router'
import { useAuthStore } from '@/stores/auth'
import { useThemeStore } from '@/stores/theme'

const router      = useRouter()
const auth        = useAuthStore()
const theme       = useThemeStore()
const sidebarOpen = ref(false)

// 兩套 build 的站名不同：vite.config.js（/admin/）define 成「管理後台」，
// vite.config.web.js（/）define 成「星際公民工具」，見兩份設定檔的註解
const appTitle = import.meta.env.VITE_APP_TITLE || '管理後台'
const appIcon  = appTitle === '管理後台' ? 'bi-shield-lock' : 'bi-rocket-takeoff'


const ROLE_LABELS = { admin: '管理員', operator: '操作員', viewer: '檢視者' }
const ROLE_COLORS = { admin: 'danger',  operator: 'warning',  viewer: 'secondary' }
const roleLabel = computed(() => ROLE_LABELS[auth.role] || auth.role)
const roleColor = computed(() => ROLE_COLORS[auth.role] || 'secondary')

function logout() {
  auth.clearAuth()
  router.push(ADMIN_LOGIN_PATH)
}
</script>

<style scoped>
.layout-wrapper {
  display: flex; flex-direction: column;
  height: 100vh; background-color: var(--content-bg, #f5f6fa);
}
.top-navbar {
  flex-shrink: 0;
  background: var(--nb-bg, #212529) !important;
  box-shadow: 0 2px 8px rgba(0,0,0,.2);
}
.main-body { display: flex; flex: 1; overflow: hidden; }

/* ── Sidebar ── */
.sidebar {
  width: 220px; flex-shrink: 0;
  background: var(--sb-bg, #1e2130);
  display: flex; flex-direction: column; overflow-y: auto;
  transition: background .25s;
}
.sidebar .nav-link {
  color: var(--sb-link, #9aa0b4);
  padding: .65rem 1.25rem;
  font-size: .9rem; display: flex; align-items: center; gap: .55rem;
  text-decoration: none; transition: background .15s, color .15s;
}
.sidebar .nav-link:hover {
  background: var(--sb-hover-bg, rgba(255,255,255,.06));
  color: var(--sb-active-color, #6384ff);
}
.sidebar .nav-link.router-link-active {
  background: var(--sb-active-bg, rgba(99,132,255,.15));
  color: var(--sb-active-color, #6384ff);
  font-weight: 600;
}
.sidebar .nav-section {
  font-size: .7rem; text-transform: uppercase; letter-spacing: .08em;
  color: var(--sb-section, #555e7a);
  padding: 1.1rem 1.25rem .4rem;
}
.sidebar-footer {
  margin-top: auto; padding: 1rem 1.25rem;
  border-top: 1px solid var(--sb-footer-bd, rgba(255,255,255,.07));
  font-size: .85rem; color: var(--sb-link, #9aa0b4);
}

.content-area {
  flex: 1; overflow-y: auto; padding: 1.75rem;
  background: var(--content-bg, #f5f6fa);
}

/* ── Mobile ── */
.hamburger-btn  { display: none; }
.sidebar-backdrop {
  position: fixed; inset: 0;
  background: rgba(0,0,0,.5); z-index: 1040;
}
.fade-enter-active, .fade-leave-active { transition: opacity .2s; }
.fade-enter-from, .fade-leave-to       { opacity: 0; }

@media (max-width: 767px) {
  .hamburger-btn { display: flex; }
  .sidebar {
    position: fixed; top: 0; left: 0;
    width: 260px; height: 100vh; z-index: 1050;
    transform: translateX(-100%); transition: transform .25s ease;
  }
  .sidebar.open  { transform: translateX(0); }
  .content-area  { padding: 1rem .75rem; }
}
</style>
