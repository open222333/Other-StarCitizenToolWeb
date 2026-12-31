<!--
  後台「資料同步排程」頁。

  每個資料庫（翻譯、物品、載具、商品、藍圖、勢力、任務、礦物、地點、UEX 價格）是一個
  同步項目，各自有 cron（畫面上用 CronEditor 以頻率／時間／星期設定）、啟用狀態與上次結果（後端 src/models/sync_schedule.py 的
  SyncJobs，API 在 app/item/view.py 的 /item/sync-jobs）。這頁可以個別改時間、
  個別手動同步，也可以全部一起同步。UEX 那一列另外可以直接設定 API token（只有 admin，
  /item/sync-uex-token，後端只回末 4 碼）。

  「上游 API」區塊列出各來源的次數限制、上次同步實際打了幾次（含 429 次數），
  展開可看各項目打的端點（後端 src/scdata.py 的 UPSTREAM_PROVIDERS／job_upstreams）。

  不同項目可以同時同步（每一項各自一個 Celery 任務、各自一把鎖；同時跑幾個看
  worker 的 concurrency，超過的會排隊）。上方「進行中」區塊即時顯示正在跑與排隊中
  的項目、目前階段與進度，每 3 秒更新一次，可以按「終止」（正在跑的跑到下一個進度點停下，排隊中的直接取消）；「正在跑」以該項的鎖為準（後端 running
  欄位），worker 被砍掉也不會一直顯示。
