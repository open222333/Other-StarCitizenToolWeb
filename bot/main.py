#!/usr/bin/env python3
"""SC WMS Discord bot —— 在 Discord 用斜線指令查改倉庫庫存。

啟動（專案根目錄）：
    python -m bot.main

指令一覽：
  /bind      綁定 RSI handle          /unbind  解除綁定       /whoami  看目前綁定
  /stock     查庫存                   /find    搜物品主檔     /where   查物品在哪
  /capacity  算佔用 SCU（可比對船艙）  /price   查 UEX 價格
  /add       入庫                     /remove  出庫           /move    移庫
  /history   最近異動紀錄
  /ask       用 AI 問公會資料（後台「系統設定 › AI 問答」設定）

庫存邏輯共用 src/models/inventory.py，與 Web API 同一份資料（WMS_SCOPE_ID 決定範圍）。

token 與伺服器 ID：後台「系統設定 › Discord 機器人」填的優先，沒填用 .env 的 DISCORD_TOKEN／DISCORD_GUILD_ID
（src/models/app_setting.py 的 DiscordBotSetting）。沒有 token 時不結束，每 30 秒再讀一次設定；
連線中也每 30 秒檢查一次，設定變了就斷線、用新設定重新連（不用重啟容器）。
連線狀態寫進 bot_status 給後台看（waiting／connecting／online／login_failed／error）。
後台打開「討論串直接打字追問」時才要 Message Content Intent（bot/cogs/ask.py 的 on_message）。

Unofficial Star Citizen fan tool. Not affiliated with the Cloud Imperium group of companies.
"""

import asyncio
import logging
import sys

import discord
from discord import app_commands
from discord.ext import commands

from bot import db, health
from bot.ui import error_embed
from src import LOG_LEVEL, WMS_SCOPE_ID
from src.models.app_setting import DiscordBotSetting
from src.models.inventory import StockError

COGS = ('bot.cogs.binding', 'bot.cogs.inventory', 'bot.cogs.stock', 'bot.cogs.prices', 'bot.cogs.ask')

log = logging.getLogger('sc-bot')

#: 每隔幾秒讀一次後台設定（沒 token 時等待、連線中檢查有沒有改）
CONFIG_POLL = 30


async def _report(state: str, **fields) -> None:
    try:
        await asyncio.to_thread(DiscordBotSetting.report, state, **fields)
    except Exception:
        log.warning('寫不進機器人狀態（bot_status）')


async def _config() -> tuple:
    return await asyncio.to_thread(DiscordBotSetting.get)


class WmsBot(commands.Bot):
    def __init__(self, token: str, guild_id: str, message_content: bool = False) -> None:
        # 只用斜線指令；後台打開「討論串直接打字追問」時才要讀訊息內容（Message Content Intent，特殊權限）
        intents = discord.Intents.default()
        intents.message_content = bool(message_content)
        super().__init__(command_prefix='!sc-unused', intents=intents)
        self.config = (token, guild_id, bool(message_content))
        self.message_content = bool(message_content)
        self.synced = None

    async def setup_hook(self) -> None:
        await db.ping()
        await db.init_indexes()
        log.info('MongoDB 連線正常，庫存範圍 WMS_SCOPE_ID=%s', WMS_SCOPE_ID)

        for cog in COGS:
            await self.load_extension(cog)
            log.info('載入 %s', cog)

        # 健康檢查的心跳（bot/health.py；docker-compose.bot.yml 的 healthcheck 看它多久沒更新）
        self._heartbeat_task = asyncio.create_task(self._heartbeat())
        # 後台改了 token／伺服器 ID 就重新連線
        self._watch_task = asyncio.create_task(self._watch_config())

        guild_id = self.config[1]
        if guild_id:
            # 指定 guild 的指令立即生效
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info('已同步 %d 個指令到 guild %s', len(synced), guild_id)
        else:
            # 全域指令要等 Discord 傳播，最多約一小時
            synced = await self.tree.sync()
            log.info('已同步 %d 個全域指令（傳播可能需要一段時間）', len(synced))
        self.synced = len(synced)

    async def _heartbeat(self) -> None:
        """連線正常（已就緒、沒關閉）時每 30 秒寫一次心跳檔；斷線期間不寫，太久沒寫就判定不健康。"""
        while not self.is_closed():
            if self.is_ready():
                try:
                    health.beat()
                except OSError:
                    log.warning('寫不進健康檢查心跳檔 %s', health.HEARTBEAT_FILE)
                await _report('online', user=str(self.user), guild_id=self.config[1] or None,
                              message_content=self.message_content,
                              synced=self.synced, error=None)
            await asyncio.sleep(health.HEARTBEAT_EVERY)

    async def _watch_config(self) -> None:
        """設定（token、伺服器 ID）變了就關掉這個連線，main() 會用新設定重連。"""
        while not self.is_closed():
            await asyncio.sleep(CONFIG_POLL)
            try:
                current = await _config()
            except Exception:
                continue
            if current != self.config:
                log.info('後台的 Discord 設定改了，重新連線')
                await self.close()
                return

    async def on_ready(self) -> None:
        log.info('已登入為 %s (id=%s)', self.user, getattr(self.user, 'id', '?'))
        await self.change_presence(activity=discord.Activity(
            type=discord.ActivityType.watching, name='星際公民倉庫'))


