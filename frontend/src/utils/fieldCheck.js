// 表單欄位的即時檢查（打字時就在欄位旁標出 is-invalid，送出前不用等後端回錯）。
// 空白時不算錯：還沒填的欄位不要一開始就整片紅。
export const MIN_PASSWORD = 6

/** 密碼有填但太短 */
export const passwordTooShort = v => !!v && v.length < MIN_PASSWORD

/** 確認密碼有填但跟密碼不一樣 */
export const passwordMismatch = (pw, confirm) => !!confirm && pw !== confirm
