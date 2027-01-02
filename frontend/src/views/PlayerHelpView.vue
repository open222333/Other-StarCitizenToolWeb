<!--
  玩家頁使用說明（公開頁面，/player/help）：每個分頁能做什麼、怎麼用，附畫面截圖。玩家頁右上角「說明」按鈕進來。
  只說明玩家頁面（不含後台）。分頁有增減時，這裡跟著 utils/playerTabs.js 一起改。
  後台設成「不開放」的分頁／下層分頁不寫（每個章節、小節標 tab／sub，見 isTabClosed；/player/tab-config）；
  列功能清單的句子依開放狀態組字串（items 可以是函式 c => 字串）。會員功能照常寫（訪客也要知道登入後有什麼）。
  截圖放在 public/help/（webp，寬 1120），畫面改版時重拍對應的那張；截圖裡的資料都是示範資料。
-->
<template>
  <div class="scifi-page help-page">
    <div class="help-layout">
    <div class="help-wrap">
      <header class="help-head">
        <div class="d-flex flex-wrap align-items-center gap-2">
          <h1 class="help-title">玩家頁使用說明</h1>
          <RouterLink :to="PLAYER_HOME" class="btn btn-sm btn-primary ms-auto">
            <i class="bi bi-arrow-left me-1"></i>回到玩家頁
          </RouterLink>
        </div>
        <!-- 窄螢幕：目錄放上面；寬螢幕改用右邊的大綱 -->
        <nav class="help-toc" aria-label="目錄">
          <a v-for="s in sections" :key="s.id" :href="`#${s.id}`" class="help-toc__item" @click.prevent="jump(s.id)">
            {{ s.title }}</a>
        </nav>
      </header>

      <section v-for="s in sections" :id="s.id" :key="s.id" class="card scifi-card help-card">
        <div class="card-body">
          <h2 class="help-h2">{{ s.title }}</h2>
          <p v-if="s.intro" class="help-intro">{{ typeof s.intro === 'function' ? s.intro(ctx) : s.intro }}</p>
          <div v-for="(b, i) in s.blocks" :key="i" class="help-block">
            <h3 v-if="b.title" :id="blockId(s, i)" class="help-h3">{{ b.title }}</h3>
            <ul class="help-list">
              <li v-for="(t, j) in b.items" :key="j">{{ typeof t === 'function' ? t(ctx) : t }}</li>
            </ul>
            <figure v-for="f in b.figs || []" :key="f.src" class="help-fig" :style="f.w ? { maxWidth: f.w } : null">
              <a :href="imgUrl(f.src)" target="_blank" rel="noopener">
                <img :src="imgUrl(f.src)" :alt="f.alt" loading="lazy" decoding="async">
              </a>
              <figcaption>{{ f.alt }}</figcaption>
            </figure>
          </div>
        </div>
      </section>

      <div class="text-center my-4">
        <button type="button" class="btn btn-sm btn-info" @click="jump('top')"><i class="bi bi-arrow-up me-1"></i>回到最上面</button>
      </div>
      <SiteFooter />
    </div>

    <!-- 寬螢幕右邊的大綱：每一章與章裡的小節，捲動時標出目前看到的地方，點了跳過去 -->
    <aside class="help-outline" aria-label="大綱">
      <div class="help-outline__head">大綱</div>
      <nav ref="outlineEl" class="help-outline__body">
        <template v-for="s in sections" :key="s.id">
          <a :href="`#${s.id}`" class="help-outline__sec" :class="{ active: activeSec === s.id }"
            :aria-current="activeSec === s.id ? 'true' : null" @click.prevent="jump(s.id)">
            {{ s.title }}</a>
          <a v-for="b in s.blocks.filter(x => x.title)" :key="blockId(s, s.blocks.indexOf(b))"
            :href="`#${blockId(s, s.blocks.indexOf(b))}`" class="help-outline__sub"
            :class="{ active: activeId === blockId(s, s.blocks.indexOf(b)) }"
            @click.prevent="jump(blockId(s, s.blocks.indexOf(b)))">{{ b.title }}</a>
        </template>
      </nav>
      <button type="button" class="btn btn-sm btn-info w-100 mt-2" @click="jump('top')"><i class="bi bi-arrow-up me-1"></i>回到最上面</button>
    </aside>
    </div>
    <SfBackToTop />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import SiteFooter from '@/components/SiteFooter.vue'
import SfBackToTop from '@/components/SfBackToTop.vue'
import { scrollBehavior } from '@/utils/motion'
import { PLAYER_HOME } from '@/router'
import { PLAYER_TABS, isTabClosed, normalizeTabAccess, openSubTabs, orderTabs } from '@/utils/playerTabs'
import { usePlayerAuthStore } from '@/stores/playerAuth'

const playerAuth = usePlayerAuthStore()

// 截圖在 public/help/（玩家站與後台的 base 不同，用 BASE_URL 組）
const imgUrl = name => `${import.meta.env.BASE_URL}help/${name}.webp`

function jump(id) {
  if (id === 'top') {
    window.scrollTo({ top: 0, behavior: scrollBehavior() })
    return
  }
  const el = document.getElementById(id)
  if (!el) return
  el.scrollIntoView({ behavior: scrollBehavior(), block: 'start' })
  // 截圖是延遲載入的：捲動途中上面的圖片載入、版面往下推，會停在不對的地方——停下來後再對準一次（最多 3 次）
  let tries = 0
  const settle = () => {
    const top = el.getBoundingClientRect().top
    if (Math.abs(top - 16) > 6 && tries < 3) {
      tries += 1
      el.scrollIntoView({ behavior: 'auto', block: 'start' })
      setTimeout(settle, 400)
    }
  }
  setTimeout(settle, 900)
}

