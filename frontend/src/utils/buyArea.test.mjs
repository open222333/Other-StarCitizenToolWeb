import assert from 'node:assert/strict'
import test from 'node:test'
import { buyAreaCount, buyAreaFromUrl, buyAreaParams, buyAreaToUrl, emptyBuyArea } from './buyArea.js'

test('購買地點條件：空的、計數、API 參數、網址來回', () => {
  assert.deepEqual(emptyBuyArea(), { systems: [], planets: [], places: [], only: false })
  const area = { systems: ['Stanton'], planets: [], places: ['Area18', 'Lorville'], only: false }
  assert.equal(buyAreaCount(area), 3)
  assert.equal(buyAreaCount(undefined), 0)
  assert.deepEqual(buyAreaParams(area), { buy_system: ['Stanton'], buy_planet: [], buy_place: ['Area18', 'Lorville'], buy_only: [] })
  assert.deepEqual(buyAreaFromUrl(buyAreaToUrl(area), v => v), area)
  // 只有這裡買得到：算一個條件；沒選地點時不帶
  const only = { ...area, only: true }
  assert.equal(buyAreaCount(only), 4)
  assert.deepEqual(buyAreaParams(only).buy_only, ['1'])
  assert.deepEqual(buyAreaFromUrl(buyAreaToUrl(only), v => v), only)
  assert.equal(buyAreaCount({ ...emptyBuyArea(), only: true }), 0)
})
