// 聲望進度條截圖 → 填滿幾 %（components/ReputationTracker.vue，T2）。測試：node src/utils/reputationBar.test.mjs
//
// 做法：框起來的區域取中間 60% 高度，每一欄算平均顏色；左端 6% 當「填滿」的顏色、右端 6% 當「空白」的顏色
// （進度條從左往右填）。每一欄看它比較像哪一個（RGB 距離的比例 ≥ threshold 算填滿），
// 再找一個分界 k，讓「k 左邊是填滿、右邊是空白」對得最多欄 → k / 寬度。
// 左右兩端顏色差太少（整條都填滿或都是空的，或框錯位置）回 null，讓使用者直接輸入。

const MIN_CONTRAST = 24

function columnColors(px, w, h) {
  const y0 = Math.floor(h * 0.2), y1 = Math.max(y0 + 1, Math.ceil(h * 0.8))
  const cols = []
  for (let x = 0; x < w; x++) {
    let r = 0, g = 0, b = 0, n = 0
    for (let y = y0; y < y1; y++) {
      const i = (y * w + x) * 4
      r += px[i]; g += px[i + 1]; b += px[i + 2]; n++
    }
    cols.push([r / n, g / n, b / n])
  }
  return cols
}

function median(list) {
  const s = [...list].sort((a, b) => a - b)
  return s[Math.floor(s.length / 2)]
}
const refColor = cols => [0, 1, 2].map(k => median(cols.map(c => c[k])))
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])

/**
 * px：ImageData.data（RGBA）；w、h：框的大小；threshold：0～1（越大越嚴格才算填滿，預設 0.5）。
 * 回傳 0～100 的百分比，看不出來回 null。
 */
export function barPercent(px, w, h, threshold = 0.5) {
  if (!px || w < 8 || h < 1) return null
  const cols = columnColors(px, w, h)
  const edge = Math.max(1, Math.round(w * 0.06))
  const fill = refColor(cols.slice(0, edge))
  const empty = refColor(cols.slice(w - edge))
  if (dist(fill, empty) < MIN_CONTRAST) return null
  const isFill = cols.map((c) => {
    const de = dist(c, empty), df = dist(c, fill)
    return de / (de + df || 1) >= threshold
  })
  // 分界 k：左邊填滿的欄數＋右邊空白的欄數最多
  let left = 0
  let right = isFill.filter(f => !f).length
  let best = right, bestK = 0
  for (let k = 1; k <= w; k++) {
    if (isFill[k - 1]) left++
    else right--
    if (left + right > best) { best = left + right; bestK = k }
  }
  return (bestK / w) * 100
}
