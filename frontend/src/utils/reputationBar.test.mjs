// 聲望進度條讀取：node src/utils/reputationBar.test.mjs
import assert from 'node:assert/strict'
import { barPercent } from './reputationBar.js'

function bar(w, h, pct, fill = [40, 200, 230], empty = [30, 40, 60], noise = 0) {
  const px = new Uint8ClampedArray(w * h * 4)
  const cut = Math.round(w * pct / 100)
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const c = x < cut ? fill : empty
      const i = (y * w + x) * 4
      const j = noise ? ((x * 7 + y * 13) % (2 * noise)) - noise : 0
      px[i] = c[0] + j; px[i + 1] = c[1] + j; px[i + 2] = c[2] + j; px[i + 3] = 255
    }
  }
  return px
}

for (const p of [12, 37.5, 50, 81, 93]) {
  const v = barPercent(bar(400, 12, p, undefined, undefined, 6), 400, 12)
  assert.ok(Math.abs(v - p) < 1, `${p}% → ${v}`)
}
// 整條同色（看不出分界）
assert.equal(barPercent(bar(200, 10, 100), 200, 10), null)
// 太窄
assert.equal(barPercent(bar(5, 10, 50), 5, 10), null)
console.log('reputationBar ok')
