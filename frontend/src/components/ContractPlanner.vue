<!--
  玩家頁「航線 › 合約分配」：多份運貨合約（最多 10 份，每份幾項貨物；每項貨物的取貨點、送貨點各可以好幾個，
  送貨點填 SCU，取貨點不知道各拿多少可以不填：不猜數量，同一隊一趟去完這些取貨點再送）分給多個小隊，
  算出每隊載哪些貨、照什麼順序跑（後端 POST /starmap/nav/contracts，演算法見 src/models/haul.py）。
  貨物只能送到同一份合約的送貨地點；同一份合約可以拆給不同小隊，比最大貨艙還多的貨會拆成幾趟。
  結果四種方案（最快完成／總時間最少／總油量最少／站點平均：每個站點只給一隊、各隊航程平均）：
  分配表＋每隊的航段表／3D 星圖。
  表單分三個分頁（小隊、合約、航線規劃）：小隊與合約是卡片，新增／編輯用跳出視窗；全部合約都沒填 SCU 時只出「站點平均」。
  表單記在這台瀏覽器（localStorage）；分頁列右邊「匯出設定」「匯入設定」可以存成／讀入 JSON 檔（components/PlanJsonIO.vue）。
-->
<template>
  <div>
    <div :class="[cardClass, 'sf-search', 'mb-3']">
      <div class="card-body">
        <SfState :loading="base.loading.value" :error="base.error.value"
          :empty="base.loaded.value && !base.places.value.length" empty-text="尚無地點座標資料。" @retry="base.load">
