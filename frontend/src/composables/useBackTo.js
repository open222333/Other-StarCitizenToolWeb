// 後台詳細頁的「返回列表」：上一頁就是那個列表（網址上帶著搜尋條件／排序／頁碼，見 useAdminUrlState）時，
// 回到那個完整網址；直接開詳細頁、或從別處連進來時才用固定的列表路徑。
//   const backTo = useBackTo(adminPath('/players'))
//   <RouterLink :to="backTo">返回玩家列表</RouterLink>
// Vue Router 的 history.state.back 是「相對於 router base」的完整路徑（含 query、hash），跟路由路徑同一套寫法。
export function useBackTo(listPath) {
  const back = typeof window !== 'undefined' ? window.history.state?.back : null
  if (typeof back === 'string' && back.split(/[?#]/)[0] === listPath) return back
  return listPath
}
