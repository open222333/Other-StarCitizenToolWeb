// 星圖（components/StarMap3D.vue）共用：底圖資料、把地點轉成標記。
import { ref } from 'vue'
import { getJson } from '@/utils/getJson'
import { zhEnLabel } from '@/utils/navFormat'
import { onceLoader } from '@/utils/onceLoader'

/** 全部星系的底圖（GET /starmap/nav/map）：{ 星系代號: { name, name_zh, bodies } }，整站只載一次 */
export const starMapBase = ref({})
export const loadStarMap = onceLoader(async (fetcher) => {
  const { ok, data } = await getJson(fetcher, '/starmap/nav/map', undefined, '')
  if (ok) {
    // 固定順序：天體多的星系在前（斯坦頓、派羅、尼克斯）
    starMapBase.value = Object.fromEntries(Object.entries(data || {}).sort(([, a], [, b]) => b.bodies.length - a.bodies.length))
  }
  return ok
})

/** 地點（GET /starmap/nav/places 的一筆，或航線的站點）→ 標記 */
export function placeMarker(n) {
  return { key: n.id, p: n.p, system_key: n.system_key, name: n.name, label: n.name_zh || n.name, title: zhEnLabel(n),
    sub: (n.path_zh || []).slice(1).join(' › ') }
}