<!-- 三個分頁（R1）：小隊、合約各自是卡片清單（新增／編輯用跳出視窗），航線規劃放共同設定與「分析分配」 -->
          <div class="d-flex flex-wrap align-items-start gap-2 mb-3">
          <div class="btn-group btn-group-sm flex-wrap" role="tablist" aria-label="合約分配">
            <button v-for="t in SECTIONS" :key="t.key" type="button" role="tab" class="btn btn-subtab"
              :class="{ active: section === t.key }" :aria-selected="section === t.key ? 'true' : 'false'" @click="section = t.key">
              <i :class="t.icon" class="me-1" aria-hidden="true"></i>{{ t.label }}
              <span class="cp-tab-count">{{ t.key === 'squads' ? squads.length : t.key === 'contracts' ? contracts.length : '' }}</span>
              <i v-if="showProblems && tabHasProblem(t.key)" class="bi bi-exclamation-triangle-fill text-warning ms-1" title="有沒填完的欄位"></i>
            </button>
          </div>
          <!-- 匯出／匯入 JSON 設定檔（components/PlanJsonIO.vue）：小隊、合約、航線規劃整份 -->
          <div class="ms-auto d-flex flex-wrap gap-2">
            <PlanJsonIO kind="contracts" :snapshot="planSnapshot" :places="base.places.value" :ships="base.ships.value"
              @load="applyPlan" />
          </div>
          </div>

          <!-- 小隊：卡片（名稱、船、起點），編輯／刪除 -->
          <section v-show="section === 'squads'" aria-label="小隊">
            <div class="d-flex align-items-center gap-2 mb-2">
              <span class="cp-section-title cp-section-title--squad"><i class="bi bi-people me-1"></i>小隊 {{ squads.length }} / {{ MAX_SQUADS }}</span>
              <span v-if="squads.length >= MAX_SQUADS" class="sf-chip">已達上限 {{ MAX_SQUADS }}</span>
              <button type="button" class="btn btn-sm btn-success ms-auto" :disabled="squads.length >= MAX_SQUADS" aria-haspopup="dialog"
                @click="addSquad"><i class="bi bi-plus-lg me-1"></i>新增小隊</button>
            </div>
            <div class="cp-cards">
              <article v-for="(sq, i) in squads" :key="sq.key" class="cp-box cp-box--squad cp-card"
                :class="{ 'cp-card--bad': showProblems && squadProblems(sq, i).length }">
                <div class="cp-card__head">
                  <span class="cp-squad-no">{{ i + 1 }}</span>
                  <span class="cp-card__title">{{ squadName(sq, i) }}</span>
                  <span v-if="sq.mine" class="sf-chip sf-chip--accent mb-0">我的小隊</span>
                </div>
                <dl class="cp-card__facts">
                  <dt>船</dt><dd>{{ shipText(sq) || '未選' }}</dd>
                  <dt>起點</dt><dd>{{ usesOwnStart(sq) ? (placeName(sq.start) || '未選') : '共同起點' }}</dd>
                </dl>
                <div v-if="showProblems && squadProblems(sq, i).length" class="small text-warning mb-2">
                  <i class="bi bi-exclamation-triangle me-1"></i>{{ squadProblems(sq, i).join('、') }}</div>
                <div class="cp-card__actions">
                  <button type="button" class="btn btn-sm btn-info" aria-haspopup="dialog" @click="editSquad(i)">
                    <i class="bi bi-pencil-square me-1"></i>編輯</button>
                  <button type="button" class="btn btn-sm btn-danger" :disabled="squads.length <= 1"
                    :aria-label="`刪除${squadName(sq, i)}`" @click="squads.splice(i, 1)"><i class="bi bi-trash me-1"></i>刪除</button>
                </div>
              </article>
            </div>
          </section>

          <!-- 合約：卡片（名稱、開關、貨物摘要），編輯／刪除 -->
          <section v-show="section === 'contracts'" aria-label="合約">
            <div class="d-flex align-items-center gap-2 mb-2">
              <span class="cp-section-title cp-section-title--contract"><i class="bi bi-file-earmark-text me-1"></i>合約 {{ contracts.length }} / {{ MAX_CONTRACTS }}</span>
              <span v-if="contracts.some(c => !c.on)" class="sf-chip">規劃 {{ contracts.filter(c => c.on).length }} 份</span>
              <span v-if="contracts.length >= MAX_CONTRACTS" class="sf-chip">已達上限 {{ MAX_CONTRACTS }}</span>
              <button type="button" class="btn btn-sm btn-success ms-auto" :disabled="contracts.length >= MAX_CONTRACTS" aria-haspopup="dialog"
                @click="addContract"><i class="bi bi-plus-lg me-1"></i>新增合約</button>
            </div>
            <SfState :empty="!contracts.length" empty-text="還沒有合約。">
              <div class="cp-cards">
                <article v-for="(c, ci) in contracts" :key="c.key" class="cp-box cp-box--contract cp-card"
                  :class="{ 'cp-off': !c.on, 'cp-card--bad': showProblems && contractProblems(c, ci).length }">
                  <div class="cp-card__head">
                    <span class="cp-index">{{ ci + 1 }}</span>
                    <span class="cp-card__title">{{ contractName(c, ci) }}</span>
                    <SfToggle v-model="c.on" class="ms-auto">加入規劃</SfToggle>
                  </div>
                  <ul class="cp-card__items">
                    <li v-for="(it, ii) in c.items.filter(x => !blankItem(x))" :key="it.key">
                      <span class="fw-semibold">{{ it.cargo.trim() || `貨物 ${ii + 1}` }}</span>
                      <span class="sf-chip mb-0 ms-1" :class="{ 'sf-chip--warn': mismatch(it) }">{{ itemSummary(it) }}</span>
                      <span class="d-block small text-muted">{{ routeText(it) }}</span>
                    </li>
                    <li v-if="!c.items.some(x => !blankItem(x))" class="text-muted small">還沒填貨物</li>
                  </ul>
                  <div v-if="showProblems && contractProblems(c, ci).length" class="small text-warning mb-2">
                    <i class="bi bi-exclamation-triangle me-1"></i>{{ contractProblems(c, ci).join('、') }}</div>
                  <div class="cp-card__actions">
                    <button type="button" class="btn btn-sm btn-info" aria-haspopup="dialog" @click="editContract(ci)">
                      <i class="bi bi-pencil-square me-1"></i>編輯</button>
                    <button type="button" class="btn btn-sm btn-danger" :aria-label="`刪除${contractName(c, ci)}`"
                      @click="contracts.splice(ci, 1)"><i class="bi bi-trash me-1"></i>刪除</button>
                  </div>
                </article>
              </div>
            </SfState>
          </section>

          <!-- 航線規劃：共同起點、共同送貨點、結束、起始油量＋分析分配 -->
          <section v-show="section === 'route'" aria-label="航線規劃">
                    <div class="row g-2">
            <div class="col-12">
              <div class="sf-pills mb-1">
                <SfToggle v-model="commonStart">共同起點</SfToggle>
              </div>
              <PlaceSlot v-if="commonStart" id="cp-start" class="cp-fit" label="共同起點" :places="base.places.value" :model-value="start"
                :class="{ 'cp-invalid': isBad('start') }" @update:model-value="v => Object.assign(start, v)" />
            </div>
            <div class="col-12">
              <div class="sf-pills mb-1">
                <SfToggle v-model="commonDrop">共同送貨點</SfToggle>
              </div>
              <template v-if="commonDrop">
                <div class="cp-side-head">
                  <span class="cp-side-label">送貨點</span>
                  <button type="button" class="btn btn-sm btn-success" :disabled="commonDrops.length >= MAX_POINTS"
                    @click="commonDrops.push(newCommonDrop())"><i class="bi bi-plus-lg me-1"></i>加送貨點</button>
                  <button type="button" class="btn btn-sm" :class="fillOpen.has('common') ? 'btn-secondary' : 'btn-primary'"
                    :aria-expanded="fillOpen.has('common')" @click="toggleFill('common')">
                    <i class="bi bi-stars me-1"></i>依星系填入</button>
                  <span v-if="fillNotes.common" class="sf-chip sf-chip--warn">{{ fillNotes.common }}</span>
                </div>
                <div v-if="fillOpen.has('common')" class="cp-fill mb-2">
                  <SystemStopsFill id="cp-fill-common" :places="base.places.value"
                    @fill="rows => fillList('common', commonDrops, rows, newCommonDrop)" />
                </div>
                <div v-for="(cd, di) in commonDrops" :key="cd.key" class="cp-point" :class="{ 'cp-point--off': !cd.on }">
                  <span class="cp-index">{{ di + 1 }}</span>
                  <div class="form-check form-switch mb-0 cp-switch">
                    <input v-model="cd.on" class="form-check-input" type="checkbox" role="switch"
                      :aria-label="`共同送貨點 ${di + 1} 加入規劃`">
                  </div>
                  <div class="cp-point__place" :class="{ 'cp-invalid': isBad(`cdrop-${cd.key}`) }">
                    <PlaceSlot :id="`cp-cdrop-${cd.key}`" :label="`共同送貨點 ${di + 1}`" :places="base.places.value"
                      :model-value="cd.place" @update:model-value="v => Object.assign(cd.place, v)" />
                  </div>
                  <span class="cp-mid" aria-hidden="true"></span>
                  <button v-if="commonDrops.length > 1" type="button" class="btn btn-sm btn-danger"
                    :aria-label="`移除共同送貨點 ${di + 1}`" @click="commonDrops.splice(di, 1)"><i class="bi bi-trash"></i></button>
                  <span v-else class="cp-del-gap" aria-hidden="true"></span>
                </div>
              </template>
            </div>
            <div class="col-12 col-md-4">
              <span class="form-label small fw-semibold mb-1 d-block">結束</span>
              <SfChoice id="cp-end" v-model="endMode" required label="結束"
                :options="[{ value: 'none', label: '停在最後一站' }, { value: 'start', label: '回到起點' }]" />
            </div>
            <div class="w-100 m-0"></div>
            <div class="col-12">
              <label class="form-label small fw-semibold mb-1" for="cp-fuel">起始油量</label>
              <FuelStartInput id="cp-fuel" v-model="startFuel" />
            </div>
          </div>
          <div v-if="showProblems && problems.list.length" class="alert alert-warning py-2 mt-2 mb-0" role="alert">
            <div class="fw-semibold mb-1"><i class="bi bi-exclamation-triangle me-1"></i>還沒填完：</div>
            <ul class="mb-0 ps-3">
              <li v-for="(m, i) in problems.list" :key="i">{{ m }}</li>
            </ul>
          </div>
          <div class="d-flex flex-wrap align-items-center gap-2 mt-2">
            <span v-if="totalScu" class="sf-chip">貨物共 {{ fmtNum(totalScu) }} SCU</span>
            <div class="ms-auto d-flex gap-2">
              <button type="button" class="btn btn-sm btn-warning" @click="clearForm">
                <i class="bi bi-eraser me-1"></i>清除
              </button>
              <button type="button" class="btn btn-sm btn-primary" :disabled="planning" @click="plan">
                <i class="bi bi-diagram-3 me-1"></i>分析分配
              </button>
            </div>
          </div>
          </section>
        </SfState>
      </div>
    </div>

    <!-- 小隊：新增／編輯（R2）；按「確定」才算數，取消時新增的拿掉、編輯的還原 -->
    <SfModal id="cp-squad-edit" :open="!!sqEdit" :title="sqEdit?.isNew ? '新增小隊' : '編輯小隊'" icon="bi bi-people" width="820px"
      @update:open="v => { if (!v) cancelSquad() }">
      <template v-if="sqEdit && squads[sqEdit.index]">
        <ShipFilter id="cp-filter" class="mb-2" fleet-label="我的小隊只看我的機庫" :ships="base.ships.value" :fetcher="fetcher" :fleet-uuids="fleetUuids" />
        <div v-for="sq in [squads[sqEdit.index]]" :key="sq.key" class="cp-box cp-box--squad">
              <!-- 標題列：編號徽章、隊名、我的小隊／另設起點、刪除 -->
              <div class="cp-squad-head">
                <span class="cp-squad-no">{{ sqEdit.index + 1 }}</span>
                <input v-model="sq.name" type="text" maxlength="30" class="form-control form-control-sm cp-squad-name"
                  :placeholder="`小隊 ${sqEdit.index + 1}`" :aria-label="`小隊 ${sqEdit.index + 1} 名稱`">
                <SfToggle v-model="sq.mine">我的小隊</SfToggle>
                <SfToggle v-if="commonStart" v-model="sq.ownStart">另設起點</SfToggle>
              </div>
              <ShipPicker :id="`cp-sq-${sq.key}`" v-model:ship-id="sq.shipId" v-model:ship-text="sq.shipText"
                :class="{ 'cp-invalid': isBad(`ship-${sq.key}`) }"
                v-model:qd-id="sq.qdId" :ships="base.ships.value" :quantum-drives="base.quantumDrives.value"
                :fleet-uuids="fleetUuids" show-cargo :auto-pick="sq.mine" :fleet-filter="sq.mine" />
              <div v-if="usesOwnStart(sq)" class="mt-2">
                <label class="cp-field-label" :for="`cp-sq-start-${sq.key}`"><i class="bi bi-geo-alt me-1"></i>起點</label>
                <PlaceSlot :id="`cp-sq-start-${sq.key}`" class="cp-fit" :label="`${squadName(sq, sqEdit.index)}起點`" :places="base.places.value"
                  :class="{ 'cp-invalid': isBad(`start-${sq.key}`) }"
                  :model-value="sq.start" @update:model-value="v => Object.assign(sq.start, v)" />
              </div>
        </div>
        <div v-if="sqEdit.errors.length" class="alert alert-warning py-2 mt-2 mb-0" role="alert">
          <ul class="mb-0 ps-3"><li v-for="(m, k) in sqEdit.errors" :key="k">{{ m }}</li></ul>
        </div>
        <div class="d-flex justify-content-end gap-2 mt-3">
          <button type="button" class="btn btn-sm btn-secondary" @click="cancelSquad">取消</button>
          <button type="button" class="btn btn-sm btn-success" @click="confirmSquad"><i class="bi bi-check-lg me-1"></i>確定</button>
        </div>
      </template>
    </SfModal>
    <!-- 合約：新增／編輯（R2） -->
    <SfModal id="cp-contract-edit" :open="!!cEdit" :title="cEdit?.isNew ? '新增合約' : '編輯合約'" icon="bi bi-file-earmark-text" width="1100px"
      @update:open="v => { if (!v) cancelContract() }">
      <template v-if="cEdit && contracts[cEdit.index]">
        <div v-for="c in [contracts[cEdit.index]]" :key="c.key" class="cp-box cp-box--contract" :class="{ 'cp-off': !c.on }">
              <div class="d-flex align-items-center gap-2 mb-2">
                <span class="cp-index">{{ cEdit.index + 1 }}</span>
                <!-- 開關：關掉＝這次不規劃（內容保留） -->
                <div class="form-check form-switch mb-0 cp-switch">
                  <input :id="`cp-on-${c.key}`" v-model="c.on" class="form-check-input" type="checkbox" role="switch"
                    :aria-label="`${contractName(c, cEdit.index)} 加入規劃`">
                </div>
                <input v-model="c.name" type="text" maxlength="40" class="form-control form-control-sm"
                  :placeholder="`合約 ${cEdit.index + 1}`" :aria-label="`合約 ${cEdit.index + 1} 名稱`">
                <button type="button" class="btn btn-sm btn-success text-nowrap" :disabled="c.items.length >= MAX_ITEMS"
                  @click="addItem(c)"><i class="bi bi-plus-lg me-1"></i>加貨物</button>
              </div>
              <div v-for="(it, ii) in c.items" :key="it.key" class="cp-item mb-2">
                <div class="d-flex align-items-center gap-2 mb-1">
                  <AutocompleteField :id="`cp-cargo-${it.key}`" v-model="it.cargo" class="cp-cargo"
                    :search="searchCommodities" :get-label="commodityLabel" :get-meta="c => c.code || ''"
                    :min-chars="0" :debounce-ms="0"
                    :placeholder="`貨物 ${ii + 1}`" :aria-label="`${contractName(c, cEdit.index)} 貨物 ${ii + 1} 名稱`" />
                  <span class="sf-chip text-nowrap" :class="{ 'sf-chip--warn': mismatch(it) || isBad(`item-${it.key}`) }">{{ itemSummary(it) }}</span>
                  <!-- 最大貨櫃（合約常限制 16／8 SCU）：結果的「貨物規劃」用來拆貨櫃 -->
                  <select v-model.number="it.maxBox" class="form-select form-select-sm cp-maxbox" title="最大貨櫃"
                    :aria-label="`${contractName(c, cEdit.index)} 貨物 ${ii + 1} 最大貨櫃`">
                    <option v-for="sz in CRATE_SIZES" :key="sz" :value="sz">最大 {{ sz }} SCU</option>
                  </select>
                  <span v-if="sameNameIn(it, cEdit.index).length" class="sf-chip sf-chip--warn">
                    {{ sameNameIn(it, cEdit.index).join('、') }} 也有同名商品</span>
                  <button type="button" class="btn btn-sm btn-danger ms-auto"
                    :aria-label="`移除${contractName(c, cEdit.index)} 貨物 ${ii + 1}`" @click="c.items.splice(ii, 1)">
                    <i class="bi bi-trash"></i></button>
                </div>
                <div v-for="side in SIDES" :key="side.key" class="cp-side">
                  <!-- 標題列：取貨點／送貨點＋加點、依星系填入（在清單上方） -->
                  <div class="cp-side-head">
                    <span class="cp-side-label" :class="`cp-side-label--${side.key}`">{{ side.label }}點</span>
                    <template v-if="!locked(side)">
                      <button type="button" class="btn btn-sm btn-success" :disabled="it[side.key].length >= MAX_POINTS"
                        @click="it[side.key].push(newPoint())"><i class="bi bi-plus-lg me-1"></i>加{{ side.label }}點</button>
                      <button type="button" class="btn btn-sm" :class="fillOpen.has(fillKey(it, side)) ? 'btn-secondary' : 'btn-primary'"
                        :aria-expanded="fillOpen.has(fillKey(it, side))" @click="toggleFill(fillKey(it, side))">
                        <i class="bi bi-stars me-1"></i>依星系填入</button>
                      <span v-if="fillNotes[fillKey(it, side)]" class="sf-chip sf-chip--warn">{{ fillNotes[fillKey(it, side)] }}</span>
                    </template>
                    <span v-else class="sf-chip">共同送貨點</span>
                  </div>
                  <div v-if="!locked(side) && fillOpen.has(fillKey(it, side))" class="cp-fill mb-2">
                    <SystemStopsFill :id="`cp-fill-${fillKey(it, side)}`" :places="base.places.value"
                      @fill="rows => fillList(fillKey(it, side), it[side.key], rows, newPoint)" />
                  </div>
                  <!-- 每個點一列：序號、地點、SCU、刪除（跟航線規劃的站點同一種格式） -->
                  <div v-for="(pt, pi) in it[side.key]" :key="pt.key" class="cp-point" :class="{ 'cp-point--off': !isOn(pt) }">
                    <span class="cp-index">{{ pi + 1 }}</span>
                    <!-- 開關：關掉＝這次不去這個點（共同送貨點的開關在上方共同送貨點那裡） -->
                    <div class="form-check form-switch mb-0 cp-switch">
                      <input v-if="locked(side)" class="form-check-input" type="checkbox" role="switch" :checked="isOn(pt)" disabled
                        :aria-label="`${contractName(c, cEdit.index)} 貨物 ${ii + 1} ${side.label} ${pi + 1} 加入規劃`">
                      <input v-else v-model="pt.on" class="form-check-input" type="checkbox" role="switch"
                        :aria-label="`${contractName(c, cEdit.index)} 貨物 ${ii + 1} ${side.label} ${pi + 1} 加入規劃`">
                    </div>
                    <div v-if="locked(side)" class="cp-point__place cp-common-place">
                      <template v-if="placeOfId(pt.place.id)">
                        <span class="fw-semibold">{{ placeLabel(placeOfId(pt.place.id)) }}</span>
                        <span class="cp-path">{{ placePath(placeOfId(pt.place.id)) }}</span>
                        <PlaceCargoTags :place="placeOfId(pt.place.id)" />
                      </template>
                      <template v-else>{{ pt.place.text || `共同送貨點 ${pi + 1}` }}</template>
                    </div>
                    <div v-else class="cp-point__place" :class="{ 'cp-invalid': isBad(`place-${pt.key}`) }">
                      <PlaceSlot :id="`cp-${side.key}-${pt.key}`"
                        :label="`${contractName(c, cEdit.index)} 貨物 ${ii + 1} ${side.label} ${pi + 1}`"
                        :places="base.places.value" :model-value="pt.place"
                        @update:model-value="v => Object.assign(pt.place, v)" />
                    </div>
                    <!-- 中間空白畫淡虛線，眼睛順著看到右邊的 SCU -->
                    <span class="cp-mid" aria-hidden="true"></span>
                    <div class="input-group input-group-sm cp-point__scu" :class="{ 'cp-invalid': isBad(`scu-${pt.key}`) }">
                      <input v-model.number="pt.scu" type="number" min="1" step="1" class="form-control"
                        :placeholder="autoScu(it, side.key) ?? ''"
                        :aria-label="`${contractName(c, cEdit.index)} 貨物 ${ii + 1} ${side.label} ${pi + 1} SCU`">
                      <span class="input-group-text">SCU</span>
                    </div>
                    <button v-if="!locked(side)" type="button" class="btn btn-sm btn-danger" :disabled="it[side.key].length <= 1"
                      :aria-label="`移除${contractName(c, cEdit.index)} 貨物 ${ii + 1} ${side.label} ${pi + 1}`"
                      @click="it[side.key].splice(pi, 1)"><i class="bi bi-trash"></i></button>
                    <span v-else class="cp-del-gap" aria-hidden="true"></span>
                  </div>
                </div>
              </div>
        </div>
        <div v-if="cEdit.errors.length" class="alert alert-warning py-2 mt-2 mb-0" role="alert">
          <ul class="mb-0 ps-3"><li v-for="(m, k) in cEdit.errors" :key="k">{{ m }}</li></ul>
        </div>
        <div class="d-flex justify-content-end gap-2 mt-3">
          <button type="button" class="btn btn-sm btn-secondary" @click="cancelContract">取消</button>
          <button type="button" class="btn btn-sm btn-success" @click="confirmContract"><i class="bi bi-check-lg me-1"></i>確定</button>
        </div>
      </template>
    </SfModal>

    <SfState v-if="planning || planError || result" :loading="planning" :error="planError" :empty="false"
      loading-text="分析中…" @retry="plan">
      <div v-if="result && current" :class="cardClass">
        <div class="card-body">
          <div class="btn-group btn-group-sm flex-wrap mb-3" role="group" aria-label="方案">
            <button v-for="p in result.plans" :key="p.key" type="button" class="btn btn-subtab"
              :class="{ active: planKey === p.key }" :aria-pressed="planKey === p.key ? 'true' : 'false'"
              @click="planKey = p.key">{{ p.label }}</button>
          </div>
          <div class="d-flex flex-wrap gap-2 mb-3">
            <span class="sf-chip sf-chip--accent">全部完成 {{ fmtTime(current.totals.makespan) }}</span>
            <span class="sf-chip sf-chip--accent">各隊合計 {{ fmtTime(current.totals.time) }}</span>
            <span v-if="current.totals.fuel != null" class="sf-chip sf-chip--accent">總油量 {{ fmtNum(current.totals.fuel) }}</span>
            <span class="sf-chip">總距離 {{ fmtDist(current.totals.distance) }}</span>
            <span v-if="result.no_scu" class="sf-chip sf-chip--accent">沒填 SCU：站點平均分給各隊</span>
            <span v-else class="sf-chip">共 {{ result.trips }} 趟 · {{ fmtNum(result.total_scu) }} SCU</span>
            <span v-if="current.same_as" class="sf-chip">與「{{ planLabel(current.same_as) }}」相同</span>
            <span v-if="current.totals.refuels" class="sf-chip sf-chip--warn">需補充燃料 {{ current.totals.refuels }} 次</span>
            <span v-if="current.warnings.includes('fuel_short')" class="sf-chip sf-chip--warn">
              油量不足：有段落單趟就超過油箱</span>
          </div>
          <!-- 站點平均：各隊站點數、航程；有貨物相連的站點組數比隊數少時，有些隊分不到 -->
          <div v-if="current.key === 'stations'" class="d-flex flex-wrap gap-2 mb-3">
            <span v-for="sq in current.squads" :key="sq.index" class="sf-chip">
              {{ sq.name }}：{{ sq.stations }} 站 · {{ fmtDist(sq.plan?.totals.distance || 0) }}</span>
            <span v-if="GROUP_MODE_NOTE[current.group_mode]" class="sf-chip sf-chip--warn">
              {{ GROUP_MODE_NOTE[current.group_mode] }}</span>
            <span v-if="current.groups < current.squads.length" class="sf-chip sf-chip--warn">
              有貨物相連的站點只分成 {{ current.groups }} 組，只能分給 {{ current.groups }} 隊</span>
          </div>

          <!-- 分配表 -->
          <div style="overflow-x:auto" class="mb-3">
            <table class="table table-hover align-middle mb-0 sf-stack">
              <thead class="table-light">
                <tr>
                  <th class="ps-3">合約</th>
                  <th>貨物</th>
                  <th>取貨 → 送貨</th>
                  <th class="text-end">SCU</th>
                  <th class="pe-3">小隊</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(a, i) in current.allocation" :key="i">
                  <td class="ps-3 sf-stack__title">{{ a.contract_name }}</td>
                  <td data-label="貨物">{{ a.item_name }}<span v-if="a.parts > 1" class="cp-muted"> · 第 {{ a.part }}/{{ a.parts }} 趟</span></td>
                  <td data-label="取貨 → 送貨">
                    <template v-if="a.unknown">{{ (a.pickups || []).map(placeLabel).join('、') }}<span class="cp-muted">（數量未知，一趟取完）</span></template>
                    <template v-else>{{ placeLabel(a.pickup) }}</template> → {{ placeLabel(a.dropoff) }}</td>
                  <td class="text-end" data-label="SCU">{{ fmtNum(a.scu, 1) }}</td>
                  <td class="pe-3" data-label="小隊">
                    <button type="button" class="btn btn-sm btn-info" @click="squadIndex = a.squad">
                      {{ current.squads[a.squad].name }}</button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <!-- 各隊航線 -->
          <div class="btn-group btn-group-sm flex-wrap mb-2" role="group" aria-label="小隊">
            <button v-for="sq in current.squads" :key="sq.index" type="button" class="btn btn-subtab"
              :class="{ active: squadIndex === sq.index }" :aria-pressed="squadIndex === sq.index ? 'true' : 'false'"
              @click="squadIndex = sq.index">{{ sq.name }}</button>
          </div>
          <template v-if="squad">
            <div class="d-flex flex-wrap gap-2 mb-2">
              <span class="sf-chip">{{ shipLabel(squad.ship) }}</span>
              <span class="sf-chip">{{ squad.trips }} 趟 · {{ fmtNum(squad.scu) }} SCU · {{ squad.stations }} 站</span>
              <span v-if="squad.edited" class="sf-chip sf-chip--accent">已手動調整順序</span>
              <span v-if="squad.ctx?.replanned" class="sf-chip sf-chip--accent">
                已從 {{ placeLabel(squad.plan?.start) }} 重新規劃</span>
              <template v-if="squad.plan">
                <span class="sf-chip sf-chip--accent">時間 {{ fmtTime(squad.plan.totals.time) }}</span>
                <span v-if="squad.plan.totals.fuel != null" class="sf-chip sf-chip--accent">油量 {{ fmtNum(squad.plan.totals.fuel) }}</span>
                <span class="sf-chip">距離 {{ fmtDist(squad.plan.totals.distance) }}</span>
              </template>
            </div>
            <div v-if="!squad.plan" class="cp-muted py-2">沒有分到貨物</div>
            <template v-else>
              <!-- 顯示方式／排列方向／貨物規劃（components/RouteViewBar.vue，跟航線規劃共用）；貨物規劃：取貨＝裝、送貨＝卸自動帶入 -->
              <RouteViewBar v-model:view="view" v-model:flow-dir="flowDir" v-model:cargo-on="cargoPlanOn" :id-prefix="`cp-${squad.index}`" />
              <RouteMap3D v-if="view === 'map'" :key="`${planKey}-${squad.index}`" :plan="squad.plan" :map="result.map || {}" />
              <RouteFlowView v-if="view === 'flow'" :visited="visitedOf(squad)" :plan="squad.plan" :direction="flowDir"
                :fuel-capacity="squad.ship.qt_fuel_capacity" :cargo-on="cargoPlanOn" :stop-cargo="cargoOf(squad)"
                :cargo-capacity="Number(squad.ship.cargo_scu) || 0" @update:visited="v => setVisitedOf(squad, v)" />
              <div v-if="reorderError" class="alert alert-warning py-2 mb-2" role="alert">{{ reorderError }}</div>
              <RouteLegsTable :hide-table="view !== 'table'" :visited="visitedOf(squad)"
                :plan="squad.plan" :fuel-capacity="squad.ship.qt_fuel_capacity" show-load :reorderable="!reordering"
                :cargo-on="cargoPlanOn" seed-from-actions :commodities="base.commodities.value" :max-crate-of="maxCrateOf" :cargo-capacity="Number(squad.ship.cargo_scu) || 0"
                :stop-cargo="cargoOf(squad)" @update:stop-cargo="v => setCargoOf(squad, v)"
                replannable :replanning="reordering" :places="base.places.value"
                @update:visited="v => setVisitedOf(squad, v)" @reorder="legs => reorder(squad, legs)"
                @replan="p => replan(squad, p)" />
            </template>
          </template>
        </div>
      </div>
    </SfState>
  </div>
