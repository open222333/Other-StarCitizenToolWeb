// 聲望種類／階級的顯示名稱（勢力聲望、任務詳細、聲望追蹤器共用）。
// 中文來自翻譯包：種類用 mission_type、階級用 rep_rank（RepStanding_*，後端 sc_zh.rep_rank_zh）；
// 呼叫端要先 loadTranslations 對應的 domain。
import { translate } from '@/utils/translations'

/** 聲望種類：有中文顯示中文，沒有顯示原文；沒有種類顯示「聲望」 */
export const repScopeLabel = sc => (sc ? (translate('mission_type', sc) || sc) : '聲望')

/** 階級中文；沒有中文回原文（英文另外顯示的地方用） */
export const repRankZh = name => translate('rep_rank', name) || name

/** 階級「中文（英文）」；沒有中文只顯示英文 */
export function repRankLabel(name) {
  const zh = translate('rep_rank', name)
  return zh && zh !== name ? `${zh}（${name}）` : name
}