const ALL_SECTIONS = [
  {
    id: 'start', title: '開始使用', icon: 'bi bi-rocket-takeoff',
    blocks: [
      { figs: [{ src: 'login', alt: '右上角「登入／註冊」的跳出視窗', w: '22rem' }, { src: 'mobile', alt: '手機：底部分頁列與「更多」', w: '34rem' }], items: [
        c => `不登入也能用：${c.publicList}。`,
        c => `${c.memberList ? `${c.memberList}、` : ''}個人資料（點最上方的名字）是會員功能，沒登入時不會出現；按右上角「登入／註冊」跳出視窗，上方切換登入或註冊，登入後回到原本那一頁。`,
        '用遊戲ID（Star Citizen ID）註冊帳號，之後用遊戲ID＋密碼登入；勾「記住我」可以 30 天不用重新登入。',
        '右上角「說明」（問號）打開這份使用說明。',
        '上方是分頁列，放不下時可以左右滑；手機上分頁列移到畫面底部，常用的四個直接放，其餘在「更多」裡。',
        '右上角「配色」可以換強調色與背景（深色、淺色），只存在這台瀏覽器。',
        '點最上方的名字打開「個人資料」，裡面的「顯示的分頁」可以把用不到的分頁藏起來。',
        '多數表單（航線、合約、貨艙、酬勞…）會記在這台瀏覽器，下次打開還在；換電腦或清除瀏覽器資料就不會留著。',
        '多選的下拉：已選的顯示在欄位上，旁邊的 × 直接清掉；選項多時最上面可以打字找，按 Esc 收起來。',
        '畫面會跟著視窗寬度調整：寬螢幕撐滿整個畫面；超寬螢幕（21:9）時搜尋條件放左邊、列表放右邊，航線規劃的表單分成左右兩欄；調整瀏覽器視窗大小會即時切換。',
      ] },
      { title: '定居點', figs: [{ src: 'home', alt: '名字右邊的定居點按鈕與視窗' }], items: [
        '最上方名字右邊的按鈕顯示目前的定居點，點一下跳出視窗，可以設定或清除（從可選的居住地挑一個）。',
        '同一個視窗下方是「全部物品轉移到定居點」：列出會移動幾筆、幾件，按「確定轉移」才送出。',
      ] },
    ],
  },
  {
    id: 'warehouse', title: '艦長室 › 倉庫', icon: 'bi bi-box-seam', tab: 'my', sub: 'warehouse',
    intro: '記錄自己的物品放在哪裡、有多少。上方的按鈕可以展開新增／異動、庫存紀錄，搜尋卡的條件同時套用到列表。',
    blocks: [
      { title: '物品庫存', figs: [{ src: 'warehouse', alt: '物品庫存' }], items: [
        '列出你登記的物品、地點、數量；可以依物品名稱、類型、拆解材料、地點篩選與排序；類型可以再細分到子類型，也有「整套重型／中型／輕型」護甲快選。',
      ] },
      { title: '新增／異動', figs: [{ src: 'stock_step1', alt: '第 1 步：地點' }, { src: 'warehouse_pick', alt: '第 2 步：勾選物品' }, { src: 'warehouse_paste', alt: '貼上清單比對物品' }, { src: 'warehouse_stock', alt: '第 3 步：設定數量' }], items: [
        '按「新增／異動」跳出視窗，分三步：地點 → 物品 → 數量；上方的步驟可以直接點回去改。',
        '1. 地點：用星系、行星縮小範圍，選或輸入地點。會自動帶上次送出用的地點（第一次用定居點），已經有地點時直接從第 2 步開始。',
        '2. 物品：搜尋條件跟倉庫一樣（名稱、類型、拆解材料）。物品類型預設只開量子引擎、護盾、雷達、艦炮、冷卻器、發電機六種飛船組件，需要其他類型（例如飛彈、頭盔）就在「物品類型」自己加勾，會記在這台瀏覽器；全部取消就回到預設。護甲可以用「整套」快選（重型／中型／輕型，一次勾頭盔、軀幹、手臂、腿部）。清單逐個勾或整頁全選，換頁、改條件都不會清掉已選的，數量不限。',
        '「最近登記」（只列開啟的類型）點一下就勾選；「貼上清單」只比對開啟的類型，每行一個物品，數量寫在前或後都可以（例如 Atlas x2、Bulwark 3、2 Hunter），比對後「加入已選」。',
        '3. 數量：每一項選「＋ 增加」或「－ 減少」、數量（預設 1）、備註，也可以一次全部改成增加或減少，最後「全部送出」。失敗的會留在清單上顯示原因；全部成功就回到第 2 步，同一個地點繼續登記。',
        '庫存列表每一列的「異動」：直接帶好地點和物品（預設減少），停在第 3 步。',
        'Discord 機器人也能登記：/add 入庫、/remove 出庫、/move 換位置。',
      ] },
      { title: '庫存紀錄', figs: [{ src: 'warehouse_history', alt: '庫存紀錄' }], items: [
        '每次增加、減少的歷史紀錄（時間、物品、地點、數量、備註）。',
      ] },
    ],
  },
  {
    id: 'blueprints', title: '艦長室 › 藍圖', icon: 'bi bi-diagram-3', tab: 'my', sub: 'blueprints',
    intro: '你自己的藍圖名冊（可以新增、刪除）。',
    blocks: [
      { title: '我的藍圖', figs: [{ src: 'blueprints', alt: '展開材料' }, { src: 'blueprints_quality', alt: '品質試算' }], items: [
        '列出已登記的藍圖：名稱、類型、製作時間、材料；可以篩選與排序，類型的護甲有「整套重型／中型／輕型」快選。',
        '在任務的獎勵藍圖、資料庫 › 藍圖等地方點「已登記」，會直接跳到這裡的那一張並標示出來；按瀏覽器的上一頁回到剛才的地方。',
        '每一列可以展開「材料」：輸入要做幾個，算出每種材料總共需要多少。',
        '也可以展開「品質試算」：調整每個部位放的材料品質（0–1000），即時看成品各屬性的倍率。',
      ] },
      { title: '登記藍圖資料', items: [
        '按「登記藍圖資料」跳出視窗，搜尋藍圖資料庫（中英文都可以），把有的藍圖登記進名冊。',
        '可以「只顯示未登記」、「只看需任務解鎖」的藍圖。',
      ] },
    ],
  },
  {
    id: 'fleet', title: '艦長室 › 艦隊', icon: 'bi bi-rocket-takeoff', tab: 'my', sub: 'fleet',
    blocks: [
      { title: '我的艦隊', figs: [{ src: 'fleet', alt: '我的艦隊' }], items: [
        '列出你登記的船／載具：類型、尺寸、廠商、角色、貨物量、美金與遊戲幣價格（下面小字是哪個地點的價格）、租用價格。',
        '配件網址（例如 erkul 的配裝連結）直接顯示在船名下面，按了開新頁；同款有好幾艘時，按鈕前面會標是哪一艘。',
        '按「編輯」跳出視窗，設定數量（同款好幾艘）、每一艘的識別名稱與配件網址，也可以只刪其中一艘；「詳細」看船艦資訊。',
        '每一艘可以設標籤：「遊戲幣」「現金」，也可以自己打（例如 公會贈品），只有自己看得到；列上顯示「遊戲幣 ×2」，搜尋卡的「標籤」可以只看有這些標籤的船；搜尋卡下方也直接列出用到的標籤（旁邊是幾艘），點一下就篩選。每個標籤有固定的顏色（遊戲幣金色、現金綠色），列表、編輯視窗、勾選設定標籤都一樣。',
        '要一次設定好幾艘：按工具列的「勾選」，勾選要設定的船（或「全選」目前列出的），選一個標籤或輸入新的，按「加上標籤」或「移除標籤」，勾選那幾款的每一艘都會套用，其他標籤不動；按「完成」結束勾選。',
        '搜尋卡下方依「現金」「遊戲幣」標籤分別算總價（現金是官網美金價，遊戲幣是購買價），有篩選時只算符合的；按「勾選」後只勾其中幾款，下面的操作列另外顯示勾選的總價。',
        '同一款船在好幾個地方賣、價格不同時，「編輯」裡的「遊戲幣價格」可以選要用哪個地點的價格，總價跟著算；預設用最低價。',
        '每條配件網址預設公開（「查詢持有資訊」其他人看得到），關掉「公開」就只有自己看得到，按鈕上會有鎖頭。',
        '有貨艙網格資料的船，列上會有「網格」按鈕，跳出視窗用 3D 看貨艙網格，可以切「空網格／自動裝滿」（登記船艦資料、查詢持有資訊的船艦列也有）。',
        '「航線」與「貨艙網格」會把機庫裡的船排在最前面。',
        '航線規劃、合約分配、貨艙網格、配裝模擬的選船，搜尋條件都跟「資料庫 › 艦船」一樣（類型、尺寸、廠商、角色、價格、貨物量）；配裝模擬以外貨物量預設 1 SCU 以上，按「清除條件」回到預設。',
      ] },
      { title: '登記船艦資料', items: [
        '按「登記船艦資料」跳出視窗，瀏覽艦船資料庫，依名稱、類型、尺寸、廠商、價格、貨物量、取得方式（遊戲幣可買、可租、維克洛可換、官網商店販售中）、其他資料（有借用船、有貨物網格、有配裝資料）篩選，把船加進艦隊；「資料庫 › 艦船」也可以直接登記。',
        '視窗裡已經登記過的船預設不顯示；要看全部，把「持有」的條件取消。',
        '列表上方「登記時加上標籤」先點好標籤（或打新的），之後按「登記」或勾選批量登記，每一艘都會加上這些標籤；選的標籤會保留，方便連續登記同一類的船。',
        '「資料庫 › 艦船」另有「持有」：只看已擁有或未擁有的船（跟自己的艦隊比對）。',
        '價格可以勾美金、遊戲幣、租用（可以同時勾好幾種，條件都要符合），每種一條範圍；價格與貨物量都可以拉雙頭拉條、直接輸入最低／最高，或點下面的級距一鍵套用（再點一次取消）。',
      ] },
      { title: 'JSON 匯入', items: [
        '按工具列的「JSON 匯入」開跳出視窗，選用瀏覽器擴充功能 HangarXPLOR 在 RSI 機庫頁匯出的 JSON，一次匯入整個機庫。',
      ] },
    ],
  },
  {
    id: 'wishlist', title: '艦長室 › 願望清單', icon: 'bi bi-bookmark-plus', tab: 'my', sub: 'wishlist',
    blocks: [
      { title: '願望清單', items: [
        '在「資料庫」的物品、艦船、船價、飛船組件、礦物，以及「商品購買地點」勾選的商品，按「願望清單」加入；已加入的按鈕變成「已在願望清單」，再按一次移出。這幾頁的搜尋條件可以「只看願望清單」。',
        '每筆可以改數量（商品是 SCU）與備註，自動帶遊戲內最低買價與販售地點數（UEX 玩家回報），艦船另外顯示官網美金價；按「購買地點」跳出視窗看哪裡買得到。',
        '買到之後按「已購買」：填買到幾個，可以順便登記——艦船登記到我的艦隊（可以加標籤），物品登記到我的倉庫（選地點）；清單上的數量會扣掉買到的。',
        '最下面加總遊戲幣與美金；沒有價格資料的項目不算進去，旁邊標出幾項沒算。',
        '上方可以用名稱（中英文）或備註搜尋，並依種類、有沒有遊戲內價格、已下架篩選；篩選時件數與加總只算符合的項目，條件會記在這台瀏覽器。',
      ] },
    ],
  },
  {
    id: 'follows', title: '艦長室 › 關注', icon: 'bi bi-heart', tab: 'my', sub: 'follows',
    blocks: [
      { title: '關注', items: [
        '在「資料庫」的任務、藍圖、勢力、維克洛、礦物、商品購買地點（愛心圖示，或「關注」按鈕）加入，再按一次取消。',
        '「艦長室 › 關注」集中列出：任務看勢力、星系、報酬、冷卻與獎勵藍圖登記了幾張，藍圖看解鎖任務數與登記狀態，勢力看聲望種類與任務數，維克洛看獎勵與需要幾項，礦物、商品看最低買價與最高收購價；按「詳細」跳出視窗看完整內容，藍圖可以直接登記。',
        '可以用名稱、種類（任務、藍圖、勢力…）、類型篩選；資料庫這幾頁的搜尋條件也有「只看關注」。遊戲改版後拿掉的會標「已下架」。',
      ] },
    ],
  },
  {
    id: 'news', title: '新聞', icon: 'bi bi-newspaper', tab: 'news',
    blocks: [
      { items: [
        '公會公告與遊戲新聞，不用登入也能看；置頂的排最前面，再依發布時間新到舊。',
        '上面可以搜尋標題、內文、標籤，分類按鈕只看那一類；一次列 20 則，按「載入更多」看更舊的。',
        '點一則在同一頁打開全文（有封面、內文、來源連結「看原文」），按「返回新聞列表」或瀏覽器返回鍵回到列表。網址加 ?tab=news&news=<編號> 可以直接分享某一則。',
      ] },
    ],
  },
  {
    id: 'items', title: '資料庫', icon: 'bi bi-database', tab: 'items',
    intro: (c) => {
      const reg = ['藍圖', '艦船', '任務'].filter(x => c.subs('items').includes(x))
      return `遊戲資料，分 ${c.subs('items').length} 個子分頁：${c.subs('items').join('、')}，都不用登入${reg.length ? `；登入後${reg.join('、')}可以直接登記` : ''}。`
    },
    blocks: [
      { title: '物品', sub: 'data', figs: [{ src: 'warehouse_items', alt: '整套重型護甲＋購買行星，看那裡賣哪些' }, { src: 'items_type', alt: '物品類型：個人護甲的「整套」快選與子類型' }], items: [
        '瀏覽遊戲物品資料庫（含飛船組件），點整列看詳細數值與購買地點。',
        '可以依名稱、類型篩選，只看買得到的、只看可拆解的，或依拆解後會得到的材料找物品。',
        '類型可以細分到子類型（例如附件裡的瞄具）；「個人護甲」有「整套重型／中型／輕型」快選，一次勾頭盔、軀幹、手臂、腿部。',
        '「購買星系」「購買行星」「購買地點」：只看在那裡買得到的物品，這時列表的「最低價」只算那裡的價格，其他地方更便宜時下面會標出價格與地點；選了之後可以再按「只有這裡買得到」，不列其他地方也有賣的。「最低價」可以點標題排序。',
      ] },
      { title: '藍圖、艦船', sub: ['bpdata', 'vehicles'], items: [
        '藍圖：遊戲藍圖資料庫，看配方、品質試算、解鎖任務；限時活動的進度獎勵會標出活動與進度（任務資料庫沒有這種任務）；搜尋條件跟「艦長室 › 藍圖」一樣，登入後多一個「只顯示未登記」；已登記的點「已登記」到艦長室的那一張。',
        '艦船：可切換「資料列」或「卡片」顯示；按「加入比較」再按上方「比較」，最多 4 艘並排比數值，「只看不同」可以隱藏數值都一樣的列。',
        '艦船：官網價、遊戲內購買價、租船價、貨艙網格；「詳細」另有解包的船體數值（船體／裝甲 HP、偏轉門檻、裝甲減傷、護盾、飛行、尺寸、預設火力與飛彈總傷害、常用配件的尺寸與數量，艦長室 › 我的艦隊的詳細也有）；搜尋條件跟「艦長室 › 艦隊」一樣，另外可以用「購買星系」「購買行星」「購買地點」只看那裡買得到的船（這時遊戲幣價格只算那裡的，其他地方更便宜時會標出來），也可以再按「只有這裡買得到」。',
        '艦船的「配件」按鈕：跳出視窗看這艘船出廠的預設配件，依駕駛武器、砲塔、飛彈、護盾、電源、冷卻、量子引擎、雷達、反制分區列出，同款的合併成「× 數量」，砲塔、飛彈架上裝的東西縮排列在下面；按「在配裝模擬打開」可以接著換配件。有配裝資料的船才有按鈕。',
        '艦船的「船價」按鈕：跳出視窗看 RSI 商店的美金價（真錢贊助價，不是遊戲內 aUEC）、現在有沒有在賣、上次 Warbond，以及 2021 年 11 月以來每次上架的時間軸與明細；有資料的船才有按鈕。現況來自 RSI 官方商店，歷史來自 Open Hangar（CC BY 4.0）。',
      ] },
      { title: '飛船組件', sub: 'components', items: [
        '先選組件種類（護盾、發電機、冷卻器、量子引擎、武器、飛彈、雷達…），列出這個種類的全部組件；每個欄位都可以點表頭排序，手機用排序下拉。',
        '欄位是這個種類的全部參數（例如護盾的 HP、回充、各傷害類型的吸收與抗性；量子引擎的速度、啟動、冷卻、油耗），再加上耗電、冷卻、EM／IR、耐久、質量與最低售價；整欄都沒有資料的不顯示。',
        '可以依名稱、廠商篩選；尺寸、等級、分類直接列出這個種類有的選項，點一下選、可以複選；「可購買」「可製作」是開關，打開就只列買得到／做得出來的。買得到的組件按「購買地點」跳出視窗看哪些終端有賣、價格多少（UEX 玩家回報）。資料跟「工具箱 › 配裝模擬」同一份。',
      ] },
      { title: '任務', sub: 'missions', figs: [{ src: 'missions', alt: '展開任務看獎勵藍圖，點「已登記」到艦長室' }], items: [
        '依名稱、類型、星系、勢力、合法性、發佈狀態、聲望（種類、門檻、得到多少）篩選任務，也可以只看有藍圖、只看固定報酬，登入後可以只看自己關注的；列出報酬、聲望異動、冷卻時間。',
        '任務板的合約另外標範圍（本地、區域、全域、星系內）與所屬公會，可以用「合約範圍」「公會」篩選；展開後的聲望門檻會列出需要的公會階級。',
        '藍圖欄顯示這個任務會給的藍圖中，你已登記幾張／共幾張；點一列看說明、條件、每個獎勵池的藍圖與掉落機率。',
        '獎勵藍圖：沒登記的按「登記」，也可以一次登記全部未登記的；已登記的點一下到「艦長室 › 藍圖」的那一張，看材料與品質試算，按瀏覽器的上一頁回到原本的任務。',
        '紅色標籤「未發佈」「開發中」是資料來源（Wiki）的標記，遊戲裡可能接不到；用「發佈狀態」可以只看已發佈或只看未發佈的。',
      ] },
      { title: '勢力聲望', sub: 'missions', items: [
        '任務列表的「勢力」欄點勢力名稱，跳出那個勢力的聲望階級與門檻分數，以及每個階級才能接的任務；有好幾種聲望時可以切換。',
        '展開任務可以看到「前置任務」（要先完成哪些、其中幾個）與「完成後可接」的任務，點任務名稱跳出那個任務的細節。',
      ] },
      { title: '勢力', sub: 'factions', items: [
        '全部勢力一張表：合法性、聲望種類（例如紅風物流有立場與貨運兩種）、任務類型、任務數、有藍圖的任務數。',
        '可以依名稱、聲望種類、任務類型、有沒有任務篩選；預設只列有任務的勢力。',
        '按「聲望」展開：有好幾種聲望時上面一排按鈕切換，每種一條階級表，每一階列出要到這個階級才能接的任務。',
      ] },
      { title: '維克洛', sub: 'wikelo', items: [
        '維克洛（Wikelo Emporium）的交易一筆一列：獎勵（標艦船／武器／護甲／其他，點名稱跳到那個東西所在的資料庫分頁）、要交幾項、可得的維克洛聲望。',
        '按「需要」的「N 項」跳出視窗：每一項的數量（礦物、商品類是 SCU）與取得方式按鈕，按了都再跳出一層視窗顯示那筆資料——購買地點、物品詳細、藍圖配方與品質試算、礦物（哪裡挖得到、用在哪些藍圖與任務）、維克洛換（換得到它的其他維克洛交易）；下面是獎勵與前置條件。',
        '登入後多一欄「我的倉庫」：跟倉庫的數量比對，標「可以換」或「還差幾項」，視窗裡每一項也有「我有」；搜尋卡可以打開「只看我現在能換的」。',
        '可以依交易名稱、獎勵或需要的物品（中英文）搜尋，也能依獎勵種類（艦船、武器、護甲、其他）篩選。',
        '物品、藍圖、艦船列有出現在維克洛交易裡的，會有「維克洛」按鈕，跳出視窗看可以換到它的交易、或要拿它去交的交易。',
      ] },
      { title: '礦物與精煉', sub: 'minerals', figs: [{ src: 'db_minerals', alt: '每種礦物可以在哪裡挖到' }], items: [
        '每種礦物一列：採集方式（船載採礦、地面載具、手持採礦、採集）、可挖的地點數、最高含量與最高出現率、主要地點。',
        '可以依礦物名稱、星系、地點、採集方式篩選；選了地點就是「這裡挖得到什麼」。',
        '按「地點」展開每個地點的星系、類型、採集方式、礦床、含量範圍與出現率（該類礦床在當地的佔比 × 含有這種礦物的機率，遊戲資料的相對值）。',
        '展開後的地點點了會打開星圖飛到那裡；「產地」旁的「星圖」一次標出全部挖得到的地點。',
        '遊戲資料沒有產地的礦物標「需特殊取得」（例如 Carinite），展開可以看怎麼取得；有 Wiki 說明的會附上原文與連結。',
        '「最佳精煉站」是這種礦物產量加成最高的精煉站；每一列「更多」裡的「精煉」看全部精煉站的排名與試算。',
        '上方切到「精煉站」：每站的位置、加成最高與最低的礦物、平均、估算容量；選了礦物就改成每種礦物一欄，加成高的排前面；按「詳細」看全部加成與設施。',
        '上方切到「精煉方式」：每種方式的產率、成本、速度等級。精煉資料來自 UEX 玩家回報。',
        '回波比對在「工具箱 › 礦物回波」。',
      ] },
      { title: '商品購買地點', sub: 'commodities', figs: [{ src: 'warehouse_commodities', alt: '依地點看商品：選行星，列出那裡每個終端賣的商品' }], items: [
        '上方切換查詢方式。「依商品找地點」：勾選好幾種商品，列出「全部都買得到」的交易終端，可以再依星系、行星、地點縮小範圍。',
        '「依地點看商品」：選星系、行星或地點，列出那裡每個交易終端賣哪些商品；可以再用商品名稱、類別縮小。',
        '價格來自 UEX 玩家回報。',
      ] },
      { title: '星圖', sub: 'starmap', items: [
        '3D 星圖，跟航線規劃的同一個：拖曳旋轉、右鍵或雙指拖曳平移、滾輪或雙指縮放，點兩下飛過去；上方切換星系。',
        '「地點」：標出太空站與城市（預設），可以用名稱、類型、設施（補給、外部貨運、貨梯…）篩選；下面的地點按了飛過去。',
        '「礦物產地」：選一種礦物，標出挖得到的地點。點地點或星球會列出那裡挖得到的礦物，再點礦物看它的全部產地。',
      ] },
    ],
  },
  {
    id: 'route', title: '航線', icon: 'bi bi-signpost-split', tab: 'route',
    intro: c => `量子航行路線規劃：${c.subs('route').map(x => `「${x}」`).join('、')}。`,
    blocks: [
      { title: '航線規劃', sub: 'plan', figs: [{ src: 'route_form', alt: '選船、起始油量、起點與途經站點' }, { src: 'route_fill', alt: '按「依星系填入」展開，選星系填入站點' }, { src: 'route_result', alt: '航段表' }, { src: 'route_map', alt: '3D 星圖' }], items: [
        '選船（搜尋條件跟「資料庫 › 艦船」一樣：類型、尺寸、廠商、角色、價格、貨物量，貨物量預設 1 SCU 以上；只看我的機庫）與量子引擎；選好船會顯示速度、油耗、油箱，以及 8／16／32 SCU 貨櫃最多裝幾個；有貨艙網格資料的船旁邊有「網格」按鈕，跳出視窗看 3D 貨艙。',
        '換模組後貨艙會變大的船（例如銀河）另外列出「貨運模組」的版本，要載貨就選那一個。',
        '設定起始油量（百分比或油量，空白＝滿油）、起點、途經站點、終點（最後一站／回到起點／指定地點），可以自動排序。',
        '「途經站點」按「依星系填入」可以選星系一次填入站點（填入後收起）：勾星門、行星軌道站、拉格朗日站、其他太空站、主城、地面站（地面站要先選行星；每類旁邊是符合的數量），也可以只要有外部貨運或特大機庫的，已在清單上的不重複加。',
        '站點清單上方「全部」開關旁的「只開外部貨運」：只開有外部貨運（裝卸碼頭）的站點、其他先關掉（數字是有外部貨運的站數），再按一次回到全部開。',
        '可補給的站點（有補給設施）會標「可補給」，油不夠時會建議在這些站補給；尼克斯的人民服務站（People\'s Service Station）也算可補給。',
        '每個站點前面的開關決定要不要加入這次規劃（最多 40 個），關掉的保留在清單上；列表最上方的「全部」總開關一次全開或全關，「清空站點」移除全部。',
        '自動排序在 11 個站以內算出最佳順序，更多站時用近似排序（接近最佳）。',
        '勾「定期回指定站」並設定每幾站、哪個站，排序時會把回指定站算進去，航段表會多出「回指定站」那一段。',
        '每個站點旁邊的尺標數字是起點到該站的直線距離（不同星系顯示「跨星系」）。',
        '結果預設在跳出視窗裡顯示（關掉「結果用跳出視窗」就接在表單下面）；關掉視窗後可以按「查看航線」再打開。',
        '結果上方的「規劃紀錄」：這趟每次規劃、中途重新規劃、調整順序各記一筆（最多 10 筆），再按「規劃航線」不會蓋掉前面的，點一筆切回去（已去過的勾選、貨物規劃一起回來）；記在這台瀏覽器，重新整理後還在，按「結束」或「終點設為起點」才清空。',
        '表單下面的「儲存路線」把整份表單（起點、站點、終點、船、油量、貨物）存在這台瀏覽器，「我的路線」可以載入、用目前表單覆蓋、改名、刪除；「分享」產生短網址，別人打開（不用登入）會填入表單並自動規劃，他原本有填的表單會先問要不要取代。',
        '「JSON 設定」跳出視窗：「匯出」把同一份表單下載成 JSON 檔或複製內容；「匯入」選檔案、把檔案拖進去或直接貼上內容，可以取代整份表單，或只把檔案裡的站點加進目前的表單；合約分配的設定檔要到「合約分配」匯入。「複製範例」複製一份範例設定檔，地點、船直接寫名稱（英文、中文都可以），匯入時自動對應，對不到的會列出來。',
        '比較要去哪裡買：在物品、艦船、礦物的購買地點，或「商品購買地點」的結果勾選幾個地點，按「匯出 JSON」（或「複製 JSON」），再到這裡的「JSON 設定」匯入，會加進站點並標出買什麼、多少錢；選好起點後按「購買地點比較」，列出每個地點的價格、從起點直接去的時間、距離與燃料，可以排序，用左邊的開關決定哪幾站加入規劃。可以分好幾次匯入不同的東西。',
        '結果有「最快」「最省油」「最順路」三種方案，可以切換總覽（預設）、航段表或 3D 星圖（選過的顯示方式會記住）；「中途插入站點」在三種顯示方式下面都有，每站的「貨物」按鈕在航段表。',
        '「總覽」把整條航線排成一格一格（起點 → 第 1 站 → …），蛇形排列，旁邊可以切「橫向」（一行一行左右來回）或「直向」（一欄一欄上下來回），選過的會記住；40 個站也不用上下捲；格子上有補燃料、外部貨運、特大機庫、貨艙用量的小圖示，滑鼠移上去（手機點一下）才顯示距離、時間、油量、剩油、經過的 OM／跳躍點與這站的裝卸；點站號一樣是標記已去過。',
        '結果右上角的「網格」跳出這艘船的 3D 貨艙網格，「貨櫃試算」跳出貨櫃拆法試算（總量預設是船的貨艙容量，可以改）；Esc 只關最上面那個視窗。',
        '3D 星圖上站點右下角的綠色箱子徽章＝有外部貨運（外掛貨櫃能裝卸），滑鼠移上去或點站點也會顯示有無外部貨運。',
        '3D 星圖右上角的尺標按鈕可以切換顯示起點到各站的直線距離（黃色虛線）。',
        '航段表每一站列出經過的 OM 點與跳躍點、距離、時間、油量、剩油；油不夠時在出發前那一站提示「需補充燃料」。',
        '站點會標特大機庫、外部貨運、對接口等特性。',
      ] },
      { title: '飛行中使用航段表', sub: 'plan', figs: [{ src: 'route_visited', alt: '標記已去過，下一站自動往下移' }, { src: 'route_finish', alt: '完成：結束或終點設為起點' }], items: [
        '點站號圓鈕標記「已去過」，再點一次取消；第一個還沒去的站會標「下一站」。',
        '最左邊的上下按鈕（或拖拉整列）可以調整順序，會重新計算。',
        '按航段表下面的「中途插入站點」跳出視窗：選要加的站（按「加插入站點」可以一次加好幾個），按「重新規劃未完成的行程」，從最後一個已去過的站出發，把剩下的重新排好。',
        '起點、途經站點、終點列在同一個「站點」清單（起／1、2…／終）；選好地點後收成一行，點一下可以改。每一列右邊的「貨物」按鈕可以先填這站要裝或卸的貨物、SCU、最大貨櫃，規劃後自動帶進航段表（並打開貨物規劃）。',
        '「貨物規劃」（可選，在航段表上方打開開關）：航段表多一欄「貨艙」，每一站（含起點）的「貨物」按鈕跳出視窗，設定這站要裝貨或卸貨、貨物名稱、SCU、最大貨櫃（合約常限制 16 或 8 SCU）。',
        '每一筆裝卸自動拆成貨櫃（例如 106 SCU、最大 16 → 16×6、8×1、2×1），也列在動作欄；「貨艙」欄是離開這站時艙內的量與容量，超過容量標紅；卸的比艙內多會提醒。視窗裡「全部卸下」一次把艙內的貨都加成卸貨。',
        '中途重新規劃時，艙內已有的貨會帶到新航線的起點；重新規劃整條航線或按「結束」會清掉貨物規劃。',
        '跑完這趟在結果底部的「完成」列選「結束」（清掉這次的結果）或「終點設為起點」（這趟的最後一站變成新起點、終點清空，途經站點保留，可以直接排下一趟）。',
      ] },
      { title: '合約分配', sub: 'contracts', figs: [{ src: 'contracts_form', alt: '小隊與合約' }, { src: 'contracts_result', alt: '分配結果與各隊航段表' }], items: [
        '分成「小隊」「合約」「航線規劃」三個分頁：小隊與合約是卡片，按「新增小隊」「新增合約」或卡片上的「編輯」跳出視窗填寫，按「確定」才存（沒填完會在視窗裡列出），「刪除」移除。',
        '小隊最多 10 隊，每隊各自選船、起點；勾「我的小隊」的才會套用「只看我的機庫」。',
        '分頁列右邊「JSON 設定」跳出視窗：「匯出」把小隊、合約、航線規劃整份下載成 JSON 檔或複製內容，「匯入」選檔案、把檔案拖進去或直接貼上內容，換掉目前的表單，可以傳給隊友或換電腦接著用；「複製範例」複製一份只用名稱寫的範例。',
        '合約最多 10 份，每份填幾項貨物：商品（可以從商品資料庫選）、取貨點、送貨點與 SCU；取貨點都填了 SCU、送貨點沒填時，按「確定」會把取貨合計平均帶到各送貨點。',
        '全部合約都沒填 SCU（只知道要去哪些站）時，不依載量分，只出「站點平均」：把站點平均分給各小隊。',
        '送貨點要填 SCU；取貨點不知道各拿多少可以留空：不會猜數量，這些取貨點由同一隊一趟全部去完（貨艙預留剩下的全部量）再送，結果顯示「數量未知」。',
        '取貨點、送貨點很多時按「依星系填入」：選星系（地面站要再選行星）、勾站點類型，一次填進該項貨物（各最多 30 個）。',
        '所有貨物都送到同一批地點時勾「共同送貨點」：上方設定送貨點（也能依星系填入），各項貨物只填要送到各點的 SCU，留空的點就是這項貨物不送那裡。',
        '共同起點、共同送貨點、結束、起始油量在「航線規劃」分頁；按「分析分配」，得到「最快完成」「總時間最少」「總油量最少」「站點平均」四種方案：哪一趟貨給哪一隊，以及各隊的航段表與 3D 星圖。',
        '「站點平均」是每個站點（取貨、送貨都算）只給一隊去，各隊航程盡量一樣；同一筆貨的取、送站點一定同一隊，有貨物相連的站點會綁在一起分；站點太集中（例如同一個倉庫取貨）分不開時，會改成讓取貨站（或送貨站）由多隊共用，結果上會標示。',
        '同名商品分屬不同合約時會提醒取貨時分開放、送貨時分開繳交；外掛貨櫃船（Hull 系列）只會派到有外部貨運的站。',
        '各隊結果一樣有總覽（預設）、航段表、3D 星圖；航段表可以標已去過、調整順序、中途插入重新規劃。合約的取貨點、送貨點跟航線規劃的站點同一種排法（選好地點收成一行，點一下可以改）。',
        '每項貨物可以設「最大貨櫃」（合約限制的貨櫃大小）；結果打開「貨物規劃」後，取貨自動帶成裝貨、送貨帶成卸貨（數量未知的取貨用送貨量估），拆成貨櫃並顯示每站貨艙用量，每站「貨物」視窗可以再調整。',
      ] },
    ],
  },
  {
    id: 'toolbox', title: '工具箱', icon: 'bi bi-tools', tab: 'toolbox',
    intro: c => `${c.subs('toolbox').join('、')}都在這個分頁的子分頁裡；${c.subs('toolbox', true).length ? `除了${c.subs('toolbox', true).join('、')}，` : ''}都不用登入。`,
    blocks: [
      { title: '礦物回波', sub: 'mining', figs: [{ src: 'mining', alt: '回波比對與礦物訊號參考' }], items: [
        '回波比對：輸入掃描器上看到的訊號值，反查可能是哪種礦床、一叢幾顆。',
        '礦物訊號參考：每種礦床可能含哪些礦物、比例與出現機率。',
        '礦物卡片附售價（精煉品／原礦）與精煉資料（各精煉站的產量加成、容量、精煉方式）。',
      ] },
      { title: '配裝模擬', sub: 'loadout', figs: [{ src: 'loadout', alt: '選船後依掛點分區列出配件，左邊即時算出傷害與防禦' }], items: [
        '選一艘船（機庫裡的船會列成按鈕），右邊依掛點分區列出每一格：駕駛武器、有人／遙控砲塔、點防禦、飛彈、護盾、電源、冷卻、量子引擎、雷達、反制。',
        '一模一樣的幾格合成一列並標「N×」，按「更換」會整組一起換；鎖頭表示這一格不能換。',
        '更換視窗只列裝得上的配件（種類、尺寸、船專屬配件都會檢查），可以搜尋、依數值排序；換砲塔、雲台或飛彈架時，原本的武器裝得下就保留，否則換上它預設的。',
        '左邊即時算出單發、持續、爆發 DPS（分駕駛、有人砲塔、遙控砲塔、點防禦）、飛彈總傷害、護盾 HP 與回充、量子速度與航程；也列出船體、裝甲減傷、偏轉門檻和穿透倍率，每把武器下面有基礎穿透距離。',
        '「電源與訊號」：每個耗電配件一欄電格，點格子調整分到幾格（虛線格是最少要給的格數，點最上面那格可以減一格），上方顯示電力與冷卻用量，超出時會標紅。「自動分配」依發電量平均分給護盾、武器、冷卻、雷達；「全部開滿」看最大值。',
        '分到的電格會影響護盾回充、冷卻產量，以及 EM／IR 訊號；「戰鬥」與「量子」兩種模式分開記（量子模式護盾關閉、量子引擎開啟）。換發電機時發電格數依發電量比例估算。',
        '換過的配裝會記在網址上，按「複製連結」就能分享，也可以貼到艦隊「編輯」裡的配件網址；「重設配裝」回到出廠配置。',
      ] },
      { title: '戰術小隊（會員）', sub: 'squads', figs: [{ src: 'squads', alt: '分配表：小隊 → 艦船 → 人員，右上可以開分享連結' }], items: [
        '排出團戰或活動的分工：小隊 → 艦船 → 人員。登入的玩家都能建立，所有人都看得到全部的表；只有建立者能編輯、刪除。',
        '「新增分配表」後填名稱、行動時間、備註，按「新增小隊」；每個小隊可以設隊長、備註，用上下箭頭調整順序。',
        '「加入艦船」打船名選船（沒打字時先列自己機庫的船）；可以填識別名稱（例如一號機），船名旁顯示「目前人數 / 建議乘員」，超過時標紅。',
        '「加入人員」打暱稱或遊戲ID，選玩家就綁定那個人；選最後一項「加為未註冊人員」就只記名字（還沒註冊網站的人），名字後面標「未註冊」。',
        '每個人可以填職位（下拉有駕駛、砲手、工程師、醫療、陸戰…，也可以自己打），用「移到」換船或換小隊；同一個人出現兩次會標「重複」（不擋，可能真的要兼任）。',
        '改完按「儲存」才會存進去；同一張表在兩個視窗同時改，後存的會提示重新載入。',
        '「分享連結」打開後，知道連結的人不用登入就能看（唯讀，只有暱稱與職位）；「重新產生」會讓舊連結失效，關掉分享也是。',
        '別人的表打開是唯讀；按「複製成我的」可以複製一份自己改。開著的表會記在網址上，貼給公會成員會直接打開那張。',
      ] },
      { title: '貨艙網格', sub: 'cargo', figs: [{ src: 'cargo', alt: '自動裝滿後的貨艙' }], items: [
        '加入幾艘船（或按「加入機庫的船」），每艘填 1／2／4／8／16／32 SCU 各種貨櫃的數量，按「裝載」擺進船的貨艙網格；放不下的會列出來。',
        '「自動裝滿」用最大的貨櫃把貨艙塞滿並填好數量。',
        '右邊 3D 檢視：拖拉旋轉、滾輪或兩指縮放，右上角可以切俯視或重設視角；貨櫃依大小上色。',
        '貨艙網格資料來自 sc-cargo.space。',
      ] },
      { title: '貨櫃試算', sub: 'crates', items: [
        '輸入總量（SCU），勾可用的貨櫃尺寸（32、24、16、8、4、2、1），列出要幾個、怎麼拆。',
        '最少貨櫃數的拆法排第一（底色標示），也列出多 1～2 個貨櫃的其他拆法。',
        '用選的貨櫃湊不剛好時（例如 106 只用 16／8／4），列出最接近的少一點、多一點兩種。',
        '只算數量，船的網格擺不擺得下請用「貨艙網格」。',
      ] },
      { title: '酬勞分配', sub: 'payout', figs: [{ src: 'payout', alt: '酬勞分配' }], items: [
        '輸入總金額、成員與稅率，每個人可以調成數（預設平均分），列出每個人的稅前、稅、稅後金額。',
      ] },
      { title: '聲望追蹤器', sub: 'reputation', items: [
        '遊戲的聲望畫面只有階級和進度條：選勢力（有好幾種聲望時再選種類）與目前的階級，再填進度條的 %。',
        '進度條可以上傳或貼上（Ctrl+V／⌘V）聲望畫面的截圖，在圖上拖曳框住進度條就會自動算填滿幾 %；讀不準時調「門檻」或直接輸入 %。截圖只在瀏覽器裡算，不會上傳。',
        '換算出目前聲望分數、距離下一階還差多少、整體進度，以及照這個勢力任務的平均聲望，估再做幾個任務會升階。',
      ] },
      { title: 'LOG 解析', sub: 'gamelog', items: [
        '選你電腦上的 Game.log（遊戲安裝資料夾裡），整理成中文事件時間軸與這次遊玩的回顧。',
        '檔案只在瀏覽器裡解析，不會上傳到伺服器。',
        'Chrome／Edge 可以用「選擇並監看」持續讀取新的紀錄；遊戲裝在系統資料夾時瀏覽器會擋，請改用一般的「選擇 Game.log」。',
      ] },
      { title: '中文轉碼', sub: 'chatcode', figs: [{ src: 'chatcode', alt: '中文轉成代碼' }], items: [
        '遊戲聊天打不了中文：輸入中文會轉成「[zh] @代碼」，複製到遊戲裡；收到 @代碼 也能轉回中文。',
        '下半部可以查遊戲文字代碼（localization key）對應的中文。',
      ] },
    ],
  },
  {
    id: 'search', title: '查詢持有資訊', icon: 'bi bi-search', tab: 'search',
    blocks: [
      { figs: [{ src: 'search', alt: '物品、藍圖、船艦整合在一張表' }], items: [
        '查公會裡誰有某個物品（數量、地點）、誰登記了某張藍圖、誰有哪款船。',
        '一張搜尋卡＋一張列表：物品、藍圖、船艦都列在同一張表，不屬於那一類的欄位是空的（例如藍圖沒有數量）。',
        '名稱直接打字就會篩，也可以從清單選定某個物品／藍圖／船；玩家可以選好幾位，看他們有什麼。',
        '種類用三種顏色區分：物品（主強調色）、船艦（次要強調色）、藍圖（綠色）；「種類」按鈕上有各類的數量；選了物品／藍圖／船艦其中一種，會多出那一種專用的條件（類型、地點、尺寸、廠商等）。',
        '不分種類都能用的條件：我有的／我沒有的、有公開 Discord（聯絡得到的人）、持有人數範圍（例如只有 1 人有的）。',
        '物品可以再依尺寸、等級、組件類別、廠商、庫存歸屬（玩家或公會共享庫）、總數量篩；藍圖可以依材料、有沒有解鎖任務；船艦可以依取得方式、其他資料、價格、貨物量、識別名稱、有沒有公開的配件網址、總數量。',
        '不選條件時列出全部；點表頭排序；按「詳細」看持有者（物品會列出放在哪裡）。',
        '船艦的配件網址直接列在船名下面，按鈕標「玩家 · 識別名稱 · 配件碼」（沒填識別名稱、又有好幾艘時標第幾艘）。',
        '查詢條件會記在網址上，按「複製連結」貼給隊友，對方打開就是同一個查詢。',
      ] },
    ],
  },
  {
    id: 'tools', title: '工具網站', icon: 'bi bi-link-45deg', tab: 'tools',
    blocks: [
      { title: '軟體下載', items: ['最上面是公會提供的工具軟體，每個軟體列出 Windows、Android、iOS 各平台的最新版本與檔案大小，按「下載」就下載（iOS 這類外部商店會開新頁）；跟你現在用的裝置一樣的平台排在最前面，標「這台裝置」。', '舊版本收在「其他版本」裡。不用登入就能下載。'] },
      { figs: [{ src: 'tools', alt: '工具網站' }], items: ['公會整理的外部工具網站連結，依標籤分組，每張卡片有網址與說明，按「開啟」開新頁。', '可以搜尋名稱、網址、說明、標籤；上面的標籤按鈕（或卡片上的標籤）按了就只看那幾類，可以多選。'] },
    ],
  },
  {
    id: 'profile', title: '個人資料', icon: 'bi bi-person-gear',
    blocks: [
      { figs: [{ src: 'profile', alt: '個人資料' }], items: [
        '點最上方自己的名字（右邊有齒輪）打開「個人資料」視窗：修改暱稱、Discord、備註，更改密碼，產生 Discord 綁定碼。',
        '「顯示的分頁」：勾選要顯示哪些分頁；有些分頁預設不顯示，需要時在這裡打開。',
      ] },
    ],
  },
]

