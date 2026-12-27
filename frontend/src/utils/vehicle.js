import { loadTranslationDomain, translate } from '@/utils/translations'

// 載具（太空船／地面載具／懸浮載具）顯示用的小工具，艦隊登記頁與「查詢 ›
// 持有船艦」共用。類型的判斷在後端（src/models/item.py 的 vehicle_type_of），
// 每筆回傳都帶 vehicle_type，前端只負責把代碼翻成中文。

export const VEHICLE_TYPE_LABELS = {
  ship:    '太空船',
  ground:  '地面載具',
  gravlev: '懸浮載具',
}

export function vehicleTypeLabel(type) {
  return VEHICLE_TYPE_LABELS[type] || type || '—'
}

/** 尺寸直接顯示遊戲資料的 size_class 數字（1～6，Vanduul 母艦是 10）。
 *  刻意不自己對應成「小型／中型」——官方各處的尺寸分級名稱並不一致，
 *  自己取名反而會跟玩家在遊戲裡看到的對不起來。 */
export function vehicleSizeLabel(size) {
  return size === null || size === undefined || size === '' ? '—' : `尺寸 ${size}`
}

/** 角色顯示「中文（English）」；翻譯包查不到中文就只顯示英文。
 *  role_zh 由後端查表補上（src/sc_zh.py 的 vehicle_role_zh）。 */
export function vehicleRoleLabel(role, roleZh) {
  const en = (role || '').trim()
  const zh = (roleZh || '').trim()
  if (!en) return '—'
  return zh ? `${zh}（${en}）` : en
}

/** 載具名稱顯示「中文（English）」（中文為主），給單行文字（例如自動完成候選）用。 */
export function vehicleNameLabel(name, nameZh) {
  const en = (name || '').trim()
  const zh = (nameZh || '').trim()
  return zh && zh !== en ? `${zh}（${en}）` : en
}

/** 廠商中文（翻譯包以代碼為 key：manufacturer_Name<代碼>），查不到回 ''。第一次用到時載入整份對照。 */
export function manufacturerZh(name, code) {
  loadTranslationDomain('manufacturer')
  const c = (code || '').trim().toUpperCase()
  return (c && translate('manufacturer', c)) || ''
}

/** 廠商顯示「中文（英文全名）」；沒有中文時「全名（代碼）」，只有代碼時單獨顯示代碼。 */
export function manufacturerLabel(name, code) {
  const n = (name || '').trim()
  const c = (code || '').trim()
  const zh = manufacturerZh(n, c)
  if (zh) return `${zh}（${n || c}）`
  if (n && c && n !== c) return `${n}（${c}）`
  return n || c || '—'
}

/** 表格欄位用的短版：有中文只顯示中文（英文全名放 title 提示），沒有中文顯示英文全名或代碼。 */
export function manufacturerShort(name, code) {
  return manufacturerZh(name, code) || (name || '').trim() || (code || '').trim() || '—'
}

/** 貨艙容量（SCU），沒有貨艙顯示 — */
export function scuLabel(scu) {
  return scu ? `${Math.round(scu).toLocaleString('en-US')} SCU` : '—'
}


// 船艦角色分組在 utils/vehicleRole.js（純函式，node 測試能直接載入）
export { ROLE_GROUPS, ROLE_OTHER_GROUP, groupRoleOptions, vehicleRoleGroup } from './vehicleRole.js'

/** 船體數值的「配件尺寸」（GET /item/vehicles/<uuid>/stats 的 component_sizes，src/models/loadout.py）：
 *  分區順序與名稱（跟後端 SIZE_SECTIONS 一致），以及一區的尺寸文字「S3 ×2、S2 ×4」 */
export const COMPONENT_SIZE_SECTIONS = [
  ['pilot', '駕駛武器'], ['manned', '有人砲塔武器'], ['remote', '遙控砲塔武器'], ['pdc', '點防禦'],
  ['missile', '飛彈架'], ['missiles', '飛彈'], ['shield', '護盾'], ['power', '發電機'],
  ['cooler', '冷卻器'], ['quantum', '量子引擎'], ['radar', '雷達'],
]
export function componentSizesText(sizes) {
  return (sizes || []).map(s => `S${s.size} ×${s.count}`).join('、')
}
