// 後台搜尋卡共用的單選選項（SfChoice 的 options；再點一次取消＝全部，見 CLAUDE.md）。Q2：原本 5 個頁面各寫一份。
/** 「玩家頁面」顯示／不顯示 */
export const VISIBLE_CHOICES = [{ value: '1', label: '顯示' }, { value: '0', label: '不顯示' }]
/** 「玩家頁面」篩選：choice 是 VISIBLE_CHOICES 的值（'' 全部）；沒有 player_visible 欄位的當成顯示 */
export const matchVisible = (row, choice) => !choice || (row?.player_visible !== false) === (choice === '1')
/** 是／否 */
export const YES_NO_CHOICES = [{ value: '1', label: '是' }, { value: '0', label: '否' }]
