import assert from 'node:assert/strict'
import { parsePlanFile, planExample, planFileName, planStr, resolveNames, stripNulls, wrapPlan } from './planFile.js'
const data = { start: { id: 'a', text: 'A' }, stops: [] }
const text = JSON.stringify(wrapPlan('route', data, new Date(2026, 11, 24, 9, 5)))
assert.deepEqual(parsePlanFile(text, 'route'), { ok: true, data })
assert.deepEqual(parsePlanFile('\uFEFF' + text, 'route'), { ok: true, data }, 'BOM 也能讀')
assert.match(parsePlanFile(text, 'contracts').error, /航線規劃/, '拿航線規劃的檔案匯入合約分配要擋')
assert.deepEqual(parsePlanFile(JSON.stringify(data), 'contracts'), { ok: true, data }, '沒有外層的快照照收')
assert.equal(parsePlanFile('{oops', 'route').ok, false)
assert.equal(parsePlanFile('[1,2]', 'route').ok, false)
assert.equal(parsePlanFile('null', 'route').ok, false)
assert.equal(parsePlanFile(JSON.stringify({ kind: 'route', data: 3 }), 'route').ok, false)
assert.match(parsePlanFile(JSON.stringify({ kind: 'x', data: {} }), 'route').error, /不是這個頁面/)
assert.equal(planFileName('contracts', new Date(2026, 0, 2, 3, 4)), 'contract-plan-20260102-0304.json')
assert.deepEqual(stripNulls({ a: null, b: [null, { c: null, d: 1 }], e: 'x' }), { b: [{ d: 1 }], e: 'x' })
assert.deepEqual(parsePlanFile(JSON.stringify({ kind: 'route', data: { start: null, stops: [null] } }), 'route').data, { stops: [] })
assert.deepEqual([planStr('a'), planStr(3), planStr({}), planStr(null), planStr(NaN)], ['a', '3', '', '', ''])
// 名稱對應
{
  const places = [{ id: 'p1', name: 'Lorville', name_zh: '羅威爾' }, { id: 'p2', name: 'Area18' }, { id: 'p3', name: 'New Babbage', name_zh: '新巴貝奇' }]
  const ships = [{ id: 's1', name: 'Drake Caterpillar' }, { id: 's2', name: 'Freelancer MAX' }]
  const d = { start: { text: 'lorville' }, stops: [{ text: '新巴貝奇（New Babbage）' }, { text: 'Nowhere' }, { id: 'keep', text: 'x' }],
    shipText: 'freelancer  max', startCargo: [{ action: 'load', item: 'Gold', scu: 1 }] }
  const r = resolveNames(d, { places, ships })
  assert.deepEqual(r.missing, ['Nowhere'])
  assert.deepEqual(d.start, { text: '羅威爾（Lorville）', id: 'p1' })
  assert.equal(d.stops[0].id, 'p3'); assert.equal(d.stops[2].id, 'keep'); assert.equal(d.shipId, 's2')
  // 範例：挑得到的名稱全部對得上
  for (const kind of ['route', 'contracts']) {
    const ex = JSON.parse(JSON.stringify(planExample(kind, { places, ships })))
    assert.deepEqual(resolveNames(ex, { places, ships }).missing, [], kind)
  }
  assert.equal(planExample('contracts', { places, ships }).squads[0].shipText, 'Drake Caterpillar')
  assert.equal(planExample('route').start.text, 'Lorville', '清單是空的也有範例')
  // 貨物：對到商品換成「中文（英文）」，對不到照原文、不算 missing
  const commodities = [{ name: 'Gold', name_zh: '金' }, { name: 'Agricium', name_zh: '農業礦' }]
  const c = { contracts: [{ items: [{ cargo: 'gold', pickups: [], dropoffs: [] }, { cargo: '自訂貨', pickups: [], dropoffs: [] }] }],
    stops: [{ text: 'Area18', cargo: [{ action: 'load', item: 'AGRICIUM', scu: 4 }] }] }
  assert.deepEqual(resolveNames(c, { places, commodities }).missing, [])
  assert.equal(c.contracts[0].items[0].cargo, '金（Gold）')
  assert.equal(c.contracts[0].items[1].cargo, '自訂貨')
  assert.equal(c.stops[0].cargo[0].item, '農業礦（Agricium）')
  assert.equal(planExample('contracts', { commodities: [{ name: 'Agricium' }] }).contracts[0].items[0].cargo, 'Agricium')
}
console.log('planFile ok')
