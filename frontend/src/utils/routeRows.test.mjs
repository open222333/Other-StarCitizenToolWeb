import assert from 'node:assert/strict'
import { fuelOr } from './routeRows.js'
// 起始油量：只收 0 以上的數字或數字字串；空字串、null、亂填都當滿油（null）
assert.deepEqual(fuelOr({ mode: 'amount', value: 12.5 }), { mode: 'amount', value: 12.5 })
assert.deepEqual(fuelOr({ mode: 'pct', value: '80' }), { mode: 'pct', value: 80 })
assert.deepEqual(fuelOr({ value: '' }), { mode: 'pct', value: null }, '空字串不是 0')
assert.deepEqual(fuelOr({ value: null }), { mode: 'pct', value: null })
assert.deepEqual(fuelOr({ value: -1 }), { mode: 'pct', value: null })
assert.deepEqual(fuelOr({ mode: 'x', value: 'abc' }), { mode: 'pct', value: null })
assert.deepEqual(fuelOr(undefined), { mode: 'pct', value: null })
assert.deepEqual(fuelOr({ value: 0 }), { mode: 'pct', value: 0 })
console.log('routeRows ok')