</template>

<script setup>
import SfChoice from '@/components/SfChoice.vue'
import SfToggle from '@/components/SfToggle.vue'
import { scrollBehavior } from '@/utils/motion'
import { computed, nextTick, reactive, ref, watch } from 'vue'
import AutocompleteField from '@/components/AutocompleteField.vue'
import PlaceCargoTags from '@/components/PlaceCargoTags.vue'
import PlaceSlot from '@/components/PlaceSlot.vue'
import RouteLegsTable from '@/components/RouteLegsTable.vue'
import { SIZES as CRATE_SIZES_ASC } from '@/utils/cargoPack'
import RouteMap3D from '@/components/RouteMap3D.vue'
import RouteFlowView from '@/components/RouteFlowView.vue'
import RouteViewBar from '@/components/RouteViewBar.vue'
import { persistState, readStored } from '@/composables/useStoredState'
import PlanJsonIO from '@/components/PlanJsonIO.vue'
import { planStr } from '@/utils/planFile'
import { flowDirOr, viewOr } from '@/utils/routeRows'
import SfState from '@/components/SfState.vue'
import SystemStopsFill from '@/components/SystemStopsFill.vue'
import FuelStartInput from '@/components/FuelStartInput.vue'
import ShipFilter from '@/components/ShipFilter.vue'
import ShipPicker from '@/components/ShipPicker.vue'
import { useNavBase } from '@/utils/navBase'
import SfModal from '@/components/SfModal.vue'
import { toast } from '@/utils/toast'
import { fmtDist, fmtNum, fmtTime, placeLabel, placePath, shipLabel } from '@/utils/navFormat'

