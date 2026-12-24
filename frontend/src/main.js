import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { useScifiThemeStore } from './stores/scifiTheme'
import { installChunkReload } from './utils/chunkReload'
import { toast } from './utils/toast'

// Bootstrap 的 CSS 只編譯用到的元件（src/assets/bootstrap-subset.scss）
import './assets/bootstrap-subset.scss'
// 圖示只載入用到的子集（待辦 2-5）；新增圖示後跑 npm run icons 重新產生
import '@/assets/icons/bootstrap-icons-subset.css'
// Bootstrap 的 JS 只在用到的元件裡 import Modal from 'bootstrap/js/dist/modal'（全站沒有 data-bs-* 自動綁定），不再整包載入 bundle
// 玩家端公開頁面（登入／註冊／個人頁）用的深色科幻主題，見檔案內註解
import './assets/scifi-theme.css'

// 兩套 build 站名不同：管理後台 / 星際公民工具，見 vite.config.js / vite.config.web.js
document.title = import.meta.env.VITE_APP_TITLE || '管理後台'

// 部署後舊分頁載不到新版的程式檔 → 自動重新整理一次（見 utils/chunkReload.js）
installChunkReload(router, text => toast(text, 'warning'))

const pinia = createPinia()

createApp(App)
  .use(pinia)
  .use(router)
  .mount('#app')

// 玩家自己存的配色要在第一次繪製時就套上，否則登入／註冊頁會先閃一下
// 預設色再跳成使用者選的色。
// （只有公開站需要 —— 後台有自己的 stores/theme.js。）
if (import.meta.env.VITE_APP_TITLE !== '管理後台') {
  useScifiThemeStore(pinia).apply()
}
