<!--
  後台「系統設定 › Discord」的設定說明（點了才展開）：機器人、Webhook、疑難排解。
  AI 問答（/ask）自己的用法在 AiSettingsCard.vue 的「使用說明」。
-->
<template>
  <div class="mb-3">
    <button type="button" class="btn btn-sm btn-outline-secondary" :aria-expanded="open ? 'true' : 'false'" @click="open = !open">
      <i class="bi me-1" :class="open ? 'bi-chevron-up' : 'bi-chevron-down'"></i>Discord 設定說明</button>
    <div v-if="open" class="dh mt-2">
      <div class="dh__step">
        <div class="fw-semibold">一、機器人（/stock、/price、/ask 等斜線指令都靠它）</div>
        <ol class="mb-1">
          <li><a href="https://discord.com/developers/applications" target="_blank" rel="noopener noreferrer">Discord Developer Portal</a> → New Application</li>
          <li>Bot 頁 → Reset Token，複製 token</li>
          <li>Installation 頁 → Guild Install；Scopes 勾 <code>applications.commands</code>、<code>bot</code>；Permissions 勾 <code>Send Messages</code>、<code>Embed Links</code>、<code>Read Message History</code>（最後一個是 AI 問答直接打字追問時回覆用）</li>
          <li>用產生的連結把機器人邀進伺服器</li>
          <li>Discord 開發者模式 → 右鍵伺服器 → 複製伺服器 ID</li>
          <li>token 和伺服器 ID 填到下面的「Discord 機器人」卡片，按儲存（或專案 <code>.env</code> 的 <code>DISCORD_TOKEN</code>、<code>DISCORD_GUILD_ID</code>；這裡填的優先）。伺服器 ID 留空的話，指令最久約一小時才出現</li>
          <li>第一次要啟動機器人容器；之後在這裡改 token、伺服器 ID 不用重啟，機器人 30 秒內會自己重新連線</li>
        </ol>
        <pre class="dh__code mb-1">docker compose --profile background up -d bot
docker compose --profile background restart bot   # 部署新程式後
docker compose logs -f bot                         # 看到「已同步 N 個指令到 guild」就成功</pre>
        <div class="small text-muted">連線狀態看下面「Discord 機器人」卡片上方的狀態列。要讓 AI 問答可以直接打字追問（回覆機器人的回答或 @機器人），
          先在 Developer Portal → Bot 打開 Message Content Intent，再打開卡片裡的對應選項；沒開 Intent 就打開選項，機器人會連線失敗。</div>
      </div>
      <div class="dh__step">
        <div class="fw-semibold">二、Webhook（新增新聞時發到頻道，不需要機器人）</div>
        <ol class="mb-1">
          <li>Discord 伺服器設定 → 整合 → Webhooks → 新增 Webhook（要有「管理 Webhook」權限）</li>
          <li>選要發到哪個頻道，名稱、頭像可以自訂，按「複製 Webhook 網址」</li>
          <li>貼到下面「Webhook」卡片的 Webhook 網址，打開「新增新聞時發到 Discord」，要只發某些標籤就選標籤，按儲存</li>
          <li>按「發送測試訊息」，確認頻道收到卡片</li>
        </ol>
        <div class="small text-muted">新增的新聞才發（後台新增、或排程匯入）；更新、內容沒變、發布時間還沒到的不發。Webhook 網址等於發文權限，外流就到 Discord 刪掉重建、貼上新網址。</div>
      </div>
      <div class="dh__step">
        <div class="fw-semibold">疑難排解</div>
        <ul class="mb-0">
          <li>狀態「離線」：機器人容器沒開，跑上面的 <code>up -d bot</code></li>
          <li>狀態「token 無效」：Developer Portal → Bot → Reset Token 重新複製貼上</li>
          <li>狀態「連線失敗」：看狀態列下面的錯誤；常見是伺服器 ID 填錯、機器人沒被邀進那個伺服器，或開了直接打字追問但沒開 Message Content Intent</li>
          <li>沒看到斜線指令：確認狀態是「已連線」、指令數不是 0；沒填伺服器 ID 要等最久約一小時；已同步還看不到就在 Discord 按 Ctrl+R（Mac 是 Cmd+R）重新載入</li>
          <li>Webhook 發送失敗：看「最後錯誤」；「Webhook 不存在」代表被刪掉了，重建後貼上新網址</li>
        </ul>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const open = ref(false)
</script>

<style scoped>
.dh { border: 1px solid var(--bs-border-color); border-radius: .5rem; padding: .75rem 1rem; font-size: var(--sf-fs-sm);
  background: var(--bs-body-bg); }
.dh__step + .dh__step { margin-top: .75rem; padding-top: .75rem; border-top: 1px dashed var(--bs-border-color); }
.dh ol, .dh ul { padding-left: 1.25rem; }
.dh__code { background: var(--bs-tertiary-bg); border-radius: .375rem; padding: .5rem .75rem; font-size: var(--sf-fs-xs);
  white-space: pre-wrap; word-break: break-all; }
</style>