-->
<template>
  <div>
    <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
      <h5 class="mb-0 fw-bold"><i class="bi bi-arrow-repeat me-2 text-primary"></i>資料同步排程</h5>
      <button v-if="canSync" class="btn btn-sm btn-primary" :disabled="!idleJobs.length || triggering"
        @click="trigger(null)">
        <i class="bi bi-arrow-repeat me-1"></i>全部立即同步
      </button>
    </div>

    <Transition name="alert-slide">
    </Transition>

    <!-- 進行中（即時） -->
    <div class="card border-0 shadow-sm mb-3">
      <div class="card-body p-3">
        <div class="d-flex align-items-center gap-2 mb-2">
          <h6 class="fw-semibold mb-0">進行中</h6>
          <span v-if="activeJobs.length" class="badge bg-primary">{{ runningJobs.length }} 個執行中</span>
          <span v-if="queuedJobs.length" class="badge bg-warning text-dark">{{ queuedJobs.length }} 個排隊中</span>
          <span class="ms-auto small text-muted live-dot" :class="{ 'live-dot--on': !loadFailed }">
            {{ lastUpdatedLabel }}
          </span>
        </div>
        <div v-if="!activeJobs.length" class="small text-muted">目前沒有進行中的同步</div>
        <div v-else class="row g-2">
          <div v-for="job in activeJobs" :key="job.key" class="col-12 col-md-6 col-xl-4">
            <div class="live-job" :class="job.running ? 'live-job--running' : 'live-job--queued'">
              <div class="d-flex align-items-center gap-2">
                <span v-if="job.running" class="spinner-border spinner-border-sm text-primary"></span>
                <i v-else class="bi bi-hourglass-split text-warning"></i>
                <span class="fw-semibold">{{ job.label }}</span>
                <span class="small text-muted ms-auto text-nowrap">
                  {{ job.running ? `已執行 ${elapsed(job.running_since)}` : `排隊 ${elapsed(job.queued_at)}` }}
                </span>
                <button v-if="canSync" type="button" class="btn btn-sm btn-outline-danger py-0"
                  :disabled="job.cancel_requested || cancelling[job.key]" :aria-label="`終止 ${job.label} 同步`" @click="cancel(job)">
                  {{ job.cancel_requested ? '終止中…' : '終止' }}
                </button>
              </div>
              <template v-if="job.running">
                <div class="small mt-1">{{ job.progress?.phase || '準備中' }}</div>
                <div v-if="progressPct(job) !== null" class="progress mt-1" role="progressbar"
                  :aria-valuenow="progressPct(job)" aria-valuemin="0" aria-valuemax="100" style="height: 6px">
                  <div class="progress-bar" :style="{ width: `${progressPct(job)}%` }"></div>
                </div>
                <div v-if="job.progress?.seen !== undefined" class="small text-muted mt-1">
                  已處理 {{ fmtInt(job.progress.seen) }}<span v-if="job.progress.total"> / 約 {{ fmtInt(job.progress.total) }}</span>
                </div>
              </template>
              <div v-else class="small text-muted mt-1">等待 worker 接手</div>
              <div class="small text-muted mt-1">{{ triggeredByLabel(job) }}</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 上游 API：各來源的次數限制、上次用量與各項目打的端點（後端 src/scdata.py 的 UPSTREAM_PROVIDERS／job_upstreams） -->
    <div v-if="providers.length" class="card border-0 shadow-sm mb-3">
      <div class="card-body p-0">
        <div class="px-3 pt-3 pb-2"><h6 class="fw-semibold mb-0">上游 API</h6></div>
        <div style="overflow-x:auto">
          <table class="table align-middle mb-0 small">
            <thead class="table-light">
              <tr>
                <th class="ps-3">來源</th>
                <th>網址</th>
                <th>驗證</th>
                <th>資料版本</th>
                <th>次數限制</th>
                <th class="text-end">上次用量</th>
                <th class="pe-3 text-end">端點</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="p in providers" :key="p.key">
                <tr>
                  <td class="ps-3 fw-semibold text-nowrap">
                    {{ p.name }}
                    <a v-if="p.url" :href="p.url" target="_blank" rel="noopener" class="ms-1" :aria-label="`${p.name} 網站`">
                      <i class="bi bi-box-arrow-up-right"></i>
                    </a>
                  </td>
                  <td class="font-monospace text-nowrap">{{ p.base }}</td>
                  <td class="text-nowrap">{{ p.auth }}</td>
                  <!-- 資料版本：遊戲目前版本（CargoDeck）、Wiki 主檔、解包資料；比遊戲 LIVE 舊的標「落後」 -->
                  <td class="text-nowrap">
                    <template v-if="p.data_version">
                      <span class="font-monospace">{{ p.data_version.text }}</span>
                      <span v-if="p.data_version.live" class="badge bg-primary ms-1">基準</span>
                      <span v-else-if="p.data_version.outdated" class="badge bg-warning text-dark ms-1">落後</span>
                      <span v-else-if="p.data_version.patch" class="badge bg-success ms-1">最新</span>
                      <div class="text-muted">{{ p.data_version.note }}</div>
                    </template>
                    <span v-else class="text-muted">—</span>
                  </td>
                  <td>
                    <span class="badge me-1" :class="LIMIT_LEVELS[p.limit_level]?.cls || 'bg-secondary'">
                      {{ LIMIT_LEVELS[p.limit_level]?.label || p.limit_level }}
                    </span>
                    <span>{{ p.limit }}</span>
                  </td>
                  <td class="text-end text-nowrap">
                    <template v-if="providerUsage[p.key]">
                      {{ fmtInt(providerUsage[p.key].requests) }} 次
                      <span v-if="providerUsage[p.key].rate_limited" class="badge bg-danger ms-1">
                        429 ×{{ providerUsage[p.key].rate_limited }}
                      </span>
                    </template>
                    <span v-else class="text-muted">—</span>
                  </td>
                  <td class="pe-3 text-end text-nowrap">
                    <button class="btn btn-sm btn-outline-info text-nowrap" :aria-expanded="openProviders[p.key] ? 'true' : 'false'"
                      @click="openProviders[p.key] = !openProviders[p.key]">
                      <i class="bi me-1" :class="openProviders[p.key] ? 'bi-chevron-up' : 'bi-chevron-down'"></i>{{ endpointsOf(p.key).length }}
                    </button>
                  </td>
                </tr>
                <tr v-if="openProviders[p.key]">
                  <td colspan="7" class="ps-3 pe-3 bg-body-tertiary">
                    <div v-for="(e, i) in endpointsOf(p.key)" :key="i" class="d-flex flex-wrap gap-2 endpoint-row">
                      <span class="fw-semibold endpoint-job">{{ e.label }}</span>
                      <span class="font-monospace text-break">{{ shortUrl(e.url, p.base) }}</span>
                      <span v-if="e.note" class="text-muted">{{ e.note }}</span>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 解包資料來源（官方 scunpacked-data 或同格式鏡像，components/ScunpackedSourceCard.vue；src/scunpacked_source.py） -->
    <!-- 放在上游 API 表正下方：表上的「資料版本」欄跟這裡的各鏡像版本可以直接比；重新檢查後表格跟著更新 -->
    <ScunpackedSourceCard :can-write="canSync" @changed="fetchJobs" />

    <div class="card border-0 shadow-sm mb-3">
      <div class="card-body p-0">
        <!-- 改了好幾項時一次存（PUT /item/sync-jobs，全部驗證通過才寫入）；各列的「儲存」照舊可以單獨存 -->
        <div v-if="canSync && dirtyJobs.length" class="d-flex flex-wrap align-items-center gap-2 px-3 py-2 border-bottom sync-dirty-bar">
          <span class="small fw-semibold">已修改 {{ dirtyJobs.length }} 項</span>
          <button type="button" class="btn btn-sm btn-primary" :disabled="savingAll" @click="saveAll">
            <span v-if="savingAll" class="spinner-border spinner-border-sm me-1"></span>全部儲存</button>
          <button type="button" class="btn btn-sm btn-secondary" :disabled="savingAll" @click="resetAll">全部取消</button>
        </div>
        <div style="overflow-x:auto">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr>
                <SortTh :sort="jobSort" field="label" class="ps-3">項目</SortTh>
                <SortTh :sort="jobSort" field="count" class="text-end">筆數</SortTh>
                <th>排程（{{ timezone }}）</th>
                <SortTh :sort="jobSort" field="enabled">啟用</SortTh>
                <SortTh :sort="jobSort" field="next_run">下次執行</SortTh>
                <SortTh :sort="jobSort" field="last_finished_at">上次執行</SortTh>
                <th class="pe-3 text-end">操作</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="7" :loading="loading && !jobs.length"
                :error="loadFailed && !jobs.length ? '讀取同步排程失敗。' : ''" @retry="fetchJobs">
              <tr v-for="job in jobSort.sorted.value" :key="job.key" :class="{ 'table-primary': job.running }">
                <td class="ps-3 fw-semibold text-nowrap">
                  {{ job.label }}
                  <span v-if="job.running" class="badge bg-primary ms-1">同步中</span>
                  <span v-else-if="job.queued" class="badge bg-warning text-dark ms-1">排隊中</span>
                  <div class="text-muted font-monospace fw-normal job-key">{{ job.key }}</div>
                  <div v-if="jobProviders(job).length" class="fw-normal d-flex flex-wrap gap-1 mt-1">
                    <span v-for="p in jobProviders(job)" :key="p.key" class="badge border"
                      :class="LIMIT_LEVELS[p.limit_level]?.soft || 'text-bg-light'" :title="p.limit">{{ p.short || p.name }}</span>
                  </div>
                  <!-- UEX 需要 token：admin 才看得到設定狀態（只顯示末 4 碼） -->
                  <div v-if="job.key === 'uex' && isAdmin && uexStatus" class="fw-normal mt-1">
                    <span v-if="uexStatus.configured" class="badge bg-success-subtle text-success-emphasis">
                      token {{ uexStatus.masked }}{{ uexStatus.source === 'env' ? '（環境變數）' : '' }}
                    </span>
                    <span v-else class="badge bg-warning-subtle text-warning-emphasis">未設定 token</span>
                  </div>
                </td>
                <td class="text-end">{{ fmtInt(job.count) }}</td>
                <td>
                  <!-- 易讀的排程設定（頻率＋時間＋星期／日期），存的仍是 cron（components/CronEditor.vue） -->
                  <CronEditor v-model="drafts[job.key].cron" :disabled="!canSync" :invalid="!!errors[job.key]"
                    :label="job.label" />
                  <div v-if="errors[job.key]" class="invalid-feedback d-block">{{ errors[job.key] }}</div>
                </td>
                <td>
                  <div class="form-check form-switch mb-0">
                    <input :id="`job-enabled-${job.key}`" v-model="drafts[job.key].enabled" class="form-check-input"
                      type="checkbox" role="switch" :disabled="!canSync" :aria-label="`${job.label} 啟用排程`">
                  </div>
                </td>
                <td class="text-nowrap">
                  <span v-if="!job.enabled" class="text-muted">已停用</span>
                  <span v-else>{{ fmtTime(job.next_run) }}</span>
                </td>
                <td>
                  <!-- 需要先設定的項目（UEX token、雲端備份帳號）：沒設定就顯示原因，不顯示上次結果，免得看起來像成功 -->
                  <div v-if="job.setup_missing" class="mb-1">
                    <span class="badge bg-warning text-dark me-1">{{ job.setup_missing.label }}</span>
                    <span class="text-muted">{{ job.setup_missing.message }}</span>
                  </div>
                  <template v-if="job.last_finished_at">
                    <span class="badge me-1" :class="resultClass(job)">{{ resultLabel(job) }}</span>
                    <span class="text-nowrap">{{ fmtTime(job.last_finished_at) }}</span>
                    <span class="text-muted"> · {{ fmtDuration(job.last_duration_s) }}</span>
                    <span v-if="statsLabel(job)" class="text-muted"> · {{ statsLabel(job) }}</span>
                    <span v-if="requestsLabel(job)" class="text-muted"> · {{ requestsLabel(job) }}</span>
                    <span v-if="rateLimited(job)" class="badge bg-danger ms-1">429 ×{{ rateLimited(job) }}</span>
                    <div v-if="job.last_error" class="last-error" :class="job.last_cancelled ? 'text-muted' : 'text-danger'" :title="job.last_error">{{ job.last_error }}</div>
                  </template>
                  <span v-else-if="!job.setup_missing" class="text-muted">尚未執行</span>
                </td>
                <td class="pe-3 text-end text-nowrap">
                  <template v-if="canSync">
                    <button v-if="isDirty(job)" class="btn btn-sm btn-outline-primary me-1"
                      :disabled="saving[job.key]" @click="save(job)">
                      <span v-if="saving[job.key]" class="spinner-border spinner-border-sm me-1"></span>儲存
                    </button>
                    <button v-if="job.key === 'uex' && isAdmin" class="btn btn-sm btn-outline-primary me-1"
                      :aria-expanded="uexEditing ? 'true' : 'false'" @click="toggleUexEdit">
                      <i class="bi bi-key me-1"></i>設定 token
                    </button>
                    <button v-if="job.running || job.queued" class="btn btn-sm btn-outline-danger"
                      :disabled="job.cancel_requested || cancelling[job.key]" @click="cancel(job)">
                      <i class="bi bi-stop-circle me-1"></i>{{ job.cancel_requested ? '終止中…' : '終止' }}
                    </button>
                    <button v-else class="btn btn-sm btn-outline-secondary" :disabled="triggering"
                      @click="trigger([job.key])">
                      <i class="bi bi-arrow-repeat me-1"></i>立即同步
                    </button>
                  </template>
                </td>
              </tr>
              <tr v-for="job in uexEditRows" :key="`${job.key}-token`">
                <td colspan="7" class="ps-3 pe-3">
                  <form class="d-flex flex-wrap align-items-center gap-2" @submit.prevent="saveUexToken(uexDraft)">
                    <label class="fw-semibold mb-0" for="uex-token-input">UEX API token</label>
                    <input id="uex-token-input" v-model="uexDraft" readonly @focus="unlockInput" type="text" class="form-control form-control-sm uex-token-input secret-input"
                      autocomplete="off" autocapitalize="off" spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore maxlength="500" :placeholder="uexStatus?.configured ? `目前 ${uexStatus.masked}，填新的會取代` : 'abcd1234'">
                    <button type="submit" class="btn btn-sm btn-primary" :disabled="uexSaving || !uexDraft.trim()">
                      <span v-if="uexSaving" class="spinner-border spinner-border-sm me-1"></span>儲存
                    </button>
                    <button v-if="uexStatus?.source === 'admin'" type="button" class="btn btn-sm btn-outline-danger"
                      :disabled="uexSaving" @click="saveUexToken('')">清除</button>
                    <button type="button" class="btn btn-sm btn-outline-secondary" @click="uexEditing = false">取消</button>
                    <a class="small ms-auto" href="https://uexcorp.space/api/apps" target="_blank" rel="noopener">取得 token</a>
                  </form>
                  <div v-if="uexError" class="text-danger mt-1">{{ uexError }}</div>
                </td>
              </tr>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 來源優先順序（多來源合併，components/SourcePriorityCard.vue；src/source_merge.py） -->
    <SourcePriorityCard :can-write="canSync" />

    <!-- 對接來源檢查（每次同步比對上游欄位，components/SourceWatchCard.vue；src/source_watch.py） -->
    <SourceWatchCard :refresh-key="sourceWatchKey" />

    <!-- UEX 對應檢查（UEX 同步後找出價格不見、對錯的，components/UexCheckCard.vue；src/uex_check.py） -->
    <UexCheckCard :refresh-key="uexCheckKey" />

    <!-- 同步紀錄（可篩選結果／項目、分頁；後端 /item/sync-runs 的 ok／job／offset） -->
    <div class="d-flex align-items-center justify-content-between mb-2">
      <h6 class="fw-semibold mb-0">同步紀錄</h6>
      <button class="btn btn-sm btn-link p-0" :disabled="runsLoading" @click="fetchSyncRuns(runOffset)">
        <span v-if="runsLoading" class="spinner-border spinner-border-sm me-1"></span>
        <i v-else class="bi bi-arrow-clockwise me-1"></i>重新整理
      </button>
    </div>
    <AdminSearchCard :active="runFiltersActive" @clear="clearRunFilters">
      <AdminSearchField label="項目" for-id="sync-run-job">
        <MultiSelectFilter id="sync-run-job" v-model="runJobFilter" label="項目" :options="runJobOptions" block searchable placeholder="全部" />
      </AdminSearchField>
      <AdminSearchField label="結果" for-id="sync-run-ok">
        <SfChoice id="sync-run-ok" v-model="runOkFilter" :options="[{ value: '1', label: '成功' }, { value: '0', label: '失敗' }]" label="結果" />
      </AdminSearchField>
    </AdminSearchCard>
    <div class="card border-0 shadow-sm">
      <div class="card-body p-0">
        <div style="overflow-x:auto">
          <table class="table table-sm table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr>
                <SortTh :sort="runSort" field="started_at" class="ps-3">開始時間</SortTh>
                <SortTh :sort="runSort" field="duration_s">耗時</SortTh>
                <SortTh :sort="runSort" field="jobs">項目</SortTh>
                <SortTh :sort="runSort" field="ok">結果</SortTh>
                <SortTh :sort="runSort" field="note">備註</SortTh>
                <th class="pe-3 text-end">詳細</th>
              </tr>
            </thead>
            <tbody>
              <SfStateRow :colspan="6" :loading="runsLoading && !syncRuns.length" :error="syncRuns.length ? '' : runsError"
                :empty="!syncRuns.length" :empty-text="runFiltersActive ? '查無符合條件的同步紀錄' : '還沒有任何同步紀錄'" @retry="fetchSyncRuns(runOffset)">
                <template v-for="run in runSort.sorted.value" :key="run._id">
                  <tr>
                    <td class="text-nowrap ps-3">{{ fmtTime(run.started_at) }}</td>
                    <td class="text-nowrap">{{ fmtDuration(run.duration_s) }}</td>
                    <td>{{ runJobsLabel(run) }}</td>
                    <td>
                      <span class="badge" :class="run.ok ? 'bg-success' : 'bg-danger'">{{ run.ok ? '成功' : '失敗' }}</span>
                    </td>
                    <td class="text-muted">{{ errorSummary(run) }}</td>
                    <td class="pe-3 text-end">
                      <button type="button" class="btn btn-sm btn-outline-secondary text-nowrap"
                        :aria-expanded="openRunId === String(run._id) ? 'true' : 'false'"
                        :aria-controls="`sync-run-detail-${run._id}`"
                        :aria-label="`${fmtTime(run.started_at)} 的同步明細`" @click="toggleRunDetail(run)">
                        <i class="bi" :class="openRunId === String(run._id) ? 'bi-chevron-up' : 'bi-chevron-down'" aria-hidden="true"></i>
                      </button>
                    </td>
                  </tr>
                  <tr v-if="openRunId === String(run._id)" :id="`sync-run-detail-${run._id}`">
                    <td colspan="6" class="ps-3 pe-3 py-3 bg-body-tertiary">
                      <div v-if="runDetail.loading" class="text-muted" role="status">
                        <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>載入中…
                      </div>
                      <div v-else-if="runDetail.error" role="alert">
                        <span class="text-warning"><i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>{{ runDetail.error }}</span>
                        <button type="button" class="btn btn-sm btn-link p-0 ms-1" @click="loadRunDetail(String(run._id))">重試</button>
                      </div>
                      <template v-else-if="runDetail.data">
                        <table v-if="runDetail.data.stats?.length" class="table table-sm mb-2 run-stats">
                          <thead>
                            <tr>
                              <th>資源</th>
                              <th class="text-end">讀到</th>
                              <th class="text-end">寫入</th>
                              <th class="text-end">跳過</th>
                              <th class="text-end">下架</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="(st, i) in runDetail.data.stats" :key="i">
                              <td><code>{{ st.resource || st.collection || '—' }}</code></td>
                              <td class="text-end">{{ fmtInt(st.seen) }}</td>
                              <td class="text-end">{{ fmtInt(st.written) }}</td>
                              <td class="text-end">{{ fmtInt(st.skipped) }}</td>
                              <td class="text-end">{{ fmtInt(st.retired) }}</td>
                            </tr>
                          </tbody>
                        </table>
                        <div v-else class="text-muted mb-2">沒有逐資源明細</div>
                        <div v-if="runDetail.data.busy_jobs?.length" class="mb-1">
                          <span class="fw-semibold me-1">已在同步中、未執行：</span>{{ runDetail.data.busy_jobs.map(labelOf).join('、') }}
                        </div>
                        <div v-if="runDetail.data.skipped_jobs?.length" class="mb-1">
                          <span class="fw-semibold me-1">略過：</span>{{ runDetail.data.skipped_jobs.map(labelOf).join('、') }}
                        </div>
                        <div v-if="runDetail.data.errors?.length">
                          <div class="fw-semibold text-danger mb-1">錯誤（{{ runDetail.data.errors.length }}）</div>
                          <ul class="mb-0 ps-3 run-errors">
                            <li v-for="(e, i) in runDetail.data.errors" :key="i">{{ e }}</li>
                          </ul>
                        </div>
                      </template>
                    </td>
                  </tr>
                </template>
              </SfStateRow>
            </tbody>
          </table>
        </div>
      </div>
    </div>
    <SfPager class="mt-2" :total="runTotal" :offset="runOffset" :limit="RUNS_LIMIT" :loading="runsLoading"
      :count="syncRuns.length" :has-more="syncRuns.length >= RUNS_LIMIT" admin @page="fetchSyncRuns" />
    <ConfirmModal ref="confirmRef" />
  </div>