const props = defineProps({
  fetcher: { type: Function, required: true },
  active: { type: Boolean, default: false },
  cardClass: { type: String, default: 'card' },
  fleetUuids: { type: Array, default: () => [] },
})

// 跟後端 src/models/haul.py 一致
const MAX_CONTRACTS = 10
const MAX_ITEMS = 10
const MAX_SQUADS = 10
const MAX_POINTS = 30
// 站點平均：站點太集中時放寬的分組方式（後端 haul._pick_station_groups）
const GROUP_MODE_NOTE = {
  pickup: '站點太集中：取貨站由多隊共用',
  dropoff: '站點太集中：送貨站由多隊共用',
  task: '站點太集中：每趟貨各自分，同一站可能多隊都去',
}
const SIDES = [{ key: 'pickups', label: '取貨' }, { key: 'dropoffs', label: '送貨' }]
const STORAGE_KEY = 'sc_contracts_v1'

// 每項貨物的取／送貨「依星系填入」面板（key＝貨物 key-取送）；填入後收起，超過上限的在旁邊提示
const fillOpen = reactive(new Set())
const fillNotes = reactive({})
const fillKey = (it, side) => `${it.key}-${side.key}`
function toggleFill(k) {
  if (fillOpen.has(k)) fillOpen.delete(k)
  else fillOpen.add(k)
  delete fillNotes[k]
}
// list 的每一列都有 place；make({ place }) 建新的一列
function fillList(k, list, rows, make) {
  const have = new Set(list.map(pt => pt.place.id).filter(Boolean))
  let skipped = 0
  for (const p of rows) {
    if (have.has(p.id)) continue
    const place = { id: p.id, text: placeLabel(p) }
    const blank = list.find(pt => !pt.place.id && !pt.place.text)
    if (blank) Object.assign(blank.place, place)
    else if (list.length < MAX_POINTS) list.push(make({ place }))
    else {
      skipped++
      continue
    }
    have.add(p.id)
  }
  fillOpen.delete(k)
  if (skipped) fillNotes[k] = `已滿 ${MAX_POINTS} 個，${skipped} 個沒有填入`
  else delete fillNotes[k]
}

const CRATE_SIZES = [...CRATE_SIZES_ASC].sort((a, b) => b - a)
let keySeq = 0
const newPlace = (p = {}) => ({ id: planStr(p?.id), text: planStr(p?.text) })
// mine：「我的小隊」（用我機庫的船；選船篩選的「只看我的機庫」只套用在這種小隊）；舊存檔沒有這欄時第一隊算我的
const newSquad = (s = {}, i = -1) => ({ key: ++keySeq, name: planStr(s.name), shipId: planStr(s.shipId), shipText: planStr(s.shipText),
  qdId: planStr(s.qdId), ownStart: !!s.ownStart, start: reactive(newPlace(s.start)),
  mine: typeof s.mine === 'boolean' ? s.mine : i === 0 })
const numOrNull = v => (Number(v) > 0 ? Number(v) : null)
// on：加入規劃（開關；關掉的點保留內容、不送去分析）
const newPoint = (pt = {}) => ({ key: ++keySeq, place: reactive(newPlace(pt.place)), scu: numOrNull(pt.scu),
  on: pt.on !== false })
