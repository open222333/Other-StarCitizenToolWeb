import assert from 'node:assert/strict'
import test from 'node:test'
import { buyAreaCount, buyAreaFromUrl, buyAreaParams, buyAreaToUrl, emptyBuyArea } from './buyArea.js'

test('購買地點條件：空的、計數、API 參數、網址來回', () => {
  assert.deepEqual(emptyBuyArea(), { systems: [], planets: [], places: [] })
  const area = { systems: ['Stanton'], planets: [], places: ['Area18', 'Lorville'] }
  assert.equal(buyAreaCount(area), 3)
  assert.equal(buyAreaCount(undefined), 0)
  assert.deepEqual(buyAreaParams(area), { buy_system: ['Stanton'], buy_planet: [], buy_place: ['Area18', 'Lorville'] })
  assert.deepEqual(buyAreaFromUrl(buyAreaToUrl(area), v => v), area)
})