</template>

<script setup>
import { dateTime } from '@/utils/format'
import { unlockInput } from '@/utils/secretInput'
import { toast } from '@/utils/toast'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { itemApi } from '@/api'
import CronEditor from '@/components/CronEditor.vue'
import SourcePriorityCard from '@/components/SourcePriorityCard.vue'
import SourceWatchCard from '@/components/SourceWatchCard.vue'
import UexCheckCard from '@/components/UexCheckCard.vue'
import ScunpackedSourceCard from '@/components/ScunpackedSourceCard.vue'
import ConfirmModal from '@/components/ConfirmModal.vue'
import SortTh from '@/components/SortTh.vue'
import SfStateRow from '@/components/SfStateRow.vue'
import SfPager from '@/components/SfPager.vue'
import SfChoice from '@/components/SfChoice.vue'
import MultiSelectFilter from '@/components/MultiSelectFilter.vue'
import AdminSearchCard from '@/components/AdminSearchCard.vue'
import AdminSearchField from '@/components/AdminSearchField.vue'
import { useTableSort } from '@/composables/useTableSort'

const auth = useAuthStore()
// 改排程、立即同步只給 admin / operator，其餘角色唯讀
const canSync = computed(() => auth.role === 'admin' || auth.role === 'operator')

// 舊版同步紀錄沒有 jobs 欄位，用這張表把 resources／with_* 翻成項目名稱
const LEGACY_LABELS = {
  translations: '翻譯', items: '物品', vehicles: '載具', commodities: '商品', blueprints: '藍圖',
  factions: '勢力', missions: '任務', mining: '礦物', locations: '地點', uex: 'UEX 價格', uex_refinery: 'UEX 精煉',
}