// 一項貨物：取貨點、送貨點各可以好幾個（舊格式 {pickup, dropoff, scu} 轉成各一個點）
function newItem(it = {}) {
  const pickups = Array.isArray(it.pickups) ? it.pickups : [{ place: it.pickup, scu: it.scu }]
  const dropoffs = Array.isArray(it.dropoffs) ? it.dropoffs : [{ place: it.dropoff, scu: it.scu }]
  return { key: ++keySeq, cargo: planStr(it.cargo), maxBox: CRATE_SIZES.includes(Number(it.maxBox)) ? Number(it.maxBox) : 32,
    pickups: (pickups.length ? pickups : [{}]).slice(0, MAX_POINTS).map(newPoint),
    dropoffs: (dropoffs.length ? dropoffs : [{}]).slice(0, MAX_POINTS).map(newPoint) }
}
// on：加入規劃（開關；關掉的合約保留內容、不送去分析、不檢查）
const newContract = (c = {}) => ({ key: ++keySeq, name: planStr(c.name), on: c.on !== false,
  items: (Array.isArray(c.items) && c.items.length ? c.items : [{}]).slice(0, MAX_ITEMS).map(newItem) })

const saved = readStored(STORAGE_KEY)
// 三個分頁（R1）：小隊、合約、航線規劃；選過的記在這台瀏覽器
const SECTIONS = [{ key: 'squads', label: '小隊', icon: 'bi bi-people' },
  { key: 'contracts', label: '合約', icon: 'bi bi-file-earmark-text' }, { key: 'route', label: '航線規劃', icon: 'bi bi-diagram-3' }]
const section = ref(SECTIONS.some(t => t.key === saved.section) ? saved.section : 'squads')
// 顯示方式：航段表、總覽（一頁看完整條航線，滑鼠移上去看細節；預設）、3D 星圖；選過的記在這台瀏覽器
const view = ref(viewOr(saved.view))
const flowDir = ref(flowDirOr(saved.flowDir))
// 結果的「貨物規劃」開關（記在這台瀏覽器）
const cargoPlanOn = ref(saved.cargoPlanOn === true)
const start = reactive(newPlace(saved.start))
const endMode = ref(saved.endMode === 'start' ? 'start' : 'none')
// 各隊的起始油量 { mode: pct／amount, value }，value 空的＝滿油（百分比照各自油箱算）
const startFuel = ref({ mode: saved.startFuel?.mode === 'amount' ? 'amount' : 'pct',
  value: Number(saved.startFuel?.value) >= 0 && saved.startFuel?.value !== null ? Number(saved.startFuel.value) : null })
const fuelParam = () => (startFuel.value.value == null ? null : { ...startFuel.value })
// 共同起點預設關閉：每個小隊各自選起點；打開後沒勾「另設起點」的小隊用共同起點
const commonStart = ref(saved.commonStart === true)
const usesOwnStart = sq => !commonStart.value || sq.ownStart
const squads = reactive((Array.isArray(saved.squads) && saved.squads.length ? saved.squads : [{}])
  .slice(0, MAX_SQUADS).map(newSquad))
const contracts = reactive((Array.isArray(saved.contracts) && saved.contracts.length ? saved.contracts : [{}])
  .slice(0, MAX_CONTRACTS).map(newContract))

const plain = p => ({ id: p.id, text: p.text })

// 共同送貨點：打開後所有合約的每項貨物都送到這組地點（地點共用同一個物件），各項貨物只各填各點的 SCU；
// 各項貨物的送貨點用 ck 對到共同送貨點，關掉時各自留一份地點副本
const newCommonDrop = (d = {}) => ({ key: ++keySeq, place: reactive(newPlace(d.place)), on: d.on !== false })
// 點有沒有加入規劃：共同送貨點帶出來的點（common）跟著共同送貨點的開關
const isOn = pt => (pt.common ? pt.common.on : pt.on) !== false
const onPickups = it => it.pickups.filter(isOn)
const onDropoffs = it => it.dropoffs.filter(isOn)
const commonDrop = ref(saved.commonDrop === true)
const commonDrops = reactive((Array.isArray(saved.commonDrops) && saved.commonDrops.length ? saved.commonDrops : [{}])
  .slice(0, MAX_POINTS).map(newCommonDrop))
const locked = side => commonDrop.value && side.key === 'dropoffs'
function syncDrops() {
  for (const c of contracts) {
    for (const it of c.items) {
      const used = new Set()
      const pick = test => {
        const d = it.dropoffs.find(x => !used.has(x) && test(x))
        if (d) used.add(d)
        return d
      }
      const rows = commonDrops.map(cd => {
        const old = pick(x => x.ck === cd.key) || (cd.place.id ? pick(x => !x.ck && x.place.id === cd.place.id) : null)
        return { key: old?.key ?? ++keySeq, ck: cd.key, place: cd.place, scu: old?.scu ?? null, on: true, common: cd }
      })
      it.dropoffs.splice(0, it.dropoffs.length, ...rows)
    }
  }
}
function unsyncDrops() {
  for (const c of contracts) {
    for (const it of c.items) {
      it.dropoffs.forEach(d => {
        d.place = reactive(newPlace(plain(d.place)))
        d.on = isOn(d)
        delete d.ck
        delete d.common
      })
    }
  }
}
const dropSig = () => (commonDrop.value
  ? `${commonDrops.map(cd => cd.key).join(',')}|${contracts.map(c => c.items.map(it => it.key).join(',')).join(';')}` : '')
watch(dropSig, (sig, old) => {
  if (sig) syncDrops()
  else if (old) unsyncDrops()
}, { immediate: true })

const savePoint = pt => ({ place: plain(pt.place), scu: pt.scu, on: isOn(pt) })
// 表單本身（匯出 JSON 設定檔用；不含顯示方式、分頁這類個人偏好）
const planSnapshot = () => ({
  start: plain(start), endMode: endMode.value, commonStart: commonStart.value, startFuel: startFuel.value,
  commonDrop: commonDrop.value, commonDrops: commonDrops.map(cd => ({ place: plain(cd.place), on: cd.on })),
  squads: squads.map(s => ({ name: s.name, shipId: s.shipId, shipText: s.shipText, qdId: s.qdId,
    ownStart: s.ownStart, start: plain(s.start), mine: s.mine })),
  contracts: contracts.map(c => ({ name: c.name, on: c.on, items: c.items.map(it => ({ cargo: it.cargo, maxBox: it.maxBox,
    pickups: it.pickups.map(savePoint), dropoffs: it.dropoffs.map(savePoint) })) })),
})
// 記在這台瀏覽器（composables/useStoredState.js：getter 讀到的都會自動追蹤）
persistState(STORAGE_KEY, () => ({
  ...planSnapshot(),
  cargoPlanOn: cargoPlanOn.value, view: view.value, flowDir: flowDir.value, section: section.value,
}))
// 匯入 JSON 設定檔（components/PlanJsonIO.vue）：整份表單換掉、結果清掉，缺的欄位照預設值（跟讀 localStorage 同一套）。
// 共同送貨點的對應由上面的 dropSig watch 重建（合約、送貨點都是新的 key）
function applyPlan(d) {
  d = d && typeof d === 'object' ? d : {}
  Object.assign(start, newPlace(d.start))
  endMode.value = d.endMode === 'start' ? 'start' : 'none'
  startFuel.value = { mode: d.startFuel?.mode === 'amount' ? 'amount' : 'pct',
    value: Number(d.startFuel?.value) >= 0 && d.startFuel?.value != null ? Number(d.startFuel.value) : null }
  commonStart.value = d.commonStart === true
  squads.splice(0, squads.length, ...(Array.isArray(d.squads) && d.squads.length ? d.squads : [{}])
    .slice(0, MAX_SQUADS).map(newSquad))
  contracts.splice(0, contracts.length, ...(Array.isArray(d.contracts) && d.contracts.length ? d.contracts : [{}])
    .slice(0, MAX_CONTRACTS).map(newContract))
  commonDrop.value = d.commonDrop === true
  commonDrops.splice(0, commonDrops.length, ...(Array.isArray(d.commonDrops) && d.commonDrops.length ? d.commonDrops : [{}])
    .slice(0, MAX_POINTS).map(newCommonDrop))
  result.value = null
  planError.value = ''
  showProblems.value = false
}

const base = useNavBase(props.fetcher)
const placeByIdMap = computed(() => new Map(base.places.value.map(p => [p.id, p])))
const placeOfId = id => (id ? placeByIdMap.value.get(id) || null : null)
watch(() => props.active, (on) => {
  if (!on) return
  if (!base.loaded.value) base.load()
  base.loadCommodities()
  base.loadCargoGrids()
}, { immediate: true })

// 貨物：從商品資料庫選（中文、英文、縮寫都能搜），也可以直接打字
const commodityLabel = c => (c.name_zh && c.name_zh !== c.name ? `${c.name_zh}（${c.name}）` : c.name)
async function searchCommodities(q) {
  const t = (q || '').trim().toLowerCase()
  const rows = base.commodities.value.filter(c => !t || c.name.toLowerCase().includes(t)
    || (c.name_zh || '').toLowerCase().includes(t) || (c.code || '').toLowerCase() === t)
  return rows.slice(0, 50)
}

const squadName = (sq, i) => sq.name.trim() || `小隊 ${i + 1}`
const contractName = (c, i) => c.name.trim() || `合約 ${i + 1}`


