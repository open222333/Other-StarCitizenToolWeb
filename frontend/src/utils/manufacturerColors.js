// 船廠代表色（待辦 K1／K4）：GET /item/manufacturer-colors（公開，後台「系統設定」可改）整站載一次。
// 每家一個主色，用在列出廠商的地方（components/MfrTag.vue 的色點、配裝船卡左側色條），其他顏色照網站主題。
// 對應：先比廠商代碼（manufacturer_code，大小寫不分），對不到再比英文全名。
import { reactive } from 'vue'
import { getJson } from '@/utils/getJson'

export const mfrColors = reactive({ list: [], loaded: false })
let pending = null

export function loadManufacturerColors(fetcher = (...a) => fetch(...a)) {
  if (mfrColors.loaded) return Promise.resolve(mfrColors)
  if (!pending) {
    pending = getJson(fetcher, '/item/manufacturer-colors', undefined, '').then(({ ok, data }) => {
      if (ok) Object.assign(mfrColors, { list: data.colors || [], loaded: true })
      else pending = null
      return mfrColors
    }).catch(() => { pending = null; return mfrColors })
  }
  return pending
}

/** 後台存檔後直接換成新的（不用重新整理） */
export function setManufacturerColors(list) {
  Object.assign(mfrColors, { list: Array.isArray(list) ? list : [], loaded: true })
}

/** 廠商 → { hex, label, role }；對不到回 null */
export function mfrColor(name, code) {
  const c = (code || '').trim().toUpperCase()
  const n = (name || '').trim().toLowerCase()
  if (!c && !n) return null
  return mfrColors.list.find(x => (c && x.code && x.code.toUpperCase() === c))
    || mfrColors.list.find(x => n && (x.names || []).some(m => m.toLowerCase() === n))
    || null
}

/** 相對亮度（WCAG）：深色的代表色在深色底上要加淺色外框才看得到 */
export function hexLuminance(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || '')
  if (!m) return 0
  const v = [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16) / 255)
    .map(x => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
  return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
}
/** 兩個顏色的對比（1～21） */
export function hexContrast(a, b) {
  const [x, y] = [hexLuminance(a), hexLuminance(b)].sort((p, q) => q - p)
  return (x + 0.05) / (y + 0.05)
}
