// API key／token 欄位（.secret-input）：先設 readonly、點進去才解除。
// 瀏覽器或密碼管理器會在載入時自動把存過的密碼／帳號填進欄位，填了就會被當成「有改變未儲存」；
// readonly 的欄位不會被自動填，使用者點進去打字照常。
export function unlockInput(e) {
  if (e?.target) e.target.readOnly = false
}
