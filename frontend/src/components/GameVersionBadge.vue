<!--
  遊戲版本膠囊（玩家頁頂端工具列左側）：遊戲目前的 LIVE、PTU 版本號，以及本站資料的版本，
  都顯示完整版號（例如 5.0.0-LIVE.13480123；上游 SC CargoDeck 沒給 build 號時只有 5.0.0）。
  資料：公開的 GET /item/game-version（src/game_version.py；LIVE／PTU 來自 SC CargoDeck，
  同步項目「遊戲版本」每小時更新；資料版本是現行主檔的 game_version）。
  資料版本比 LIVE 舊（Wiki 還沒更新到新 patch）時，資料膠囊變紅色。沒有 PTU 就不顯示 PTU。
-->
<template>
  <div v-if="info && (info.live || info.data)" class="gvb">
    <span v-if="info.live" class="sf-chip sf-chip--accent gvb__chip" :title="sinceTitle('LIVE', info.live_since)">
      {{ chipText('LIVE', info.live, info.live_full) }}</span>
    <span v-if="info.ptu" class="sf-chip gvb__chip" :title="sinceTitle('PTU', info.ptu_since)">
      {{ chipText('PTU', info.ptu, info.ptu_full) }}</span>
    <span v-if="info.data" class="sf-chip gvb__chip" :class="{ 'sf-chip--warn': info.data_outdated }"
      :title="info.data_outdated ? `本站資料還是 ${info.data_full}，比遊戲 LIVE ${info.live_full || info.live} 舊` : `本站資料：${info.data_full}`">
      資料 {{ info.data_full || info.data }}</span>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { publicApi } from '@/api'
import { dateTime } from '@/utils/format'

const info = ref(null)

/** 有完整版號（5.0.0-LIVE.13480123）就顯示完整的，已經含 LIVE／PTU 字樣不再重複；沒有就「LIVE 5.0.0」 */
function chipText(channel, short, full) {
  if (full && full !== short) return full.toUpperCase().includes(channel) ? full : `${channel} ${full}`
  return `${channel} ${short}`
}

function sinceTitle(channel, since) {
  return since ? `${channel} 版本，${dateTime(since, { utc: true })} 起` : `${channel} 版本`
}

onMounted(async () => {
  try {
    const res = await publicApi.gameVersion()
    const body = res?.ok ? await res.json() : null
    if (body?.success) info.value = body.data
  } catch {
    // 抓不到就不顯示
  }
})
</script>

<style scoped>
.gvb { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem; min-width: 0; }
.gvb .gvb__chip { margin: 0; font-size: var(--sf-fs-xs); white-space: nowrap; }
@media (max-width: 767.98px) { .gvb { display: none; } }
</style>
