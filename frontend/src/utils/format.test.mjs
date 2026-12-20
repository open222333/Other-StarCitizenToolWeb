// node src/utils/format.test.mjs
import assert from 'node:assert/strict'
import { dateTime, int, usd, ymd } from './format.js'

assert.equal(dateTime(''), '')
assert.equal(dateTime(null, { empty: '—' }), '—')
assert.equal(dateTime('not a date'), 'not a date')
const local = new Date(2026, 11, 13, 10, 28, 5)
assert.equal(dateTime(local.toISOString()), local.toLocaleString('zh-TW', { hour12: false }))
// utc：沒帶時區的 ISO 補 Z
const utcIso = '2026-12-13T01:28:05'
assert.equal(dateTime(utcIso, { utc: true }), new Date(`${utcIso}Z`).toLocaleString('zh-TW', { hour12: false }))
assert.equal(dateTime(utcIso), new Date(utcIso).toLocaleString('zh-TW', { hour12: false }))

assert.equal(ymd(local), '2026-12-13')
assert.equal(ymd(local.getTime()), '2026-12-13')
assert.equal(ymd(''), '')
assert.equal(ymd(undefined, '—'), '—')
assert.equal(ymd('bad', '—'), '—')
assert.equal(int(12345), '12,345')
assert.equal(int('800'), '800')
assert.equal(usd(1234.5), '$1,234.5')
assert.equal(usd('45'), '$45')
assert.equal(usd(0), '—', '官網價 0 代表沒有價格')
assert.equal(usd(null), '—')
assert.equal(usd(''), '—')
console.log('format.test ok')
