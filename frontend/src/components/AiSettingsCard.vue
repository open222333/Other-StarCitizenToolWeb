<!--
  後台「系統設定」：AI 問答（Discord /ask，只有 admin 看得到）。見 src/ai/、GET／PUT /data/ai/config。
  - 啟用開關（關掉時 Discord /ask 不能用；下面的「測試」照樣可以用）＋「使用說明」（/ask 的用法；機器人與 Webhook 的設定說明在「系統設定 › Discord」的 DiscordHelp.vue）
  - 分配方式：照順序（第一家能用就一直用，不能用才換下一家）／輪流（每一題換下一把 key，「只當備援」的家只在其他都不能用時才用）
  - 供應商：順序用上下按鈕調整，各自的啟用、模型、目前狀態（冷卻中、今天次數）
  - 每家可以有好幾把 API key（例如朋友各自提供的免費 key）：提供者、key（只顯示末 4 碼；留空＝不改）、每日上限（空＝不限）、
    啟用、順序、刪除（儲存後才刪）；每把各自的冷卻、今天／近 7 天次數、最後錯誤、剩餘額度
    （最後一次回應帶的 x-ratelimit-* 標頭，Groq／OpenAI 有、Gemini 不提供，Cerebras／OpenRouter 格式不同不顯示；不會為了查額度另外發請求）。同一家的 key 照順序用，都不能用才換下一家
  - 模型：有模型清單（排程「AI 模型清單」從各家 /models 抓，見 src/ai/models.py）就用下拉選；還沒抓過就用文字框。
    設定的模型被停用時標「已停用」，實際會改用預設模型
  - 模型清單：新增日期、停用日期、最後編輯日期，可以立即更新（POST /data/ai/models/sync）
  - 同時回答：Discord 一次回答幾題（1～5，預設 1），其他人排隊（bot/cogs/ask.py 的 AskQueue）
  - 對話記憶：同一個人在同一個頻道閒置多久內再 /ask 會接上前文（30 分鐘～7 天，預設 1 小時；src/ai/conversation.py）
  - 每人限流（Discord）：每分鐘／每天幾次，各自可以關掉（關掉＝不限）
  - 測試問答、最近紀錄