// ── 後台的分頁開放狀態：不開放的分頁／下層分頁不寫（先用玩家頁存的快取，再跟後端拿最新的） ──
const TAB_ACCESS_CACHE = 'sc_player_tab_access'
const TAB_ORDER_CACHE = 'sc_player_tab_order'
const readCache = (key, fallback) => {
  try {
    const v = JSON.parse(localStorage.getItem(key) || 'null')
    return v ?? fallback
  } catch {
    return fallback
  }
}
const tabAccess = ref(normalizeTabAccess(readCache(TAB_ACCESS_CACHE, {})))
const tabOrder = ref(readCache(TAB_ORDER_CACHE, []))
async function loadTabConfig() {
  const res = await playerAuth.playerFetch('/player/tab-config')
  const body = res?.ok ? await res.json().catch(() => null) : null
  if (!body?.success) return
  tabAccess.value = normalizeTabAccess(body.data?.tab_access || {})
  tabOrder.value = Array.isArray(body.data?.tab_order) ? body.data.tab_order : []
}
const closed = (tab, sub) => {
  if (!tab) return false
  if (Array.isArray(sub)) return sub.every(x => isTabClosed(tabAccess.value, tab, x))
  return isTabClosed(tabAccess.value, tab, sub || '')
}
/** 說明文字用：開放的下層分頁名稱（memberOnly＝只要會員功能的） */
function subs(tab, memberOnly = false) {
  return openSubTabs(tabAccess.value, tab, tabOrder.value).filter(x => !memberOnly || x.member).map(x => x.label)
}
const ctx = computed(() => {
  const tabs = orderTabs(PLAYER_TABS, tabOrder.value).filter(t => !closed(t.key))
  const withSubs = (t, member) => {
    const list = openSubTabs(tabAccess.value, t.key, tabOrder.value).filter(x => !!x.member === member).map(x => x.label)
    return list.length ? `${t.label}（${list.join('、')}）` : t.label
  }
  const publicList = tabs.filter(t => !t.member).map(t => withSubs(t, false)).join('、')
  const memberList = [
    ...tabs.filter(t => t.member).map(t => withSubs(t, false)),
    ...tabs.filter(t => !t.member).flatMap(t => openSubTabs(tabAccess.value, t.key, tabOrder.value)
      .filter(x => x.member).map(x => `${t.label} › ${x.label}`)),
  ].map(x => `「${x}」`).join('、')
  return { publicList, memberList, subs }
})
const sections = computed(() => ALL_SECTIONS
  .filter(s => !closed(s.tab, s.sub))
  .map(s => ({ ...s, blocks: s.blocks.filter(b => !s.tab || !b.sub || !closed(s.tab, b.sub)) }))
  .filter(s => s.blocks.length))