// 新的一項貨物：帶入上一項的取貨點（同一份合約常常是同一處取貨、送到好幾個地方）
function addItem(c) {
  const last = c.items[c.items.length - 1]
  c.items.push(newItem(last ? { pickups: last.pickups.map(pt => ({ place: plain(pt.place) })) } : {}))
}

// 有選地點的點；SCU 合計
const filledPoints = list => list.filter(pt => pt.place.id)
const sumScu = list => list.reduce((n, pt) => n + (Number(pt.scu) || 0), 0)
// SCU 規則跟後端一樣（src/models/haul.py 的 _item_points）：送貨點要填（只有一個送貨點、取貨點都有填時可省略）；
// 取貨點可以不填（每個取貨點都一定要去，沒填的平均分掉剩下的量），有填的一定拿完
const filled = pt => Number(pt.scu) > 0
// 共同送貨點時，SCU 留空的送貨點＝這項貨物不送那裡（至少要填一個；只有一個送貨點時照原規則）
// 下面都只算開關打開的點（onPickups／onDropoffs）
const dropsOf = (it) => {
  const drops = onDropoffs(it)
  return commonDrop.value && drops.some(filled) ? drops.filter(filled) : drops
}
function demandOf(it) {
  const drops = dropsOf(it), picks = onPickups(it)
  if (!drops.length || !picks.length) return null
  if (drops.every(filled)) return sumScu(drops)
  if (onDropoffs(it).length === 1 && picks.every(filled)) return sumScu(picks)
  return null
}
function autoScu(it, sideKey) {
  const picks = onPickups(it)
  if (sideKey === 'dropoffs') {
    return onDropoffs(it).length === 1 && picks.length && picks.every(filled) ? sumScu(picks) : null
  }
  if (picks.length > 1) return '未知'
  return demandOf(it)
}
function mismatch(it) {
  const demand = demandOf(it)
  if (demand == null) return false
  const picks = onPickups(it)
  const known = sumScu(picks.filter(filled))
  // 有沒填的取貨點時，有填的合計要比送貨少（沒填的點也要拿得到貨）
  return picks.every(filled) ? Math.abs(known - demand) > 1e-6 : known >= demand - 1e-6
}
function itemSummary(it) {
  const demand = demandOf(it)
  if (demand == null) return '— SCU'
  if (mismatch(it)) {
    const known = fmtNum(sumScu(onPickups(it).filter(filled)))
    return onPickups(it).every(filled) ? `取 ${known} ≠ 送 ${fmtNum(demand)} SCU` : `已填取貨 ${known} ≥ 送 ${fmtNum(demand)} SCU`
  }
  return `${fmtNum(demand)} SCU`
}

// 同名商品出現在別的合約（取貨、送貨都要分開）→ 那幾份合約的名稱
const cargoKey = text => {
  const t = (text || '').trim()
  const m = t.match(/[（(]([^（）()]+)[）)]$/)
  return (m ? m[1] : t).trim().toLowerCase()
}
const cargoContracts = computed(() => {
  const map = new Map()
  contracts.forEach((c, ci) => c.on && c.items.forEach((it) => {
    const key = cargoKey(it.cargo)
    if (!key) return
    if (!map.has(key)) map.set(key, new Set())
    map.get(key).add(ci)
  }))
  return map
})
function sameNameIn(it, ci) {
  const set = cargoContracts.value.get(cargoKey(it.cargo))
  return set ? [...set].filter(x => x !== ci).map(x => contractName(contracts[x], x)) : []
}

const filledContracts = computed(() => contracts
  .map((c, ci) => ({ on: c.on, name: contractName(c, ci),
    items: c.items.filter(it => !blankItem(it))
      .map(it => ({ cargo: it.cargo.trim(),
        pickups: filledPoints(onPickups(it)).map(pt => ({ place: pt.place.id, scu: numOrNull(pt.scu) })),
        dropoffs: filledPoints(dropsOf(it)).map(pt => ({ place: pt.place.id, scu: numOrNull(pt.scu) })) })) }))
  .filter(c => c.on && c.items.length)
  .map(({ on: _on, ...c }) => c))
const totalScu = computed(() => contracts.filter(c => c.on)
  .reduce((n, c) => n + c.items.reduce((m, it) => m + (demandOf(it) || 0), 0), 0))

// ── 沒填完的欄位：按「分析分配」時列出來並標紅框（bad 是欄位代號）──
// 整項空白的貨物（沒選地點、沒填 SCU、沒貨物名稱）直接略過，不算沒填
const blankItem = it => !it.cargo.trim() && it.pickups.every(pt => !pt.place.id && !filled(pt))
  && it.dropoffs.every(pt => (commonDrop.value || !pt.place.id) && !filled(pt))
// 每個小隊／合約各自的問題（[訊息, ...欄位代號]）：卡片、跳出視窗的「確定」、分析前的總檢查共用
function squadIssues(sq) {
  const out = []
  if (!sq.shipId) out.push(['未選船', `ship-${sq.key}`])
  if (usesOwnStart(sq) && !sq.start.id) out.push(['未選起點', `start-${sq.key}`])
  return out
}
// 全部合約都沒填 SCU（R6）：只知道要去哪些站，分析時改成把站點平均分給各隊，不檢查 SCU
const noScuMode = computed(() => {
  const pts = contracts.filter(c => c.on).flatMap(c => c.items.filter(it => !blankItem(it)).flatMap(it => [...onPickups(it), ...onDropoffs(it)]))
  return pts.length > 0 && !pts.some(filled)
})
function contractIssues(c, ci, { force = false } = {}) {
  const out = []
  if (!c.on && !force) return out
  c.items.forEach((it, ii) => {
    if (blankItem(it)) return
    const where = it.cargo.trim() || `貨物 ${ii + 1}`
    for (const side of SIDES) {
      if (!it[side.key].some(isOn)) {
        out.push([`${where}：${side.label}點都關掉了，至少開一個`])
        continue
      }
      if (locked(side)) continue
      it[side.key].forEach((pt, pi) => {
        if (isOn(pt) && !pt.place.id) out.push([`${where}：${side.label} ${pi + 1} 未選地點`, `place-${pt.key}`])
      })
    }
    if (!onPickups(it).length || !onDropoffs(it).length || noScuMode.value) return
    if (demandOf(it) == null && commonDrop.value && onDropoffs(it).length > 1) {
      out.push([`${where}：送貨 SCU 至少填一個`, ...onDropoffs(it).map(pt => `scu-${pt.key}`)])
    } else if (demandOf(it) == null) {
      it.dropoffs.forEach((pt, pi) => {
        if (isOn(pt) && !filled(pt)) out.push([`${where}：送貨 ${pi + 1} 未填 SCU`, `scu-${pt.key}`])
      })
    } else if (mismatch(it)) {
      out.push([`${where}：${itemSummary(it)}`, `item-${it.key}`, ...onPickups(it).filter(filled).map(pt => `scu-${pt.key}`)])
    }
  })
  if (force && !c.items.some(it => !blankItem(it))) out.push(['至少要填一項貨物'])
  return out
}
const squadProblems = (sq) => squadIssues(sq).map(x => x[0])
const contractProblems = (c, ci) => contractIssues(c, ci).map(x => x[0])
const problems = computed(() => {
  const list = [], bad = new Set(), tabs = new Set()
  const add = (tab, msg, ...keys) => { list.push(msg); tabs.add(tab); keys.forEach(k => bad.add(k)) }
  if (squads.some(s => !usesOwnStart(s)) && !start.id) add('route', '共同起點：未選地點', 'start')
  squads.forEach((sq, i) => squadIssues(sq).forEach(([msg, ...keys]) => add('squads', `${squadName(sq, i)}：${msg}`, ...keys)))
  let items = 0
  contracts.forEach((c, ci) => {
    if (c.on) items += c.items.filter(it => !blankItem(it)).length
    contractIssues(c, ci).forEach(([msg, ...keys]) => add('contracts', `${contractName(c, ci)} › ${msg}`, ...keys))
  })
  if (!items) add('contracts', contracts.some(c => c.on) ? '合約：至少要填一項貨物' : '合約：全部都關掉了，至少開一份')
  else if (commonDrop.value) {
    commonDrops.forEach((cd, di) => {
      if (cd.on && !cd.place.id) add('route', `共同送貨點 ${di + 1}：未選地點`, `cdrop-${cd.key}`)
    })
  }
  return { list, bad, tabs }
})
const tabHasProblem = key => problems.value.tabs.has(key)
const showProblems = ref(false)
const isBad = key => showProblems.value && problems.value.bad.has(key)

// ── 三個分頁（R1）與小隊／合約的新增・編輯視窗（R2、R3）──
const placeName = p => (p?.id && placeOfId(p.id) ? placeLabel(placeOfId(p.id)) : (p?.text || ''))
const shipText = sq => sq.shipText || ''
// 卡片上的貨物路線：取貨點 → 送貨點（多個時只列第一個＋還有幾個）
function routeText(it) {
  const names = list => list.filter(pt => pt.place.id || pt.place.text).map(pt => placeName(pt.place))
  const short = list => (list.length ? `${list[0]}${list.length > 1 ? ` 等 ${list.length} 處` : ''}` : '未選')
  return `${short(names(onPickups(it)))} → ${short(names(onDropoffs(it)))}`
}
// 視窗裡編輯的就是清單上那一筆（共同送貨點的連動照常）：新增＝先加進清單，取消就拿掉；編輯＝先存一份，取消就還原
const sqEdit = ref(null)
const cEdit = ref(null)
const squadSnap = sq => ({ name: sq.name, shipId: sq.shipId, shipText: sq.shipText, qdId: sq.qdId, ownStart: sq.ownStart,
  start: plain(sq.start), mine: sq.mine })
