import assert from 'node:assert/strict'
import { tagHue, tagStyle } from './tagColor.js'
assert.equal(tagHue('遊戲幣'), 42)
assert.equal(tagHue('現金'), 145)
assert.equal(tagHue('公會贈品'), tagHue('公會贈品'), '同一個標籤同一個顏色')
assert.ok(![42, 145].includes(tagHue('公會贈品')), '自訂標籤不跟內建同色')
assert.deepEqual(tagStyle('現金'), { '--tag-h': 145 })
assert.equal(typeof tagHue(''), 'number')
console.log('tagColor ok')