const jobs = ref([])
// 任何一項同步完就重新讀對接來源檢查
const sourceWatchKey = computed(() => jobs.value.map(j => j.last_finished_at || '').sort().pop() || '')
// UEX 同步完就重新讀 UEX 對應檢查
const uexCheckKey = computed(() => String(jobs.value.find(j => j.key === 'uex')?.last_finished_at || ''))
const jobSort = useTableSort(jobs, { accessors: {
  enabled: j => !!j.enabled, next_run: j => (j.enabled && j.next_run ? new Date(j.next_run).getTime() : null),
  last_finished_at: j => (j.last_finished_at ? new Date(j.last_finished_at).getTime() : null),
} })
const timezone = ref('Asia/Taipei')

// ── 上游 API（次數限制、上次用量、各項目打的端點）──
const providers = ref([])
const openProviders = reactive({})
const LIMIT_LEVELS = {
  hard: { label: '有配額', cls: 'bg-danger', soft: 'bg-danger-subtle text-danger-emphasis' },
  soft: { label: '會限流', cls: 'bg-warning text-dark', soft: 'bg-warning-subtle text-warning-emphasis' },
  none: { label: '未限流', cls: 'bg-success', soft: 'bg-success-subtle text-success-emphasis' },
}
const providerByKey = computed(() => Object.fromEntries(providers.value.map(p => [p.key, p])))
// 各上游「每一項上次同步」的請求數加總
const providerUsage = computed(() => {
  const out = {}
  for (const job of jobs.value) {
    for (const [key, r] of Object.entries(job.last_requests || {})) {
      const u = out[key] || (out[key] = { requests: 0, rate_limited: 0 })
      u.requests += r.requests || 0
      u.rate_limited += r.rate_limited || 0
    }
  }
  return out
})
function endpointsOf(providerKey) {
  return jobs.value.flatMap(job => (job.upstreams || [])
    .filter(u => u.provider === providerKey)
    .map(u => ({ ...u, label: job.label })))
}
function jobProviders(job) {
  const keys = [...new Set((job.upstreams || []).map(u => u.provider))]
  return keys.map(k => providerByKey.value[k] || { key: k, name: k })
}
function shortUrl(url, base) {
  return base && url.startsWith(base) ? url.slice(base.length) || '/' : url
}
function requestsLabel(job) {
  const total = Object.values(job.last_requests || {}).reduce((n, r) => n + (r.requests || 0), 0)
  return total ? `請求 ${fmtInt(total)} 次` : ''
}
function rateLimited(job) {
  return Object.values(job.last_requests || {}).reduce((n, r) => n + (r.rate_limited || 0), 0)
}
const loading = ref(false)
const loadFailed = ref(false)
const drafts = reactive({})
const errors = reactive({})
const saving = reactive({})
const triggering = ref(false)
let pollTimer = null
let tickTimer = null
let wasActive = false
// 伺服器時間 − 本機時間（毫秒），「已執行多久」用伺服器時間算
let clockOffset = 0
const now = ref(Date.now())
const lastFetchedAt = ref(0)

