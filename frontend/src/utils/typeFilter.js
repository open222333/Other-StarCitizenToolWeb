// 「類型」多選篩選的共用規則（純函式，node 測試能直接載入）：值是「類型」或「類型/子類型」
// （例如 WeaponAttachment/IronSight＝附件裡的瞄具），跟後端 src/models/item.py 的 _type_filter 一致。
// 物品（item_type／item_sub_type）與藍圖（output_type／output_sub_type）共用。
export const TYPE_SEP = '/'

/** 前端篩選（倉庫庫存、我的藍圖）：沒選＝全部；選了整個類型或剛好的子類型就算 */
export function typeMatches(values, type, subType) {
  if (!values?.length) return true
  return values.includes(type) || (!!subType && values.includes(`${type}${TYPE_SEP}${subType}`))
}

// 一整套護甲＝頭盔、軀幹、手臂、腿部（背包、內襯衣大多沒有分輕中重，不算進來）
const ARMOR_PARTS = ['Char_Armor_Helmet', 'Char_Armor_Torso', 'Char_Armor_Arms', 'Char_Armor_Legs']
const ARMOR_WEIGHTS = ['Heavy', 'Medium', 'Light']

/** 護甲「整套 重／中／輕」的快選：options 裡有這些子類型才列。members＝點一下一起勾的值，給 MultiSelectFilter。 */
export function armorSetOptions(options, weightLabel = w => w) {
  const byValue = new Map(options.map(o => [o.value, o]))
  return ARMOR_WEIGHTS.map((w) => {
    const members = ARMOR_PARTS.map(p => `${p}${TYPE_SEP}${w}`).filter(v => byValue.has(v))
    if (members.length < 2) return null
    const { group, groupIndex } = byValue.get(members[0])
    return { value: `set:armor:${w}`, preset: '整套', short: weightLabel(w), label: `整套${weightLabel(w)}`, members, group, groupIndex }
  }).filter(Boolean)
}
