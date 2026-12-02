// 同名物品的分辨（後端 ItemMaster.list_all 的 same_name＝同名幾筆）：尺寸、等級、遊戲內代碼。
// 列表只在 same_name > 1 時顯示，不是每列都加。
export function sameNameHint(it) {
  if (!it) return ''
  const parts = []
  if (it.size !== null && it.size !== undefined && it.size !== '') parts.push(`S${it.size}`)
  if (it.grade !== null && it.grade !== undefined && it.grade !== '') parts.push(`${it.grade} 級`)
  if (it.class_name) parts.push(it.class_name)
  return parts.join(' · ')
}
