import assert from 'node:assert/strict'
import test from 'node:test'
import { buyStops, mergeOffers, resolveBuyStops } from './buyPlaces.js'
import { parsePlanFile, wrapPlan } from './planFile.js'

const area18 = { name: 'Astro Armada', star_system: 'Stanton', planet: 'ArcCorp', place: 'Area18', location: ['Stanton', 'ArcCorp', 'Area18'] }
const ruin = { name: 'Shop', star_system: 'Pyro', planet: 'Pyro VI', place: 'Ruin Station', location: ['Pyro', 'Pyro VI', 'Ruin Station'] }
const places = [{ id: 'x', name: 'Area18', system: 'Other' }, { id: 'a', name: 'Area18', name_zh: '18 區', system: 'Stanton' }]

test('匯出：同一個地點合成一站，同名留便宜的', () => {
  const stops = buyStops([{ terminal: area18, name: 'Cutlass', price: 20 }, { terminal: { ...area18, name: 'B' }, name: 'Cutlass', price: 10 },
    { terminal: area18, name: 'Nox', price: 5 }, { terminal: ruin, name: 'Cutlass', price: 30 }])
  assert.deepEqual(stops, [{ text: 'Area18', system: 'Stanton', offers: [{ name: 'Cutlass', price: 10 }, { name: 'Nox', price: 5 }] },
    { text: 'Ruin Station', system: 'Pyro', offers: [{ name: 'Cutlass', price: 30 }] }])
  // 匯入：同名的看星系；對不到的列出來
  const file = parsePlanFile(JSON.stringify(wrapPlan('places', { stops })), 'route')
  assert.equal(file.places, true)
  assert.deepEqual(resolveBuyStops(file.data, places), {
    stops: [{ id: 'a', text: '18 區（Area18）', offers: stops[0].offers }], missing: ['Ruin Station'] })
  assert.match(parsePlanFile(JSON.stringify(wrapPlan('places', { stops })), 'contracts').error, /航線規劃/)
})

test('再匯入一次：同名的換成新的價格，其他保留；壞資料略過', () => {
  assert.deepEqual(mergeOffers([{ name: 'A', price: 1 }, { name: 'B', price: 2 }], [{ name: 'A', price: 9 }, null, { price: 3 }]),
    [{ name: 'A', price: 9 }, { name: 'B', price: 2 }])
  assert.deepEqual(resolveBuyStops({ stops: [null, {}, 3] }, places), { stops: [], missing: [] })
})