const contractSnap = c => ({ name: c.name, on: c.on, items: c.items.map(it => ({ cargo: it.cargo, maxBox: it.maxBox,
  pickups: it.pickups.map(savePoint), dropoffs: it.dropoffs.map(savePoint) })) })
function addSquad() {
  if (squads.length >= MAX_SQUADS) return
  squads.push(newSquad({ mine: !squads.some(s => s.mine) }))
  sqEdit.value = { index: squads.length - 1, isNew: true, snap: null, errors: [] }
}
function editSquad(i) { sqEdit.value = { index: i, isNew: false, snap: squadSnap(squads[i]), errors: [] } }
function cancelSquad() {
  const e = sqEdit.value
  if (!e) return
  sqEdit.value = null
  if (e.isNew) squads.splice(e.index, 1)
  else if (squads[e.index]) {
    const { start: st, ...rest } = e.snap
    Object.assign(squads[e.index], rest)
    Object.assign(squads[e.index].start, st)
  }
}
function confirmSquad() {
  const e = sqEdit.value
  const sq = squads[e.index]
  const errors = squadIssues(sq).map(x => x[0])
  if (errors.length) {
    e.errors = errors
    return
  }
  sqEdit.value = null
  toast(e.isNew ? `已新增${squadName(sq, e.index)}` : `已更新${squadName(sq, e.index)}`)
}
function addContract() {
  if (contracts.length >= MAX_CONTRACTS) return
  contracts.push(newContract())
  cEdit.value = { index: contracts.length - 1, isNew: true, snap: null, errors: [] }
}
function editContract(ci) { cEdit.value = { index: ci, isNew: false, snap: contractSnap(contracts[ci]), errors: [] } }
function cancelContract() {
  const e = cEdit.value
  if (!e) return
  cEdit.value = null
  if (e.isNew) contracts.splice(e.index, 1)
  else if (contracts[e.index]) contracts.splice(e.index, 1, newContract(e.snap))
}
// 交貨預設跟貨物量一樣（R5）：取貨點都填了 SCU、送貨點都沒填時，按「確定」把取貨合計平均分到開著的送貨點（整數平均）
function fillDropScu(c) {
  if (commonDrop.value) return
  for (const it of c.items) {
    const picks = onPickups(it), drops = onDropoffs(it)
    if (!picks.length || !drops.length || !picks.every(filled) || drops.some(filled)) continue
    const total = sumScu(picks)
    const n = drops.length
    const base = Number.isInteger(total) ? Math.floor(total / n) : total / n
    let extra = Number.isInteger(total) ? total - base * n : 0
    drops.forEach((pt) => { pt.scu = base + (extra > 0 ? 1 : 0); extra -= 1 })
  }
}
function confirmContract() {
  const e = cEdit.value
  const c = contracts[e.index]
  fillDropScu(c)
  const errors = contractIssues(c, e.index, { force: true }).map(x => x[0])
  if (errors.length) {
    e.errors = errors
    return
  }
  cEdit.value = null
  toast(e.isNew ? `已新增${contractName(c, e.index)}` : `已更新${contractName(c, e.index)}`)
}

// ── 分析 ─────────────────────────────────────────────────
const planning = ref(false)
const planError = ref('')
const result = ref(null)
const planKey = ref('time')
const squadIndex = ref(0)

// ── 航段表：已去過（每個方案、每隊各自記）、拖拉調整順序後重算那一隊 ──
const visitedMap = reactive({})
const visitedOf = sq => visitedMap[`${planKey.value}-${sq.index}`] || []
const setVisitedOf = (sq, v) => { visitedMap[`${planKey.value}-${sq.index}`] = v }
// ── 貨物規劃（可選，開關記在這台瀏覽器）：每個方案、每隊各自的每站裝卸（見 RouteLegsTable 的 seedFromActions） ──
const cargoMap = reactive({})
const cargoOf = sq => cargoMap[`${planKey.value}-${sq.index}`] || {}
const setCargoOf = (sq, v) => { cargoMap[`${planKey.value}-${sq.index}`] = v }
// 最大貨櫃：分析當下記下「第幾份合約＋貨物名稱 → 最大貨櫃」（後端動作的 contract 是送出去的合約序號）
let maxBoxTable = new Map()
const crateKey = (ci, name) => `${ci}|${(name || '').trim().toLowerCase()}`
const maxCrateOf = a => maxBoxTable.get(crateKey(a.contract, a.item_name)) || 32
const reordering = ref(false)
const reorderError = ref('')
let resultEndMode = 'none'
let resultStartFuel = null

// 一隊目前航線的出發條件：起點、最後回去的地點、起始油量、出發時貨艙裡已有的貨（中途重新規劃後會變）
function ctxOf(sq) {
  return sq.ctx || { start: sq.start.id, end: resultEndMode === 'start' ? sq.start.id : '',
    fuel: resultStartFuel, onboard: [] }
}
// 航段 → 後端的站（取貨／送貨／途經）
const stepOf = l => (l.action === 'stop' ? { place: l.to.id, kind: 'stop' } : {
  place: l.to.id, kind: l.action, scu: l.scu, cargo: l.cargo, contract: l.contract, contract_name: l.contract_name,
  item: l.item, item_name: l.item_name, item_named: l.item_named, ...(l.scu_unknown ? { scu_unknown: true } : {}) })
const isStep = l => ['pickup', 'dropoff', 'stop'].includes(l.action)

async function reorder(sq, legs) {
  reordering.value = true
  reorderError.value = ''
  const ctx = ctxOf(sq)
  const res = await props.fetcher('/starmap/nav/sequence', {
    method: 'POST',
    body: JSON.stringify({ start: ctx.start, end: ctx.end, ship: sq.ship.id, quantum_drive: sq.ship.qd_uuid,
      name: sq.name, steps: legs.filter(isStep).map(stepOf), start_fuel: ctx.fuel, onboard: ctx.onboard }),
  })
  const body = res ? await res.json().catch(() => null) : null
  reordering.value = false
  if (!res?.ok || !body?.success) {
    reorderError.value = body?.message || '重新計算失敗。'
    return
  }
  sq.plan = body.data.plan
  sq.edited = true
  recomputeTotals(current.value)
}

// 中途重新規劃：從目前位置出發，還沒做的取貨／送貨＋還沒去的插入站＋新插入的站重新排
async function replan(sq, p) {
  const ctx = ctxOf(sq)
  // 貨艙裡現在有的：原本就在的＋已經取過的趟（用 cargo 號碼配對），量＝這趟還沒送的合計
  // （收集任務的取貨量不知道、送貨可能好幾個點，所以看還剩多少要送，不看取了多少）
  const left = new Map()
  for (const l of p.remaining) {
    if (l.action === 'dropoff') left.set(String(l.cargo), (left.get(String(l.cargo)) || 0) + (l.scu || 0))
  }
  const byCargo = new Map()
  for (const o of [...ctx.onboard, ...p.done.filter(l => l.action === 'pickup')]) {
    byCargo.set(String(o.cargo), { cargo: o.cargo, contract: o.contract, item: o.item, item_name: o.item_name })
  }
  const onboard = [...byCargo.entries()].filter(([c]) => left.get(c) > 0)
    .map(([c, o]) => ({ ...o, scu: left.get(c) }))
  const steps = p.remaining.filter(l => l.action === 'pickup' || l.action === 'dropoff').map(stepOf)
  const stops = [...new Set([...p.remaining.filter(l => l.action === 'stop').map(l => l.to.id), ...(p.inserts || [])])]
  const fuel = p.fuel != null ? { mode: 'amount', value: p.fuel } : ctx.fuel
  reordering.value = true
  reorderError.value = ''
  const res = await props.fetcher('/starmap/nav/replan', {
    method: 'POST',
    body: JSON.stringify({ start: p.current.id, end: ctx.end, ship: sq.ship.id, quantum_drive: sq.ship.qd_uuid,
      name: sq.name, steps, onboard: onboard.map(o => String(o.cargo)), stops, start_fuel: fuel }),
  })
  const body = res ? await res.json().catch(() => null) : null
  reordering.value = false
  if (!res?.ok || !body?.success) {
    reorderError.value = body?.message || '重新規劃失敗。'
    return
  }
  sq.plan = body.data.plan
  sq.ctx = { start: p.current.id, end: ctx.end, fuel, onboard, replanned: true }
  sq.edited = false
  setVisitedOf(sq, [])
  recomputeTotals(current.value)
}