-->
<template>
  <div class="card border-0 shadow-sm mb-3">
    <div class="card-body p-4">
      <h6 class="fw-semibold mb-1"><i class="bi bi-robot me-1"></i>AI 問答（Discord /ask）</h6>
      <p class="text-body-secondary small mb-3">Discord 的 /ask 用 AI 回答問題。供應商照「分配方式」照順序或輪流使用，額度用完或出錯就換下一家；API key 只顯示末 4 碼。</p>
      <div v-if="message && messageType === 'danger'" class="alert alert-danger py-2">{{ message }}</div>
      <div v-if="loading" class="text-muted small">載入中…</div>
      <template v-else-if="cfg">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-3">
          <div class="form-check form-switch mb-0">
            <input id="ai-enabled" v-model="form.enabled" class="form-check-input" type="checkbox" role="switch">
            <label class="form-check-label" for="ai-enabled">開放 Discord /ask</label>
          </div>
          <button type="button" class="btn btn-sm btn-outline-secondary ms-auto" :aria-expanded="helpOpen ? 'true' : 'false'"
            @click="helpOpen = !helpOpen">
            <i class="bi me-1" :class="helpOpen ? 'bi-chevron-up' : 'bi-chevron-down'"></i>使用說明</button>
        </div>
        <!-- AI 問答（/ask）自己的用法；機器人與 Webhook 的設定說明在「系統設定 › Discord」（DiscordHelp.vue） -->
        <div v-if="helpOpen" class="ai-help mb-3">
          <div class="ai-help__step">
            <div class="fw-semibold">一、先設定好機器人</div>
            <div>機器人的建立、token、伺服器 ID、權限與啟動，在
              <router-link :to="{ query: { tab: 'discord' } }">「系統設定 › Discord」</router-link>（那裡有「Discord 設定說明」）。狀態是「已連線」再往下。</div>
          </div>
          <div class="ai-help__step">
            <div class="fw-semibold">二、在這裡開啟</div>
            <ol class="mb-0">
              <li>下面至少一家供應商「新增 key」並貼上 API key</li>
              <li>打開上面的「開放 Discord /ask」，按「儲存」</li>
              <li>用下面的「測試」先問一題，確認 AI 回答正常</li>
            </ol>
          </div>
          <div class="ai-help__step">
            <div class="fw-semibold">三、在 Discord 使用</div>
            <div>在伺服器頻道打 <code>/ask</code> 加上問題，例如「C2 遊戲幣多少？」「誰有大力神 C2？」。同一個人在同一個頻道再 <code>/ask</code>
              （例如「那租的呢？」）會接上自己的上一題（最近 6 題，閒置超過下面「對話記憶」的時間就重新開始）；想換話題就選 <code>重新開始</code>。
              「系統設定 › Discord」打開「直接打字追問」時，回覆機器人的回答或 @機器人 也算追問。
              一般問題也可以問，AI 用自己知識回答的會標「一般知識，可能已過時」。
              同時有人在問時會排隊（顯示「排隊中，前面還有 N 位」，輪到時換成回答），一次回答幾題照下面的「同時回答」；免費額度小建議 1 題。
              只能在伺服器裡用、不能私訊；每人次數照下面的「每人每分鐘／每人每天」（可以分別關掉）。</div>
          </div>
          <div class="ai-help__step">
            <div class="fw-semibold">疑難排解</div>
            <ul class="mb-0">
              <li>沒看到 /ask：看「系統設定 › Discord」的機器人狀態與「Discord 設定說明」的疑難排解</li>
              <li>回「AI 問答目前沒有開放」：「開放 Discord /ask」沒打開或沒儲存</li>
              <li>回「暫時忙碌」：沒有啟用中的 key，或全部在冷卻／到上限；看各把 key 的「最後錯誤」</li>
            </ul>
          </div>
        </div>

        <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
          <span class="fw-semibold">供應商</span>
          <!-- 分配方式：照順序（第一家能用就一直用）／輪流（每一題換下一把 key，「只當備援」的不參與） -->
          <SfChoice v-model="form.strategy" required label="分配方式" class="ms-2"
            :options="[{ value: 'order', label: '照順序' }, { value: 'round_robin', label: '輪流' }]" />
        </div>
        <div v-for="(p, i) in form.providers" :key="p.key" class="ai-provider mb-2">
          <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
            <span class="badge text-bg-secondary">{{ i + 1 }}</span>
            <span class="fw-semibold">{{ p.label }}</span>
            <div class="form-check form-switch mb-0 ms-2">
              <input :id="`ai-p-${p.key}`" v-model="p.enabled" class="form-check-input" type="checkbox" role="switch">
              <label class="form-check-label" :for="`ai-p-${p.key}`">啟用</label>
            </div>
            <div v-if="form.strategy === 'round_robin'" class="form-check form-switch mb-0">
              <input :id="`ai-bk-${p.key}`" v-model="p.backup_only" class="form-check-input" type="checkbox" role="switch">
              <label class="form-check-label" :for="`ai-bk-${p.key}`">只當備援</label>
            </div>
            <span v-if="runtime(p.key).cooldown" class="badge text-bg-warning">冷卻中 {{ runtime(p.key).cooldown }} 秒</span>
            <span class="badge text-bg-light border">今天 {{ runtime(p.key).today }} 次</span>
            <span v-if="p.keys.length > 1" class="badge text-bg-light border">{{ p.keys.length }} 把 key</span>
            <div class="ms-auto d-flex gap-1">
              <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="i === 0" :aria-label="`${p.label} 往前`"
                @click="move(i, i - 1)"><i class="bi bi-arrow-up"></i></button>
              <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="i === form.providers.length - 1"
                :aria-label="`${p.label} 往後`" @click="move(i, i + 1)"><i class="bi bi-arrow-down"></i></button>
            </div>
          </div>
          <div class="row g-2 mb-2">
            <div class="col-12 col-md-6">
              <label class="form-label small fw-semibold mb-1" :for="`ai-model-${p.key}`">模型
                <span v-if="p.model_disabled && p.model === cfg.providers.find(x => x.key === p.key)?.model"
                  class="badge text-bg-danger fw-normal ms-1">已停用，目前改用 {{ p.default_model }}</span>
              </label>
              <select v-if="modelOptions(p).length" :id="`ai-model-${p.key}`" v-model="p.model" class="form-select form-select-sm">
                <option v-for="o in modelOptions(p)" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
              <input v-else :id="`ai-model-${p.key}`" v-model="p.model" type="text" class="form-control form-control-sm"
                :placeholder="p.default_model">
            </div>
            <!-- Cloudflare Workers AI：API 網址要帶帳號 ID（Z2） -->
            <div v-if="p.needs_account" class="col-12 col-md-6">
              <label class="form-label small fw-semibold mb-1" :for="`ai-account-${p.key}`">帳號 ID
                <span v-if="!p.account_id?.trim()" class="small text-danger fw-normal ms-1">未設定（這家不會用到）</span></label>
              <input :id="`ai-account-${p.key}`" v-model="p.account_id" type="text" maxlength="64" class="form-control form-control-sm"
                autocomplete="off" spellcheck="false">
            </div>
          </div>
          <div class="d-flex align-items-center gap-2 mb-1">
            <span class="small fw-semibold">API key</span>
            <span v-if="!p.keys.length" class="small text-danger">未設定</span>
            <a :href="p.key_url" target="_blank" rel="noopener noreferrer" class="small">取得 key</a>
          </div>
          <div v-if="p.keys.length" class="table-responsive">
            <table class="table table-sm align-middle mb-1 ai-keys">
              <thead><tr>
                <th class="text-nowrap">#</th><th>提供者</th><th>API key</th><th class="text-nowrap">每日上限</th>
                <th class="text-nowrap text-end">今天／7 天</th><th class="text-nowrap">剩餘額度</th><th class="text-nowrap">啟用</th><th></th>
              </tr></thead>
              <tbody>
                <template v-for="(k, ki) in p.keys" :key="k.uid">
                  <tr :class="{ 'ai-key--removed': k.remove, 'text-body-tertiary': !k.enabled && !k.remove }">
                    <td class="text-nowrap">{{ ki + 1 }}</td>
                    <td><input v-model="k.owner" readonly @focus="unlockInput" type="text" autocomplete="off" data-1p-ignore data-lpignore="true" data-bwignore class="form-control form-control-sm" maxlength="40"
                      :aria-label="`${p.label} #${ki + 1} 提供者`" placeholder="例如：小明" :disabled="k.remove"></td>
                    <td>
                      <input v-model="k.newKey" readonly @focus="unlockInput" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore class="form-control form-control-sm secret-input"
                        :aria-label="`${p.label} #${ki + 1} API key`" :disabled="k.remove"
                        :placeholder="k.id ? `${k.masked_key}（留空＝不改）` : '貼上 API key'">
                      <!-- 存的 key 不是英數符號（例如貼成說明文字）：當作停用，換一把正確的就會自動啟用 -->
                      <span v-if="k.invalid && !k.newKey.trim()" class="badge text-bg-danger mt-1">格式不對，已停用，請重新貼上</span>
                    </td>
                    <td><input v-model="k.daily_limit" type="number" min="1" class="form-control form-control-sm ai-keys__limit"
                      :aria-label="`${p.label} #${ki + 1} 每日上限`" placeholder="不限" :disabled="k.remove"></td>
                    <td class="text-end text-nowrap small">
                      <template v-if="k.id">
                        <span v-if="keyRt(p.key, k.id).cooldown" class="badge text-bg-warning me-1">冷卻 {{ keyRt(p.key, k.id).cooldown }} 秒</span>
                        <span v-if="k.daily_limit && keyRt(p.key, k.id).today >= +k.daily_limit" class="badge text-bg-secondary me-1">已達上限</span>
                        {{ keyRt(p.key, k.id).today }}／{{ keyRt(p.key, k.id).week }}
                      </template>
                      <span v-else class="text-muted">新增</span>
                    </td>
                    <td class="small ai-quota">
                      <template v-if="k.id && keyRt(p.key, k.id).quota">
                        <div v-for="q in quotaLines(keyRt(p.key, k.id).quota)" :key="q.kind" class="ai-quota__line" :title="q.title">
                          <div class="d-flex align-items-baseline gap-1 text-nowrap">
                            <span>{{ q.label }}</span>
                            <span v-if="q.done" class="text-muted">已重置</span>
                            <template v-else>
                              <span :class="{ 'text-danger fw-semibold': q.low }">{{ q.text }}</span>
                              <span v-if="q.reset" class="text-muted ms-auto">{{ q.reset }}</span>
                            </template>
                          </div>
                          <div class="progress ai-quota__bar" role="progressbar" :aria-label="`${p.label} #${ki + 1} ${q.label}剩餘`"
                            :aria-valuenow="q.pct" aria-valuemin="0" aria-valuemax="100">
                            <div class="progress-bar" :class="q.barClass" :style="{ width: `${q.pct}%` }"></div>
                          </div>
                        </div>
                        <div class="text-muted ai-keys__at">{{ fmtTime(keyRt(p.key, k.id).quota.at) }} 記錄</div>
                      </template>
                      <!-- 沒有額度標頭（Gemini）但有設每日上限：用自己記的今天次數畫 -->
                      <div v-else-if="k.id && k.daily_limit" class="ai-quota__line" :title="`今天已用 ${keyRt(p.key, k.id).today} 次（自己記的）`">
                        <div class="d-flex align-items-baseline gap-1 text-nowrap">
                          <span>今日上限</span>
                          <span>{{ fmtNum(Math.max(0, +k.daily_limit - keyRt(p.key, k.id).today)) }}／{{ fmtNum(+k.daily_limit) }}</span>
                        </div>
                        <div class="progress ai-quota__bar" role="progressbar" :aria-label="`${p.label} #${ki + 1} 今日上限剩餘`"
                          :aria-valuenow="dailyPct(k, p.key)" aria-valuemin="0" aria-valuemax="100">
                          <div class="progress-bar" :class="barClass(dailyPct(k, p.key))" :style="{ width: `${dailyPct(k, p.key)}%` }"></div>
                        </div>
                      </div>
                      <span v-else-if="p.key === 'gemini'" class="text-muted">不提供</span>
                      <span v-else class="text-muted">—</span>
                    </td>
                    <td>
                      <div class="form-check form-switch mb-0">
                        <input v-model="k.enabled" class="form-check-input" type="checkbox" role="switch" :disabled="k.remove"
                          :aria-label="`${p.label} #${ki + 1} 啟用`">
                      </div>
                    </td>
                    <td class="text-nowrap text-end">
                      <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="ki === 0"
                        :aria-label="`${p.label} #${ki + 1} 往前`" @click="moveKey(p, ki, ki - 1)"><i class="bi bi-arrow-up"></i></button>
                      <button type="button" class="btn btn-sm ms-1" :class="k.remove ? 'btn-secondary' : 'btn-outline-danger'"
                        @click="removeKey(p, ki)">{{ k.remove ? '復原' : '刪除' }}</button>
                    </td>
                  </tr>
                  <tr v-if="k.id && keyRt(p.key, k.id).last_error && !k.remove" class="ai-keys__err">
                    <td></td><td colspan="7" class="small text-muted pt-0">最後錯誤：{{ keyRt(p.key, k.id).last_error }}</td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
          <button type="button" class="btn btn-sm btn-outline-primary" :disabled="p.keys.length >= 20" @click="addKey(p)">
            <i class="bi bi-plus-lg me-1"></i>新增 key</button>
        </div>

        <div class="row g-2 mt-1 mb-3">
          <div class="col-6 col-md-2">
            <label class="form-label small fw-semibold mb-1" for="ai-conc">同時回答</label>
            <select id="ai-conc" v-model.number="form.concurrency" class="form-select form-select-sm">
              <option v-for="n in 5" :key="n" :value="n">{{ n }} 題</option>
            </select>
          </div>
          <div class="col-6 col-md-2">
            <label class="form-label small fw-semibold mb-1" for="ai-conv">對話記憶</label>
            <select id="ai-conv" v-model.number="form.conversation_minutes" class="form-select form-select-sm">
              <option v-for="o in convOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
          </div>
          <div class="col-6 col-md-3">
            <div class="d-flex align-items-center justify-content-between mb-1">
              <label class="form-label small fw-semibold mb-0" for="ai-pm">每人每分鐘</label>
              <div class="form-check form-switch mb-0">
                <input id="ai-pm-on" v-model="form.user_per_minute_on" class="form-check-input" type="checkbox" role="switch">
                <label class="form-check-label small" for="ai-pm-on">限制</label>
              </div>
            </div>
            <input id="ai-pm" v-model.number="form.user_per_minute" type="number" min="1" max="60" class="form-control form-control-sm"
              :disabled="!form.user_per_minute_on">
          </div>
          <div class="col-6 col-md-3">
            <div class="d-flex align-items-center justify-content-between mb-1">
              <label class="form-label small fw-semibold mb-0" for="ai-pd">每人每天</label>
              <div class="form-check form-switch mb-0">
                <input id="ai-pd-on" v-model="form.user_per_day_on" class="form-check-input" type="checkbox" role="switch">
                <label class="form-check-label small" for="ai-pd-on">限制</label>
              </div>
            </div>
            <input id="ai-pd" v-model.number="form.user_per_day" type="number" min="1" max="5000" class="form-control form-control-sm"
              :disabled="!form.user_per_day_on">
          </div>
        </div>
        <div class="mb-3">
          <div class="d-flex flex-wrap align-items-center gap-2 mb-1">
            <label class="form-label small fw-semibold mb-0" for="ai-rules">回答規範</label>
            <span v-if="!form.rulesIsDefault" class="badge text-bg-info">已自訂</span>
            <span class="small text-muted ms-auto">{{ form.rules.length }} / {{ cfg.rules_max }}</span>
            <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="form.rules === cfg.default_rules"
              @click="form.rules = cfg.default_rules">恢復預設</button>
          </div>
          <textarea id="ai-rules" v-model="form.rules" class="form-control form-control-sm ai-rules" rows="12"
            :maxlength="cfg.rules_max" spellcheck="false"></textarea>
        </div>

        <div class="mb-3">
          <div class="small fw-semibold mb-1">網路搜尋</div>
          <div class="row g-2 align-items-end">
            <div class="col-12 col-md-3">
              <label class="form-label small mb-1" for="ai-search-provider">搜尋服務</label>
              <select id="ai-search-provider" v-model="form.search.provider" class="form-select form-select-sm">
                <option value="">不使用</option>
                <option value="tavily">Tavily（每月 1,000 次免費）</option>
                <option value="brave">Brave Search</option>
              </select>
            </div>
            <div class="col-6 col-md-2">
              <label class="form-label small mb-1" for="ai-search-limit">每月上限</label>
              <input id="ai-search-limit" v-model.number="form.search.monthly_limit" type="number" min="1"
                :max="cfg.search.monthly_limit_max" class="form-control form-control-sm" :disabled="!form.search.provider">
            </div>
            <div class="col-12 col-md-4">
              <label class="form-label small mb-1" for="ai-search-key">API key</label>
              <input id="ai-search-key" v-model="form.search.newKey" readonly @focus="unlockInput" type="text" autocomplete="off"
                autocapitalize="off" spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore
                class="form-control form-control-sm secret-input" :disabled="!form.search.provider"
                :placeholder="cfg.search.has_key ? `${cfg.search.masked_key}（留空＝不改）` : '貼上 API key'">
            </div>
            <div class="col-6 col-md-3 small">
              <div :class="searchFull ? 'text-danger' : 'text-muted'">本月 {{ cfg.search.month_usage }} / {{ cfg.search.monthly_limit }} 次</div>
              <div class="progress ai-quota__bar" role="progressbar" :aria-valuenow="cfg.search.month_usage" aria-valuemin="0"
                :aria-valuemax="cfg.search.monthly_limit" aria-label="本月網路搜尋用量">
                <div class="progress-bar" :class="searchFull ? 'bg-danger' : searchPct >= 80 ? 'bg-warning' : 'bg-success'"
                  :style="{ width: `${searchPct}%` }"></div>
              </div>
              <a v-if="form.search.provider" :href="searchKeyUrl" target="_blank" rel="noopener noreferrer" class="d-inline-block mt-1">取得 key</a>
            </div>
          </div>
          <div v-if="cfg.search.provider && cfg.search.has_key" class="d-flex flex-wrap gap-2 mt-2">
            <input v-model="searchQuery" type="text" class="form-control form-control-sm ai-search-q" maxlength="200"
              placeholder="例如：Arrowhead sniper" aria-label="測試搜尋關鍵字" @keydown.enter="testSearch">
            <select v-model="searchScope" class="form-select form-select-sm ai-search-scope" aria-label="搜尋範圍">
              <option value="official">官方</option>
              <option value="forum">論壇／Wiki</option>
              <option value="video">影片</option>
              <option value="all">全部</option>
            </select>
            <button type="button" class="btn btn-sm btn-outline-primary text-nowrap" :disabled="searching || !searchQuery.trim()"
              @click="testSearch"><span v-if="searching" class="spinner-border spinner-border-sm me-1"></span>測試搜尋</button>
          </div>
          <ul v-if="searchResult" class="list-unstyled small mt-2 mb-0 ai-search-results">
            <li v-if="!searchResult.results.length" class="text-muted">沒有結果</li>
            <li v-for="r in searchResult.results" :key="r.url">
              <a :href="r.url" target="_blank" rel="noopener">{{ r.title || r.url }}</a>
              <div class="text-muted">{{ r.snippet }}</div>
            </li>
          </ul>
        </div>

        <SettingsSaveBar :dirty="dirty" :saving="saving" @save="save" @cancel="applyCfg(cfg)"
          :saved-text="cfg.updated_at ? `上次更新：${fmtTime(cfg.updated_at)}（${cfg.updated_by || '—'}）` : ''" />

        <hr>
        <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
          <button type="button" class="btn btn-sm btn-outline-secondary" @click="modelsOpen = !modelsOpen">
            <i class="bi me-1" :class="modelsOpen ? 'bi-chevron-up' : 'bi-chevron-down'"></i>模型清單</button>
          <span class="small text-muted">上次更新：{{ fmtTime(modelsSyncedAt) }}</span>
          <button type="button" class="btn btn-sm btn-primary ms-auto" :disabled="modelsSyncing" @click="syncModels">
            <span v-if="modelsSyncing" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-arrow-repeat me-1"></i>立即更新</button>
        </div>
        <template v-if="modelsOpen">
          <div class="d-flex flex-wrap gap-3 mb-2">
            <SfChoice v-model="modelProvider" label="供應商"
              :options="cfg.providers.map(p => ({ value: p.key, label: p.label, count: models.filter(m => m.provider === p.key && !m.disabled_at).length }))" />
            <SfChoice v-model="modelState" label="狀態" :options="[{ value: 'active', label: '使用中' }, { value: 'disabled', label: '已停用' }]" />
          </div>
          <div class="table-responsive ai-models">
            <table class="table table-sm align-middle mb-0">
              <thead><tr><th>供應商</th><th>模型</th><th>新增日期</th><th>停用日期</th><th>最後編輯日期</th></tr></thead>
              <tbody>
                <tr v-if="!shownModels.length"><td colspan="5" class="text-muted">沒有資料</td></tr>
                <tr v-for="m in shownModels" :key="`${m.provider}:${m.model}`" :class="{ 'text-body-tertiary': m.disabled_at }">
                  <td class="small text-nowrap">{{ providerLabel(m.provider) }}</td>
                  <td><code>{{ m.model }}</code>
                    <span v-if="usedModel(m)" class="badge text-bg-success ms-1">目前設定</span></td>
                  <td class="small text-nowrap">{{ fmtTime(m.created_at) }}</td>
                  <td class="small text-nowrap">{{ m.disabled_at ? fmtTime(m.disabled_at) : '—' }}</td>
                  <td class="small text-nowrap">{{ fmtTime(m.updated_at) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>

        <hr>
        <div class="fw-semibold mb-2">測試</div>
        <div class="d-flex gap-2">
          <input v-model="question" type="text" class="form-control form-control-sm" maxlength="500"
            placeholder="例如：誰有大力神 C2？" aria-label="測試問題" @keydown.enter="test">
          <button type="button" class="btn btn-sm btn-success text-nowrap" :disabled="testing || !question.trim()" @click="test">
            <span v-if="testing" class="spinner-border spinner-border-sm me-1"></span>送出</button>
        </div>
        <div v-if="testResult" class="ai-answer mt-2">
          <div class="small text-muted mb-1">
            {{ (testResult.keys?.length ? testResult.keys : testResult.providers.map(providerLabel)).join(' → ') }} · {{ testResult.ms }} ms
            <template v-if="testResult.tools.length"> · 工具：{{ testResult.tools.map(t => t.name).join('、') }}</template>
          </div>
          <div class="ai-answer__text">{{ testResult.answer }}</div>
        </div>

        <hr>
        <button type="button" class="btn btn-sm btn-outline-secondary" @click="toggleLogs">
          <i class="bi me-1" :class="logsOpen ? 'bi-chevron-up' : 'bi-chevron-down'"></i>最近紀錄</button>
        <div v-if="logsOpen" class="table-responsive mt-2">
          <table class="table table-sm align-middle mb-0">
            <thead><tr><th>時間</th><th>提問者</th><th>問題</th><th>AI</th><th>工具</th><th class="text-end">耗時</th></tr></thead>
            <tbody>
              <tr v-if="!logs.length"><td colspan="6" class="text-muted">還沒有紀錄</td></tr>
              <tr v-for="(l, i) in logs" :key="i" :class="{ 'table-danger': !l.ok }">
                <td class="text-nowrap">{{ fmtTime(l.created_at) }}</td>
                <td class="small">{{ l.asker }}</td>
                <td>{{ l.question }}<div v-if="!l.ok" class="small text-danger">{{ l.error }}</div></td>
                <td class="small text-nowrap">{{ (l.keys?.length ? l.keys : (l.providers || []).map(providerLabel)).join(' → ') }}</td>
                <td class="small">{{ (l.tools || []).map(t => t.name).join('、') }}</td>
                <td class="text-end text-nowrap">{{ l.ms }} ms</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { getJson } from '@/utils/getJson'
import { unlockInput } from '@/utils/secretInput'
import SettingsSaveBar from '@/components/SettingsSaveBar.vue'
import SfChoice from '@/components/SfChoice.vue'
import { toast } from '@/utils/toast'
import { computed, onMounted, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import { dateTime } from '@/utils/format'

const cfg = ref(null)
const form = ref(null)
const loading = ref(true)
const saving = ref(false)
const message = ref('')
const messageType = ref('success')
// 錯誤留在卡片裡（要修的地方）；成功改用全站的 toast（utils/toast.js），不把卡片內容往下推
watch([message, messageType], ([m, t]) => {
  if (m && t !== 'danger') {
    toast(m, t)
    message.value = ''
  }
})
const question = ref('')
const testing = ref(false)
const testResult = ref(null)
const logsOpen = ref(false)
const helpOpen = ref(false)
// 對話記憶：同一個人在同一個頻道閒置多久內再 /ask 會接上前文（後端範圍 5 分鐘～7 天）
const CONV_PRESETS = [[30, '30 分鐘'], [60, '1 小時'], [180, '3 小時'], [360, '6 小時'], [720, '12 小時'],
  [1440, '1 天'], [4320, '3 天'], [10080, '7 天']]
const convOptions = computed(() => {
  const opts = CONV_PRESETS.map(([value, label]) => ({ value, label }))
  const cur = form.value?.conversation_minutes
  if (cur && !opts.some(o => o.value === cur)) opts.push({ value: cur, label: `${cur} 分鐘` })
  return opts
})
const logs = ref([])
// 模型清單（ai_models）
const models = ref([])
const modelsSyncedAt = ref(null)
const modelsOpen = ref(false)
const modelsSyncing = ref(false)
const modelProvider = ref('')
const modelState = ref('active')
const shownModels = computed(() => models.value.filter(m => (!modelProvider.value || m.provider === modelProvider.value)
  && (modelState.value === 'active' ? !m.disabled_at : modelState.value === 'disabled' ? !!m.disabled_at : true)))
// 下拉選項：這家使用中的模型；目前設定的不在清單（停用或手動打的）也列出來，不然選單會變空白
function modelOptions(p) {
  const list = models.value.filter(m => m.provider === p.key && !m.disabled_at)
  if (!list.length) return []
  const opts = list.map(m => ({ value: m.model, label: m.model === p.default_model ? `${m.model}（預設）` : m.model }))
  const cur = (p.model || '').trim()
  if (cur && !list.some(m => m.model === cur)) {
    const gone = models.value.some(m => m.provider === p.key && m.model === cur && m.disabled_at)
    opts.unshift({ value: cur, label: `${cur}（${gone ? '已停用' : '不在清單'}）` })
  }
  return opts
}
const usedModel = m => cfg.value?.providers.some(p => p.key === m.provider && p.model === m.model)

function say(text, type = 'success') {
  message.value = text
  messageType.value = type
}

function applyCfg(data) {
  cfg.value = data
  form.value = {
    enabled: data.enabled,
    user_per_minute: data.user_per_minute,
    user_per_day: data.user_per_day,
    conversation_minutes: data.conversation_minutes || 60,
    concurrency: data.concurrency || 1,
    strategy: data.strategy || 'order',
    user_per_minute_on: data.user_per_minute_on !== false,
    user_per_day_on: data.user_per_day_on !== false,
    rules: data.rules || '',
    rulesIsDefault: !data.rules_custom,
    search: { provider: data.search?.provider || '', newKey: '', monthly_limit: data.search?.monthly_limit || 950 },
    providers: data.providers.map(p => ({ ...p, keys: (p.keys || []).map(k => ({ ...k, uid: k.id, newKey: '', remove: false,
      daily_limit: k.daily_limit ?? '' })) })),
  }
  savedForm.value = formKey(form.value)
}
// 有沒有改過（跟上次載入／儲存時比）：只比會送出的欄位
const savedForm = ref('')
const formKey = f => JSON.stringify(f && {
  enabled: f.enabled, pm: f.user_per_minute, pd: f.user_per_day, pmOn: f.user_per_minute_on, pdOn: f.user_per_day_on, conv: f.conversation_minutes, conc: f.concurrency,
  strategy: f.strategy, rules: f.rules.trim(), sp: f.search.provider, sk: f.search.newKey.trim(), sl: f.search.monthly_limit,
  p: f.providers.map(p => [p.key, p.enabled, !!p.backup_only, (p.model || '').trim(), (p.account_id || '').trim(),
    p.keys.map(k => [k.id, k.owner.trim(), k.newKey.trim(), String(k.daily_limit ?? ''), k.enabled, k.remove])]),
})
const dirty = computed(() => !!form.value && formKey(form.value) !== savedForm.value)
const emit = defineEmits(['dirty'])
watch(dirty, v => emit('dirty', v))
const runtime = key => cfg.value?.runtime?.[key] || { cooldown: 0, today: 0, week: 0, last_error: '', keys: {} }
const keyRt = (key, id) => runtime(key).keys?.[id] || { cooldown: 0, today: 0, week: 0, last_error: '' }
// 剩餘額度（最後一次回應帶的 x-ratelimit-* 標頭）：重置時間過了就標「已重置」，數字只是當時的
const fmtNum = n => (n === null || n === undefined) ? '?' : n >= 100000 ? `${Math.round(n / 1000)}k` : n.toLocaleString('en-US')
const barClass = pct => (pct < 10 ? 'bg-danger' : pct < 50 ? 'bg-warning' : 'bg-success')
function dailyPct(k, key) {
  const limit = +k.daily_limit
  return limit ? Math.max(0, Math.min(100, Math.round((limit - keyRt(key, k.id).today) / limit * 100))) : 0
}
function quotaLines(quota) {
  const now = Date.now()
  const WINDOW = { day: '每天', minute: '每分鐘', hour: '每小時' }
  return [['requests', '請求'], ['tokens', 'token']].filter(([kind]) => quota[kind]).map(([kind, base]) => {
    const q = quota[kind]
    // Cerebras 這類標頭帶時間單位（-day／-minute），標籤寫出來（Z5）
    const label = q.window && WINDOW[q.window] ? `${base}（${WINDOW[q.window]}）` : base
    const reset = q.reset_at ? new Date(q.reset_at).getTime() : null
    const done = reset !== null && reset <= now
    let resetText = ''
    if (!done && reset !== null) {
      const min = Math.ceil((reset - now) / 60000)
      resetText = min >= 60 ? `${Math.floor(min / 60)} 小時 ${min % 60} 分後重置` : `${min} 分後重置`
    }
    // 進度條＝剩下的比例；重置時間過了當成滿的
    const pct = done ? 100 : (q.limit && q.remaining !== null ? Math.max(0, Math.min(100, Math.round(q.remaining / q.limit * 100))) : 0)
    return {
      kind, label, done, reset: resetText, pct, barClass: barClass(pct),
      text: `${fmtNum(q.remaining)}／${fmtNum(q.limit)}`,
      low: !done && q.limit && q.remaining !== null && q.remaining / q.limit < 0.1,
      title: reset !== null ? `重置時間：${dateTime(reset)}` : '',
    }
  })
}
let uidSeq = 0
function addKey(p) {
  p.keys.push({ id: null, uid: `new-${++uidSeq}`, owner: '', newKey: '', daily_limit: '', enabled: true, remove: false })
}
// 還沒存的新 key 直接拿掉；存過的標成刪除（儲存後才真的刪，按「復原」可以反悔）
function removeKey(p, i) {
  const k = p.keys[i]
  if (!k.id) p.keys.splice(i, 1)
  else k.remove = !k.remove
}
function moveKey(p, from, to) {
  p.keys.splice(to, 0, p.keys.splice(from, 1)[0])
}
const providerLabel = key => cfg.value?.providers.find(p => p.key === key)?.label || key

async function load() {
  loading.value = true
  const { body: data } = await getJson(apiFetch, '/data/ai/config')
  loading.value = false
  if (!data?.success) return say(data?.message || '讀取失敗。', 'danger')
  applyCfg(data.data)
}

async function loadModels() {
  const { body: data } = await getJson(apiFetch, '/data/ai/models')
  if (!data?.success) return
  models.value = data.data.rows
  modelsSyncedAt.value = data.data.synced_at
}

async function syncModels() {
  modelsSyncing.value = true
  const { body: data } = await getJson(apiFetch, '/data/ai/models/sync', { method: 'POST' })
  modelsSyncing.value = false
  if (!data?.success) return say(data?.message || '更新失敗。', 'danger')
  await loadModels()
  refreshRuntime()
  const d = data.data
  const errs = d.errors?.length ? `；${d.errors.join('；')}` : ''
  toast(`模型清單已更新：共 ${d.seen} 個，新增／恢復 ${d.written}、停用 ${d.retired}${errs}`, errs ? 'warning' : 'success')
}

// 測試完只更新各供應商的狀態（冷卻、今天次數），不要蓋掉還沒儲存的表單
async function refreshRuntime() {
  const { body: data } = await getJson(apiFetch, '/data/ai/config')
  if (!data?.success || !cfg.value) return
  // 模型清單更新後「已停用」可能變了：只同步這個旗標，不動表單其他欄位
  const disabled = Object.fromEntries(data.data.providers.map(p => [p.key, p.model_disabled]))
  cfg.value = { ...cfg.value, runtime: data.data.runtime,
    providers: cfg.value.providers.map(p => ({ ...p, model_disabled: disabled[p.key] })) }
  for (const p of form.value?.providers || []) p.model_disabled = disabled[p.key]
}

function move(from, to) {
  const list = form.value.providers
  list.splice(to, 0, list.splice(from, 1)[0])
}

async function save() {
  saving.value = true
  message.value = ''
  const f = form.value
  const providers = {}
  for (const p of f.providers) {
    providers[p.key] = {
      enabled: p.enabled, backup_only: !!p.backup_only, model: (p.model || '').trim(),
      ...(p.needs_account ? { account_id: (p.account_id || '').trim() } : {}),
      // 整份清單：有 id＝改原本那把（沒填 key＝不動）、沒 id＝新增、標了刪除的不送＝刪掉
      keys: p.keys.filter(k => !k.remove && (k.id || k.newKey.trim())).map(k => ({
        ...(k.id ? { id: k.id } : {}), owner: k.owner.trim(), enabled: k.enabled,
        daily_limit: k.daily_limit === '' || k.daily_limit === null ? '' : Number(k.daily_limit),
        ...(k.newKey.trim() ? { api_key: k.newKey.trim() } : {}),
      })),
    }
  }
  const { body: data } = await getJson(apiFetch, '/data/ai/config', {
    method: 'PUT',
    body: JSON.stringify({ enabled: f.enabled, order: f.providers.map(p => p.key), user_per_minute: f.user_per_minute,
      user_per_day: f.user_per_day, user_per_minute_on: f.user_per_minute_on, user_per_day_on: f.user_per_day_on,
      conversation_minutes: f.conversation_minutes, concurrency: f.concurrency, strategy: f.strategy, providers,
      rules: f.rules.trim() === cfg.value.default_rules.trim() ? '' : f.rules,
      search: { provider: f.search.provider, monthly_limit: f.search.monthly_limit, ...(f.search.newKey.trim() ? { api_key: f.search.newKey.trim() } : {}) } }),
  })
  saving.value = false
  if (!data?.success) return say(data?.message || '儲存失敗。', 'danger')
  applyCfg(data.data)
  say('已儲存。')
}

async function test() {
  if (!question.value.trim() || testing.value) return
  testing.value = true
  testResult.value = null
  message.value = ''
  const { body: data } = await getJson(apiFetch, '/data/ai/test', { method: 'POST', body: JSON.stringify({ question: question.value }) })
  testing.value = false
  if (!data?.success) return say(data?.message || '測試失敗。', 'danger')
  testResult.value = data.data
  refreshRuntime()
  if (logsOpen.value) loadLogs()
}

const searchQuery = ref('')
const searchScope = ref('official')
const searching = ref(false)
const searchResult = ref(null)
const searchPct = computed(() => {
  const s = cfg.value?.search
  return s?.monthly_limit ? Math.min(100, Math.round((s.month_usage / s.monthly_limit) * 100)) : 0
})
const searchFull = computed(() => !!cfg.value?.search && cfg.value.search.month_usage >= cfg.value.search.monthly_limit)
const searchKeyUrl = computed(() => form.value?.search.provider === 'brave'
  ? 'https://brave.com/search/api/' : 'https://app.tavily.com/')

async function testSearch() {
  if (!searchQuery.value.trim() || searching.value) return
  searching.value = true
  searchResult.value = null
  const { body: data } = await getJson(apiFetch, '/data/ai/search-test', { method: 'POST',
    body: JSON.stringify({ query: searchQuery.value, scope: searchScope.value }) })
  searching.value = false
  if (!data?.success) return toast(data?.message || '搜尋失敗。', 'danger')
  searchResult.value = data.data
  // 只更新本月用量，不動還沒儲存的表單
  const r2 = await apiFetch('/data/ai/config')
  const d2 = r2 ? await r2.json().catch(() => null) : null
  if (d2?.success && cfg.value) cfg.value.search = d2.data.search
}

async function loadLogs() {
  const { body: data } = await getJson(apiFetch, '/data/ai/logs?limit=30')
  logs.value = data?.success ? data.data : []
}
function toggleLogs() {
  logsOpen.value = !logsOpen.value
  if (logsOpen.value) loadLogs()
}

/** 後端的時間是 UTC：ISO 沒帶時區時補 Z */
const fmtTime = v => dateTime(v, { empty: '—', utc: true })

onMounted(() => { load(); loadModels() })
</script>

<style scoped>
.ai-provider { border: 1px solid var(--bs-border-color); border-radius: .5rem; padding: .75rem; }
.ai-answer { border: 1px solid var(--bs-border-color); border-radius: .5rem; padding: .75rem; }
.ai-answer__text { white-space: pre-wrap; }
.ai-models { max-height: 24rem; overflow-y: auto; }
.ai-keys th { font-size: var(--sf-fs-xs); font-weight: 600; color: var(--bs-secondary-color); white-space: nowrap; }
.ai-keys td { min-width: 0; }
.ai-keys td:nth-child(2) { min-width: 7rem; }
.ai-keys td:nth-child(3) { min-width: 11rem; }
.ai-keys__limit { width: 6rem; }
.ai-keys__err td { border-top: 0; }
.ai-keys__at { font-size: var(--sf-fs-xs); }
.ai-quota { min-width: 12rem; }
.ai-help { border: 1px solid var(--bs-border-color); border-radius: .5rem; padding: .75rem 1rem; font-size: var(--sf-fs-sm); }
.ai-help__step + .ai-help__step { margin-top: .75rem; padding-top: .75rem; border-top: 1px dashed var(--bs-border-color); }
.ai-help ol, .ai-help ul { padding-left: 1.25rem; }
.ai-help__code { background: var(--bs-tertiary-bg); border-radius: .375rem; padding: .5rem .75rem; font-size: var(--sf-fs-xs);
  white-space: pre-wrap; word-break: break-all; }
.ai-rules { font-size: var(--sf-fs-sm); line-height: 1.5; }
.ai-search-q { flex: 1 1 14rem; }
.ai-search-scope { width: auto; }
.ai-search-results li + li { margin-top: .5rem; }
.ai-quota__line + .ai-quota__line { margin-top: .3rem; }
.ai-quota__bar { height: .35rem; margin-top: .15rem; }
.ai-key--removed td { text-decoration: line-through; opacity: .55; }
.ai-key--removed td:last-child { text-decoration: none; opacity: 1; }
</style>
