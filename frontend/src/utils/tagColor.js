// 標籤顏色（艦長室 › 艦隊的每艘標籤）：同一個標籤在哪裡都是同一個顏色，一眼分得出「遊戲幣」「現金」和自訂標籤。
// 內建標籤固定色相（遊戲幣＝金、現金＝綠），自訂的依名稱算出色相（避開跟內建太近的），樣式見 scifi-theme.css 的 .sf-tag。
//   <span class="sf-chip sf-tag" :style="tagStyle(t)">{{ t }}</span>

const PRESET_HUES = { 遊戲幣: 42, 現金: 145 }
// 自訂標籤可用的色相（跳過金、綠附近，間隔夠大才分得出來）
const HUES = [200, 265, 330, 10, 180, 300, 230, 95, 20, 280, 170, 345]

export function tagHue(tag) {
  const t = String(tag || '')
  if (t in PRESET_HUES) return PRESET_HUES[t]
  let h = 0
  for (const ch of t) h = (h * 31 + ch.codePointAt(0)) >>> 0
  return HUES[h % HUES.length]
}

export const tagStyle = tag => ({ '--tag-h': tagHue(tag) })
