// 共用的日期時間／數字格式（docs/優化檢查-2026-12-13.md C2）。美金見 utils/shipPrices.js 的 usd()。
// 測試：node src/utils/format.test.mjs

const ISO_NO_TZ = /^\d{4}-\d{2}-\d{2}T[\d:.]+$/
const pad = n => String(n).padStart(2, '0')

/**
 * 日期時間 → 「2026/12/13 10:28:00」（zh-TW、24 小時制、瀏覽器時區）。
 * empty：沒有值時回傳的文字；utc：後端給的 ISO 沒帶時區時當成 UTC（補 Z）。
 * 解析不了時原樣回傳文字。
 */
export function dateTime(v, { empty = '', utc = false } = {}) {
  if (!v) return empty
  const d = new Date(utc && typeof v === 'string' && ISO_NO_TZ.test(v) ? `${v}Z` : v)
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString('zh-TW', { hour12: false })
}

/** 日期 → 「2026-12-13」（瀏覽器時區）；沒有值或解析不了時回傳 fallback */
export function ymd(v, fallback = '') {
  if (v == null || v === '') return fallback
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? fallback : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** 整數加千分位 → 「12,345」（zh-TW） */
export const int = n => Number(n).toLocaleString('zh-TW')