// 有東西在跑時 3 秒更新一次；閒置時 15 秒（排程到期會自己開始，也要看得到）
const POLL_ACTIVE_MS = 3000
const POLL_IDLE_MS = 15000

const labelOf = key => jobs.value.find(j => j.key === key)?.label || LEGACY_LABELS[key] || key

const runningJobs = computed(() => jobs.value.filter(j => j.running))
const queuedJobs = computed(() => jobs.value.filter(j => !j.running && j.queued))
const activeJobs = computed(() => [...runningJobs.value, ...queuedJobs.value])
const idleJobs = computed(() => jobs.value.filter(j => !j.running && !j.queued))

const lastUpdatedLabel = computed(() => {
  if (!lastFetchedAt.value) return ''
  const s = Math.max(0, Math.round((now.value - lastFetchedAt.value) / 1000))
  return s < 2 ? '即時' : `${s} 秒前更新`
})

function elapsed(iso) {
  if (!iso) return '—'
  const t = new Date(iso).getTime()
  if (isNaN(t)) return '—'
  const s = Math.max(0, Math.round((now.value + clockOffset - t) / 1000))
  if (s < 60) return `${s} 秒`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} 分 ${s % 60} 秒`
  return `${Math.floor(m / 60)} 小時 ${m % 60} 分`
}

function progressPct(job) {
  const p = job.progress || {}
  if (!p.total || p.seen === undefined) return null
  return Math.min(100, Math.round((p.seen / p.total) * 100))
}

function triggeredByLabel(job) {
  const by = job.queued_by
  if (!by) return ''
  return by === 'schedule' ? '排程觸發' : `${by} 手動觸發`
}

function flash(text, type = 'success') {
  toast(text, type)
}

function syncDraft(job, force = false) {
  if (!drafts[job.key] || force) drafts[job.key] = { cron: job.cron || '', enabled: !!job.enabled }
}

function isDirty(job) {
  const d = drafts[job.key]
  return !!d && (d.cron.trim() !== (job.cron || '') || d.enabled !== !!job.enabled)
}

async function fetchJobs() {
  loading.value = true
  try {
    const res = await itemApi.syncJobs()
    const body = res?.ok ? await res.json().catch(() => null) : null
    if (!body?.success) {
      loadFailed.value = true
      return
    }
    loadFailed.value = false
    lastFetchedAt.value = Date.now()
    const serverTime = new Date(body.data.server_time).getTime()
    if (!isNaN(serverTime)) clockOffset = serverTime - Date.now()
    timezone.value = body.data.timezone || timezone.value
    jobs.value = body.data.jobs || []
    providers.value = body.data.providers || []
    // 沒改過的列跟著伺服器更新；正在編輯的不要蓋掉
    for (const job of jobs.value) {
      if (!drafts[job.key] || !isDirtyAgainst(job, drafts[job.key])) syncDraft(job, true)
    }
    const active = jobs.value.some(j => j.running || j.queued)
    // 有項目剛結束 → 補抓同步紀錄（上次結果、下次時間在 jobs 裡已經更新了）
    if (wasActive && !active) fetchSyncRuns(runOffset.value)
    wasActive = active
    schedulePoll(active ? POLL_ACTIVE_MS : POLL_IDLE_MS)
  } finally {
    loading.value = false
  }
}

// 用「上一次伺服器值」判斷使用者有沒有改過——伺服器值更新後，未改過的草稿要跟著變
const lastServer = {}
function isDirtyAgainst(job, draft) {
  const prev = lastServer[job.key]
  lastServer[job.key] = { cron: job.cron || '', enabled: !!job.enabled }
  if (!prev) return false
  return draft.cron.trim() !== prev.cron || draft.enabled !== prev.enabled
}

function schedulePoll(ms) {
  clearTimeout(pollTimer)
  if (document.hidden) return
  pollTimer = setTimeout(fetchJobs, ms)
}
function stopPolling() {
  clearTimeout(pollTimer)
  pollTimer = null
}

async function save(job) {
  const draft = drafts[job.key]
  errors[job.key] = ''
  saving[job.key] = true
  try {
    const res = await itemApi.updateSyncJob(job.key, { cron: draft.cron.trim(), enabled: draft.enabled })
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) {
      errors[job.key] = body?.message || '儲存失敗'
      return
    }
    const i = jobs.value.findIndex(j => j.key === job.key)
    if (i >= 0) jobs.value[i] = body.data
    lastServer[job.key] = { cron: body.data.cron || '', enabled: !!body.data.enabled }
    syncDraft(body.data, true)
    flash(`已儲存「${body.data.label}」的排程`)
  } finally {
    saving[job.key] = false
  }
}

// ── 全部儲存（改了好幾項時一次存；任何一項不對整批不存，錯誤標在那一列）──
const savingAll = ref(false)
const dirtyJobs = computed(() => jobs.value.filter(isDirty))

async function saveAll() {
  const list = dirtyJobs.value
  if (!list.length) return
  for (const job of list) errors[job.key] = ''
  savingAll.value = true
  try {
    const payload = Object.fromEntries(list.map(job => [job.key,
      { cron: drafts[job.key].cron.trim(), enabled: drafts[job.key].enabled }]))
    const res = await itemApi.updateSyncJobs(payload)
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) {
      Object.assign(errors, body?.errors || {})
      flash(body?.errors ? '有項目的排程不對，全部都沒有儲存' : (body?.message || '儲存失敗'), 'danger')
      return
    }
    for (const updated of body.data) {
      const i = jobs.value.findIndex(j => j.key === updated.key)
      if (i >= 0) jobs.value[i] = updated
      lastServer[updated.key] = { cron: updated.cron || '', enabled: !!updated.enabled }
      syncDraft(updated, true)
    }
    flash(`已儲存 ${body.data.length} 項排程`)
  } finally {
    savingAll.value = false
  }
}

function resetAll() {
  for (const job of dirtyJobs.value) {
    errors[job.key] = ''
    syncDraft(job, true)
  }
}

// 有沒存的排程：離開頁面（站內切換、關分頁）前先問
const confirmRef = ref(null)
onBeforeRouteLeave(async () => {
  if (!dirtyJobs.value.length) return true
  return confirmRef.value.confirm('有排程還沒儲存，離開後會不見。確定要離開？', { title: '尚未儲存', okText: '離開' })
})
function beforeUnload(e) {
  if (!dirtyJobs.value.length) return
  e.preventDefault()
  e.returnValue = ''
}
window.addEventListener('beforeunload', beforeUnload)
onUnmounted(() => window.removeEventListener('beforeunload', beforeUnload))

// ── UEX API token（只有 admin；後端只回末 4 碼，見 src/models/app_setting.py）──
const isAdmin = computed(() => auth.role === 'admin')
const uexStatus = ref(null)
const uexEditing = ref(false)
const uexDraft = ref('')
const uexSaving = ref(false)
const uexError = ref('')
// 編輯列接在項目列表後面（UEX 固定排最後一項，所以就在它正下方）
const uexEditRows = computed(() => (uexEditing.value ? jobs.value.filter(j => j.key === 'uex') : []))

async function fetchUexToken() {
  if (!isAdmin.value) return
  const res = await itemApi.uexToken()
  const body = res ? await res.json().catch(() => null) : null
  if (res?.ok && body?.success) uexStatus.value = body.data
}

function toggleUexEdit() {
  uexEditing.value = !uexEditing.value
  uexDraft.value = ''
  uexError.value = ''
}

async function saveUexToken(token) {
  uexSaving.value = true
  uexError.value = ''
  try {
    const res = await itemApi.setUexToken(token.trim())
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) {
      uexError.value = body?.message || '儲存失敗'
      return
    }
    uexStatus.value = body.data
    uexEditing.value = false
    uexDraft.value = ''
    flash(token ? '已儲存 UEX token' : '已清除後台設定的 UEX token')
  } finally {
    uexSaving.value = false
  }
}

async function trigger(keys) {
  if (triggering.value) return
  triggering.value = true
  try {
    const res = await itemApi.syncNow(keys ? { jobs: keys } : {})
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) {
      flash(body?.message || (res?.status === 409 ? '這些項目都已經在同步或排隊中' : '觸發同步失敗'), 'danger')
      return
    }
    const sent = (body.dispatched || []).map(labelOf).join('、')
    const skipped = (body.skipped || []).map(labelOf).join('、')
    flash(`已排入同步：${sent}${skipped ? `（${skipped} 已在進行中，略過）` : ''}`)
    fetchJobs()
  } finally {
    triggering.value = false
  }
}

// 終止：正在跑的跑到下一個進度點停下（已寫入的保留、這輪不下架），排隊中的直接取消
const cancelling = reactive({})
async function cancel(job) {
  if (cancelling[job.key]) return
  cancelling[job.key] = true
  try {
    const res = await itemApi.cancelSyncJob(job.key)
    const body = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !body?.success) {
      flash(body?.message || '終止失敗', 'danger')
      return
    }
    flash(`${job.label}：${body.message}`)
    fetchJobs()
  } finally {
    cancelling[job.key] = false
  }
}

function resultLabel(job) {
  if (job.last_cancelled) return '已終止'
  if (job.last_ok === true) return '成功'
  if (job.last_ok === false) return job.consecutive_failures > 1 ? `失敗 ×${job.consecutive_failures}` : '失敗'
  return '略過'
}
function resultClass(job) {
  if (job.last_cancelled) return 'bg-secondary'
  if (job.last_ok === true) return 'bg-success'
  if (job.last_ok === false) return 'bg-danger'
  return 'bg-secondary'
}
function statsLabel(job) {
  const s = job.last_stats || {}
  const parts = []
  if (s.seen !== undefined) parts.push(`讀取 ${fmtInt(s.seen)}`)
  if (s.written !== undefined) parts.push(`寫入 ${fmtInt(s.written)}`)
  if (s.retired) parts.push(`下架 ${fmtInt(s.retired)}`)
  return parts.join(' · ')
}

const fmtTime = iso => dateTime(iso, { empty: '—' })   // utils/format.js（X3）
function fmtDuration(s) {
  if (s === null || s === undefined) return '—'
  if (s < 60) return `${s} 秒`
  return `${Math.floor(s / 60)} 分 ${Math.round(s % 60)} 秒`
}
function fmtInt(v) {
  if (v === null || v === undefined) return '—'
  return Number(v).toLocaleString('en-US')
}

// ── 同步紀錄 ──────────────────────────────────────────────────
const syncRuns = ref([])
const runSort = useTableSort(syncRuns, { accessors: {
  started_at: r => (r.started_at ? new Date(r.started_at).getTime() : null),
  jobs: r => runJobsLabel(r), ok: r => !!r.ok, note: r => errorSummary(r),
} })
const runsLoading = ref(false)
const runsError = ref('')
const RUNS_LIMIT = 20
const runOffset = ref(0)
// 舊版後端不回 total 時當成 null（SfPager 改用本頁筆數判斷下一頁）
const runTotal = ref(0)
const runOkFilter = ref('')
const runJobFilter = ref([])
const runFiltersActive = computed(() => !!runOkFilter.value || runJobFilter.value.length > 0)
const runJobOptions = computed(() => jobs.value.map(j => ({ value: j.key, label: j.label || j.key })))
// 換條件回到第 1 頁；連續點選時只取最後一次的結果
let runsSeq = 0

async function fetchSyncRuns(offset = runOffset.value) {
  const seq = ++runsSeq
  runsLoading.value = true
  try {
    const res = await itemApi.syncRuns(RUNS_LIMIT, { offset, ok: runOkFilter.value, job: runJobFilter.value })
    const body = res?.ok ? await res.json().catch(() => null) : null
    if (seq !== runsSeq) return
    if (body?.success) {
      syncRuns.value = body.data || []
      runTotal.value = typeof body.total === 'number' ? body.total : null
      runOffset.value = offset
      runsError.value = ''
    } else {
      runsError.value = '讀取同步紀錄失敗。'
    }
  } catch {
    if (seq === runsSeq) runsError.value = '讀取同步紀錄失敗。'
  } finally {
    if (seq === runsSeq) runsLoading.value = false
  }
}

watch([runOkFilter, runJobFilter], () => fetchSyncRuns(0))

// 「詳細」展開：一次只開一列，第一次展開才抓（/item/sync-runs/<id>），抓過的留在快取
const openRunId = ref('')
const runDetailCache = reactive({})
const runDetail = reactive({ loading: false, error: '', data: null })

async function loadRunDetail(id) {
  runDetail.loading = true
  runDetail.error = ''
  runDetail.data = null
  try {
    const res = await itemApi.syncRun(id)
    const body = res?.ok ? await res.json().catch(() => null) : null
    if (openRunId.value !== id) return
    if (body?.success) {
      runDetailCache[id] = body.data
      runDetail.data = body.data
    } else {
      runDetail.error = res?.status === 404 ? '找不到這筆同步紀錄。' : '讀取明細失敗。'
    }
  } catch {
    if (openRunId.value === id) runDetail.error = '讀取明細失敗。'
  } finally {
    if (openRunId.value === id) runDetail.loading = false
  }
}

function toggleRunDetail(run) {
  const id = String(run._id)
  if (openRunId.value === id) { openRunId.value = ''; return }
  openRunId.value = id
  if (runDetailCache[id]) {
    runDetail.loading = false
    runDetail.error = ''
    runDetail.data = runDetailCache[id]
  } else {
    loadRunDetail(id)
  }
}

function clearRunFilters() {
  runOkFilter.value = ''
  runJobFilter.value = []
}

function runJobsLabel(run) {
  let keys = run.jobs
  if (!keys) {
    keys = [...(run.translations_only || run.with_translations ? ['translations'] : []),
      ...(run.resources || []),
      ...(run.with_scunpacked ? ['mining'] : []),
      ...(run.with_uex ? ['uex'] : [])]
  }
  const skipped = new Set(run.skipped_jobs || [])
  return keys.length ? keys.map(k => labelOf(k) + (skipped.has(k) ? '（略過）' : '')).join('、') : '—'
}

function errorSummary(run) {
  if (!run.errors || !run.errors.length) return '—'
  const first = run.errors[0]
  return run.errors.length > 1 ? `${first}（共 ${run.errors.length} 筆錯誤）` : first
}

// 頁面切到背景時不輪詢，切回來立刻更新一次
function onVisibility() {
  if (document.hidden) stopPolling()
  else fetchJobs()
}

onMounted(() => {
  fetchJobs()
  fetchSyncRuns(0)
  fetchUexToken()
  tickTimer = setInterval(() => { now.value = Date.now() }, 1000)
  document.addEventListener('visibilitychange', onVisibility)
})
onUnmounted(() => {
  stopPolling()
  clearInterval(tickTimer)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<style scoped>
/* 「已修改 N 項／全部儲存」：捲動時黏在畫面上方 */
.sync-dirty-bar { position: sticky; top: 0; z-index: 2; background: var(--bs-warning-bg-subtle); }
.cron-input { min-width: 9rem; max-width: 11rem; font-family: var(--bs-font-monospace); }
.job-key { font-size: .72rem; }
.uex-token-input { max-width: 22rem; font-family: var(--bs-font-monospace); }
.live-job {
  border: 1px solid var(--bs-border-color); border-radius: .5rem;
  padding: .6rem .75rem; height: 100%;
}
.live-job--running { border-left: 3px solid var(--bs-primary); }
.live-job--queued  { border-left: 3px solid var(--bs-warning); }
.live-dot::before {
  content: ''; display: inline-block; width: .45rem; height: .45rem; border-radius: 50%;
  margin-right: .35rem; vertical-align: middle; background: var(--bs-secondary-color);
}
.live-dot--on::before { background: var(--bs-success); }
.endpoint-row { padding: .15rem 0; }
.endpoint-job { min-width: 4.5rem; }
.run-stats { max-width: 40rem; }
.run-stats th, .run-stats td { background: transparent; }
.run-errors { max-height: 16rem; overflow-y: auto; white-space: pre-wrap; word-break: break-word; }
.last-error { max-width: 22rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.alert-slide-enter-active { transition: all .2s ease; }
.alert-slide-enter-from   { opacity: 0; transform: translateY(-4px); }
</style>