const blockId = (s, i) => `${s.id}-${i + 1}`

// ── 大綱的「目前位置」：畫面上方 1/3 處經過的最後一個章節／小節標題 ──
const activeId = ref('')
const activeSec = ref('start')
const outlineEl = ref(null)
function updateActive() {
  const line = window.innerHeight * 0.3
  let sec = sections.value[0]?.id || ''
  let id = sec
  for (const s of sections.value) {
    const el = document.getElementById(s.id)
    if (el && el.getBoundingClientRect().top <= line) { sec = s.id; id = s.id }
    s.blocks.forEach((b, i) => {
      if (!b.title) return
      const h = document.getElementById(blockId(s, i))
      if (h && h.getBoundingClientRect().top <= line) id = blockId(s, i)
    })
  }
  // 捲到底：最後一章
  if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) {
    sec = sections.value[sections.value.length - 1]?.id || sec
    if (!id.startsWith(sec)) id = sec
  }
  if (activeId.value !== id) {
    activeId.value = id
    activeSec.value = sec
    // 大綱很長時，讓目前那一項留在看得到的地方
    requestAnimationFrame(() => outlineEl.value?.querySelector('.active:last-of-type, .help-outline__sub.active, .help-outline__sec.active')
      ?.scrollIntoView({ block: 'nearest' }))
  }
}
let ticking = false
const onScroll = () => {
  if (ticking) return
  ticking = true
  requestAnimationFrame(() => { ticking = false; updateActive() })
}
onMounted(() => {
  loadTabConfig()
  window.addEventListener('scroll', onScroll, { passive: true })
  window.addEventListener('resize', onScroll)
  updateActive()
})
onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  window.removeEventListener('resize', onScroll)
})
</script>

