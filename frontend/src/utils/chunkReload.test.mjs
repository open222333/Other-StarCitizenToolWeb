import assert from 'node:assert/strict'
import { isChunkError, RELOAD_GAP_MS, shouldNotify, shouldReload } from './chunkReload.js'
assert.ok(isChunkError(new TypeError('Failed to fetch dynamically imported module: https://x/assets/MyWishlistPane-D0Wyiq1G.js')))
assert.ok(isChunkError(new TypeError('error loading dynamically imported module: https://x/a.js')), 'Firefox')
assert.ok(isChunkError(new TypeError('Importing a module script failed.')), 'Safari')
assert.ok(isChunkError(new Error('Unable to preload CSS for /assets/a.css')))
assert.ok(!isChunkError(new Error('Network request failed')))
assert.ok(!isChunkError(undefined))
const mem = new Map()
const storage = { getItem: k => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) }
assert.equal(shouldReload(storage, 1_000_000), true)
assert.equal(shouldReload(storage, 1_000_000 + RELOAD_GAP_MS - 1), false, '1 分鐘內不再重整')
assert.equal(shouldReload(storage, 1_000_000 + RELOAD_GAP_MS), true)
assert.equal(shouldReload({ getItem() { throw new Error('denied') } }, 1), false, '存不了就不重整')
// 不能重整時的提示：1 分鐘最多一次
assert.equal(shouldNotify(5_000_000), true)
assert.equal(shouldNotify(5_000_000 + 1000), false)
assert.equal(shouldNotify(5_000_000 + RELOAD_GAP_MS), true)
console.log('chunkReload ok')