async def on_app_command_error(interaction: discord.Interaction,
                               error: app_commands.AppCommandError) -> None:
    """StockError 是預期錯誤，訊息直接顯示；其他記 log 並回通用訊息。"""
    original = getattr(error, 'original', error)

    if isinstance(original, StockError):
        embed = error_embed(str(original))
    elif isinstance(error, app_commands.CommandOnCooldown):
        embed = error_embed(f'指令冷卻中，請 {error.retry_after:.0f} 秒後再試。')
    elif isinstance(error, app_commands.MissingPermissions):
        embed = error_embed('你沒有執行這個指令的權限。')
    else:
        log.exception('指令 %s 發生未預期錯誤',
                      getattr(interaction.command, 'name', '?'), exc_info=original)
        embed = error_embed('發生未預期的錯誤，已記錄到伺服器日誌。')

    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except discord.HTTPException:
        log.warning('無法回覆錯誤訊息給使用者')


async def main() -> int:
    logging.basicConfig(
        level=LOG_LEVEL.upper(),
        format='%(asctime)s %(levelname)-7s %(name)s: %(message)s',
        stream=sys.stdout,
    )

    failed = None      # 登入失敗的那組設定：設定沒改之前不再重試
    failed_report = {}  # 失敗時回報的狀態，等待期間持續回報（不然後台過幾分鐘會顯示成離線）
    warned = False
    while True:
        try:
            config = await _config()
        except Exception:
            log.exception('讀不到 Discord 設定（MongoDB？），稍後再試')
            await asyncio.sleep(CONFIG_POLL)
            continue
        token, guild_id, message_content = config
        if not token:
            if not warned:
                log.warning('沒有設定 Discord token：到後台「系統設定 › Discord 機器人」填，'
                            '或填 .env 的 DISCORD_TOKEN（https://discord.com/developers/applications → Bot → Reset Token）')
                warned = True
            await _report('waiting', error=None)
            await asyncio.sleep(CONFIG_POLL)
            continue
        if config == failed:
            await _report(**failed_report)
            await asyncio.sleep(CONFIG_POLL)
            continue
        warned = False
        await _report('connecting', guild_id=guild_id or None, error=None)
        bot = WmsBot(token, guild_id, message_content)
        bot.tree.on_error = on_app_command_error
        try:
            async with bot:
                await bot.start(token)
        except discord.LoginFailure:
            log.error('Discord token 無效，等後台改設定')
            failed = config
            failed_report = {'state': 'login_failed', 'error': 'token 無效（Developer Portal → Bot → Reset Token 重新複製）'}
            await _report(**failed_report)
        except discord.PrivilegedIntentsRequired:
            log.error('Developer Portal 沒開 Message Content Intent')
            failed = config
            failed_report = {'state': 'error', 'error': '後台開了「討論串直接打字追問」，但 Developer Portal → Bot 的 '
                                                       'Message Content Intent 沒打開（打開它，或在後台關掉這個選項）'}
            await _report(**failed_report)
        except (discord.HTTPException, discord.GatewayNotFound, ValueError) as exc:
            # 例如伺服器 ID 錯（機器人不在那個伺服器 → 同步指令 403）
            log.exception('Discord 連線失敗')
            failed = config
            failed_report = {'state': 'error', 'error': f'{exc.__class__.__name__}：{str(exc)[:200]}'}
            await _report(**failed_report)
        # 正常關閉（設定改了）→ 回到迴圈用新設定連線


if __name__ == '__main__':
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(0)