<style scoped>
.help-page { min-height: 100vh; padding: 1rem; }
.help-wrap { max-width: 56rem; margin: 0 auto; min-width: 0; }
.help-outline { display: none; }
/* 寬螢幕：內容在左、大綱在右（捲動時固定），上面的目錄藏起來 */
@media (min-width: 1200px) {
  .help-layout { display: grid; grid-template-columns: minmax(0, 56rem) 15rem; gap: 1.5rem; justify-content: center; align-items: start; }
  .help-wrap { margin: 0; }
  .help-head .help-toc { display: none; }
  .help-outline {
    display: block; position: sticky; top: 1rem; max-height: calc(100vh - 2rem);
    display: flex; flex-direction: column;
    padding: .75rem; border: 1px solid var(--sf-border); border-radius: .6rem; background: var(--sf-panel);
  }
}
.help-outline__head { font-weight: 700; color: var(--sf-text-strong, var(--sf-text)); padding: 0 .25rem .5rem;
  border-bottom: 1px solid var(--sf-border); margin-bottom: .4rem; }
.help-outline__body { overflow-y: auto; min-height: 0; flex: 1 1 auto; display: flex; flex-direction: column; }
.help-outline .help-outline__sec, .help-outline .help-outline__sub {
  display: block; text-decoration: none; color: var(--sf-text-muted); border-left: 2px solid transparent;
  padding: .2rem .5rem; line-height: 1.4; border-radius: 0 .3rem .3rem 0;
}
.help-outline .help-outline__sec { font-weight: 600; color: var(--sf-text); margin-top: .35rem; }
.help-outline .help-outline__sub { padding-left: 1.1rem; font-size: var(--sf-fs-sm); }
.help-outline .help-outline__sec:hover, .help-outline .help-outline__sub:hover { color: var(--sf-accent-text, var(--sf-accent)); background: var(--sf-hover-bg, rgba(127, 127, 127, .08)); }
.help-outline .help-outline__sec.active { color: var(--sf-accent-text, var(--sf-accent)); }
.help-outline .help-outline__sub.active { color: var(--sf-accent-text, var(--sf-accent)); border-left-color: var(--sf-accent);
  background: rgba(var(--sf-accent-rgb), .1); }
