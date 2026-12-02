"""/ask —— 用 AI 聊天，需要的資料從資料庫查（公會持有、價格、規格、配方、任務、礦物、地點、維克洛…）。

AI 供應商輪換、工具、紀錄、每人限流都在 src/ai/（後台「系統設定 › AI 問答」設定 key 與順序）。
AI 呼叫是同步的 httpx，丟到 thread 跑，不卡住機器人。

對話記憶（src/ai/conversation.py）：不開討論串，記「這個人在這個頻道」最近的問答——
同一個人在同一個頻道、後台設定的時間內（預設 1 小時）再 /ask，就接上他自己的上一題；
/ask 選「重新開始」會清掉前文。後台打開「直接打字追問」（要 Message Content Intent）時，
回覆機器人的回答或 @機器人 也算追問（on_message）。
"""

import asyncio
import logging
import re

import discord
from discord import app_commands
from discord.ext import commands

from bot.ui import COLOR_INFO, DISCLAIMER, base_embed, error_embed
from src.ai import ask as ai_ask
from src.ai import conversation

#: Discord embed 描述上限 4096 字，留一點空間
ANSWER_MAX = 3900
#: 回答的 embed 標題開頭，on_message 用它認出「這是 AI 問答的回答」
TITLE_MARK = '🤖 '

log = logging.getLogger('sc-bot.ask')


def conv_key(channel, user) -> str:
    """一人一頻道的對話 key（討論串也是一個頻道）。"""
    return conversation.key(getattr(channel, 'id', ''), getattr(user, 'id', ''))


def _answer_embed(question: str, result: dict, turns: int = 0) -> discord.Embed:
    answer = result['answer']
    if len(answer) > ANSWER_MAX:
        answer = answer[:ANSWER_MAX] + '\n…（太長，後面省略）'
    embed = base_embed(TITLE_MARK + (question if len(question) <= 200 else question[:200] + '…'),
                       color=COLOR_INFO, description=answer)
    keys = result.get('keys') or []
    label = keys[-1] if keys else (result.get('providers') or [''])[-1]
    cont = f'接續前 {turns} 題 · ' if turns else ''
    embed.set_footer(text=f'{cont}AI：{label} · 可能有誤，請以網站為準 · {DISCLAIMER}')
    return embed


async def answer(question: str, user, channel, restart: bool = False) -> tuple:
    """問 AI（帶這個人在這個頻道的前文），答完記進對話。回傳 (result, 接續了幾題)；失敗丟 AskError。"""
    key = conv_key(channel, user)
    if restart:
        await asyncio.to_thread(conversation.clear, key)
    history = await asyncio.to_thread(conversation.history, key)
    result = await asyncio.to_thread(ai_ask.ask, question, f'discord:{user.id}:{user}', 'discord', history)
    await asyncio.to_thread(conversation.append, key, question, result['answer'])
    return result, len(history) // 2


class Ask(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name='ask', description='問 AI：公會持有、船艦／物品價格與規格、藍圖、任務、礦物、地點、維克洛…')
    @app_commands.rename(restart='重新開始')
    @app_commands.describe(question='想問的問題，例如：C2 遊戲幣多少？誰有大力神 C2？',
                           restart='不接前面的對話，從這題重新開始')
    @app_commands.guild_only()
    async def ask(self, interaction: discord.Interaction, question: str, restart: bool = False) -> None:
        try:
            await asyncio.to_thread(ai_ask.check_rate, f'discord:{interaction.user.id}')
        except ai_ask.AskError as exc:
            await interaction.response.send_message(embed=error_embed(str(exc)), ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        try:
            result, turns = await answer(question, interaction.user, interaction.channel, restart)
        except ai_ask.AskError as exc:
            await interaction.followup.send(embed=error_embed(str(exc)))
            return
        await interaction.followup.send(embed=_answer_embed(question, result, turns))

    def _is_followup(self, message: discord.Message) -> bool:
        """回覆機器人的 AI 回答，或 @機器人。"""
        me = self.bot.user
        if me is None:
            return False
        if me in message.mentions:
            return True
        ref = message.reference.resolved if message.reference else None
        if isinstance(ref, discord.Message) and ref.author.id == me.id:
            return any((e.title or '').startswith(TITLE_MARK) for e in ref.embeds)
        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """直接打字追問：回覆機器人的回答或 @機器人（後台打開「直接打字追問」才收得到訊息內容）。"""
        if not getattr(self.bot, 'message_content', False) or message.author.bot or message.guild is None:
            return
        if not self._is_followup(message):
            return
        question = re.sub(r'<@!?\d+>', '', message.content or '').strip()
        if not question:
            return
        try:
            await asyncio.to_thread(ai_ask.check_rate, f'discord:{message.author.id}')
            async with message.channel.typing():
                result, turns = await answer(question, message.author, message.channel)
        except ai_ask.AskError as exc:
            await message.reply(embed=error_embed(str(exc)), mention_author=False)
            return
        await message.reply(embed=_answer_embed(question, result, turns), mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Ask(bot))