// 某一隊的航線改了：重算這個方案的合計
function recomputeTotals(p) {
  const plans = p.squads.map(s => s.plan).filter(Boolean)
  const times = plans.map(x => x.totals.time)
  const fuels = plans.map(x => x.totals.fuel)
  p.totals = { makespan: times.length ? Math.max(...times) : 0, time: times.reduce((a, b) => a + b, 0),
    fuel: fuels.some(f => f == null) ? null : fuels.reduce((a, b) => a + b, 0),
    distance: plans.reduce((a, x) => a + x.totals.distance, 0),
    refuels: plans.reduce((a, x) => a + (x.refuel_stops?.length || 0), 0) }
  p.warnings = [...new Set(plans.flatMap(x => x.warnings))].sort()
  p.same_as = null
}

async function plan() {
  if (problems.value.list.length) {
    showProblems.value = true
    // 有問題的是小隊或合約：切到那個分頁（卡片上會標出來）；在航線規劃這頁的捲到第一個沒填的欄位
    const tab = SECTIONS.find(t => problems.value.tabs.has(t.key))?.key
    if (tab && tab !== 'route') section.value = tab
    nextTick(() => document.querySelector('.cp-card--bad, .cp-invalid')?.scrollIntoView({ block: 'center', behavior: scrollBehavior() }))
    return
  }
  showProblems.value = false
  planning.value = true
  planError.value = ''
  reorderError.value = ''
  Object.keys(visitedMap).forEach(k => delete visitedMap[k])
  Object.keys(cargoMap).forEach(k => delete cargoMap[k])
  maxBoxTable = new Map(contracts.filter(c => c.on && c.items.some(it => !blankItem(it)))
    .flatMap((c, ci) => c.items.filter(it => !blankItem(it)).map(it => [crateKey(ci, it.cargo), it.maxBox || 32])))
  resultEndMode = endMode.value
  resultStartFuel = fuelParam()
  const res = await props.fetcher('/starmap/nav/contracts', {
    method: 'POST',
    body: JSON.stringify({
      start: commonStart.value ? start.id : '',
      end_mode: endMode.value,
      start_fuel: resultStartFuel,
      squads: squads.map((s, i) => ({ name: squadName(s, i), ship: s.shipId, quantum_drive: s.qdId,
        start: usesOwnStart(s) ? s.start.id : '' })),
      contracts: filledContracts.value,
    }),
  })
  const body = res ? await res.json().catch(() => null) : null
  planning.value = false
  if (!res?.ok || !body?.success) {
    result.value = null
    planError.value = body?.message || '分析失敗。'
    return
  }
  result.value = body.data
  if (!result.value.plans.some(p => p.key === planKey.value)) planKey.value = result.value.plans[0]?.key
  const busy = current.value?.squads.find(s => s.plan)
  squadIndex.value = busy ? busy.index : 0
}

function clearForm() {
  Object.assign(start, newPlace())
  endMode.value = 'none'
  contracts.splice(0, contracts.length, newContract())
  commonDrops.splice(0, commonDrops.length, newCommonDrop())
  result.value = null
  planError.value = ''
}

const current = computed(() => result.value?.plans.find(p => p.key === planKey.value) || null)
const squad = computed(() => current.value?.squads[squadIndex.value] || null)
const planLabel = key => result.value?.plans.find(p => p.key === key)?.label || key
</script>

<style scoped>
.cp-box { border: 1px solid var(--sf-border); border-radius: .5rem; padding: .75rem; }
/* 小隊／合約卡片（R3）：寬螢幕自動多欄 */
.cp-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: .75rem; }
.cp-card { display: flex; flex-direction: column; min-width: 0; }
.cp-card--bad { border-color: rgba(var(--bs-warning-rgb), .8); }
.cp-card__head { display: flex; align-items: center; gap: .5rem; margin-bottom: .5rem; min-width: 0; }
.cp-card__title { font-weight: 700; font-size: var(--sf-fs-md); color: var(--sf-text-strong); overflow-wrap: anywhere; }
.cp-card__facts { display: grid; grid-template-columns: auto 1fr; gap: .15rem .6rem; margin: 0 0 .5rem; font-size: var(--sf-fs-sm); }
.cp-card__facts dt { color: var(--sf-text-muted); font-weight: 600; }
.cp-card__facts dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
.cp-card__items { list-style: none; margin: 0 0 .5rem; padding: 0; font-size: var(--sf-fs-sm); }
.cp-card__items li + li { margin-top: .35rem; }
.cp-card__actions { display: flex; flex-wrap: wrap; gap: .4rem; justify-content: flex-end; margin-top: auto; }
.cp-tab-count { margin-left: .3rem; font-size: var(--sf-fs-xs); opacity: .8; }
/* 小隊、合約用不同底色和左邊色條區分 */
.cp-box--squad {
  background: rgba(var(--sf-accent-2-rgb), .08);
  border-color: rgba(var(--sf-accent-2-rgb), .35);
  border-left: 4px solid var(--sf-accent-2);
}
.cp-box--contract {
  background: rgba(var(--sf-accent-rgb), .07);
  border-color: rgba(var(--sf-accent-rgb), .35);
  border-left: 4px solid var(--sf-accent);
}
.cp-section-title { font-weight: 600; }
.cp-section-title--squad { color: var(--sf-accent-2-text, var(--sf-accent-2)); }
.cp-section-title--contract { color: var(--sf-accent-text, var(--sf-accent)); }
.cp-item { background: var(--sf-panel); border: 1px solid var(--sf-border); border-radius: .5rem; padding: .5rem; }
.cp-index { min-width: 1.5rem; text-align: center; color: var(--sf-text-muted); }
.cp-switch { padding-left: 2.5em; }
.cp-switch .form-check-input { width: 2.2em; height: 1.2em; cursor: pointer; }
/* 關掉的點：變淡（開關本身保持清楚） */
.cp-point--off > :not(.cp-switch) { opacity: .45; }
/* 關掉的合約：只留標題列、變淡 */
.cp-off { opacity: .6; }
/* 小隊：標題列（編號徽章＋隊名）與欄位標題 */
.cp-squad-head { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem .75rem; margin-bottom: .6rem;
  padding-bottom: .5rem; border-bottom: 1px solid rgba(var(--sf-accent-2-rgb), .3); }
.cp-squad-no { display: inline-flex; align-items: center; justify-content: center; width: 1.9rem; height: 1.9rem;
  border-radius: 50%; background: var(--sf-accent-2); color: #0b1020; font-weight: 700; flex: 0 0 auto; }
.cp-squad-name { flex: 1 1 10rem; max-width: 16rem; font-weight: 600; }
.cp-field-label { display: block; margin: .25rem 0 .3rem; font-weight: 600; color: var(--sf-accent-2-text, var(--sf-accent-2)); }
/* 取貨點／送貨點：標題列在上（加點、依星系填入），每個點一列 */
.cp-side { margin-top: .5rem; }
.cp-side-head { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem .5rem; margin-bottom: .35rem; }
.cp-side-label { min-width: 4rem; font-weight: 600; }
.cp-side-label--pickups { color: var(--sf-accent-text, var(--sf-accent)); }
.cp-side-label--dropoffs { color: var(--bs-success); }
/* 每個點一列（跟航線規劃的站點同一種排法）：地點只佔需要的寬度，中間淡虛線，右邊 SCU、刪除對齊；滑過整列反白 */
.cp-point { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem .5rem; margin: 0 -.3rem .2rem; padding: .2rem .3rem; border-radius: .4rem; }
.cp-point:hover { background: rgba(var(--sf-accent-rgb), .07); }
.cp-point__place { flex: 0 1 auto; min-width: 0; max-width: 65%; }
/* 還在選地點（地點選擇器）時佔滿 */
.cp-point__place:has(.place-picker) { flex: 1 1 18rem; max-width: none; }
.cp-mid { flex: 1 1 1rem; min-width: 1rem; align-self: center; border-bottom: 1px dashed var(--sf-border); opacity: .7; }
.cp-del-gap { flex: 0 0 auto; width: 2.35rem; }
/* 起點選好後只佔名稱的寬度 */
.ps-show.cp-fit { display: inline-flex; max-width: 100%; }
.cp-path { color: var(--sf-text-muted); }
.cp-invalid :deep(.ps-show) { border-color: var(--bs-danger); }
@media (max-width: 767.98px) {
  .cp-point__place { flex: 1 1 calc(100% - 6rem); max-width: none; }
  .cp-mid { display: none; }
  .cp-point__scu { margin-left: auto; }
}
.cp-point__scu { flex: 0 0 9rem; width: 9rem; }
.cp-muted { color: var(--sf-text-muted); }
.cp-common-place { display: flex; flex-wrap: wrap; align-items: baseline; gap: .1rem .6rem; padding: .25rem .5rem;
  border: 1px solid var(--sf-border); border-radius: .375rem; background: var(--sf-chip-bg); }
.cp-fill { padding: .5rem; border: 1px solid var(--sf-border); border-radius: .375rem; }
/* 沒填完的欄位：紅框 */
.cp-invalid :deep(.form-control) {
  border-color: var(--bs-danger) !important;
  box-shadow: 0 0 0 .15rem rgba(var(--bs-danger-rgb), .25);
}
.cp-cargo { flex: 1 1 14rem; max-width: 22rem; }
.cp-scu { max-width: 9rem; }
.cp-maxbox { flex: 0 0 auto; width: auto; }
</style>