.help-h3 { scroll-margin-top: 1rem; }
.help-head { margin-bottom: 1rem; }
.help-title { font-size: var(--sf-fs-xl); font-weight: 700; margin: 0; color: var(--sf-text-strong, var(--sf-text)); }
.help-toc { display: flex; flex-wrap: wrap; gap: .4rem; margin-top: .9rem; }
.help-toc__item {
  display: inline-flex; align-items: center; padding: .3rem .75rem; border-radius: 999px;
  border: 1px solid var(--sf-border-hi); background: var(--sf-chip-bg); color: var(--sf-text);
  font-size: var(--sf-fs-base); text-decoration: none;
}
.help-toc__item:hover { border-color: var(--sf-accent); color: var(--sf-accent-text, var(--sf-accent)); }
.help-card { margin-bottom: 1rem; scroll-margin-top: 1rem; }
.help-h2 { font-size: var(--sf-fs-lg); font-weight: 700; margin-bottom: .5rem; color: var(--sf-accent-text, var(--sf-accent)); }
.help-h3 { font-size: var(--sf-fs-md); font-weight: 700; margin: .75rem 0 .35rem; color: var(--sf-text-strong, var(--sf-text)); }
.help-intro { color: var(--sf-text-muted); font-size: var(--sf-fs-base); margin-bottom: .25rem; }
.help-list { margin: 0; padding-left: 1.25rem; font-size: var(--sf-fs-base); line-height: 1.7; color: var(--sf-text); }
.help-list li + li { margin-top: .2rem; }
.help-fig { margin: .75rem 0 .25rem; }
.help-fig a { display: block; }
.help-fig img {
  display: block; width: 100%; height: auto; border-radius: .5rem;
  border: 1px solid var(--sf-border-hi); background: var(--sf-chip-bg);
}
.help-fig figcaption { margin-top: .35rem; font-size: var(--sf-fs-base); color: var(--sf-text-muted); text-align: center; }
</style>
