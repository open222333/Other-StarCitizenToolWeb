"""/ask —— 用 AI 聊天，需要的資料從資料庫查（公會持有、價格、規格、配方、任務、礦物、地點、維克洛…）。

AI 供應商輪換、工具、紀錄、每人限流都在 src/ai/（後台「系統設定 › AI 問答」設定 key 與順序）。
AI 呼叫是同步的 httpx，丟到 thread 跑，不卡住機器人。

對話記憶（src/ai/conversation.py）：
- 在一般頻道 /ask：回答後從那則回覆開一個討論串（機器人要有「建立公開討論串」權限，沒有就只回答不開串）
- 在這種討論串裡再 /ask：帶上前幾輪的問答
- 後台打開「討論串直接打字追問」（要 Message Content Intent）時，在串裡直接打字就會回答（on_message）
"""

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from bot.ui import COLOR_INFO, DISCLAIMER, base_embed, error_embed
from src.ai import ask as ai_ask
from src.ai import conversation

#: Discord embed 描述上限 4096 字，留一點空間
ANSWER_MAX = 3900
THREAD_NAME_MAX = 90

log = logging.getLogger('sc-bot.ask')


def _answer_embed(question: str, result: dict) -> discord.Embed:
    answer = result['answer']
    if len(answer) > ANSWER_MAX:
        answer = answer[:ANSWER_MAX] + '\n…（太長，後面省略）'
    embed = base_embed('🤖 ' + (question if len(question) <= 200 else question[:200] + '…'),
                       color=COLOR_INFO, description=answer)
    keys = result.get('keys') or []
    label = keys[-1] if keys else (result.get('providers') or [''])[-1]
    embed.set_footer(text=f'AI：{label} · 可能有誤，請以網站為準 · {DISCLAIMER}')
    return embed


async def _ask(question: str, user: discord.abc.User, thread_id=None) -> dict:
    """問 AI（帶這個討論串的歷史），答完記進對話。失敗丟 AskError。"""
    user_key = f'discord:{user.id}'
    await asyncio.to_thread(ai_ask.check_rate, user_key)
    history = await asyncio.to_thread(conversation.history, thread_id) if thread_id else []
    result = await asyncio.to_thread(ai_ask.ask, question, f'{user_key}:{user}', 'discord', history)
    return result


class Ask(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name='ask', description='問 AI：公會持有、船艦／物品價格與規格、藍圖、任務、礦物、地點、維克洛…')
    @app_commands.describe(question='想問的問題，例如：C2 遊戲幣多少？誰有大力神 C2？')
    @app_commands.guild_only()
    async def ask(self, interaction: discord.Interaction, question: str) -> None:
        channel = interaction.channel
        in_thread = isinstance(channel, discord.Thread) and await asyncio.to_thread(conversation.exists, channel.id)
        try:
            await asyncio.to_thread(ai_ask.check_rate, f'discord:{interaction.user.id}')
        except ai_ask.AskError as exc:
            await interaction.response.send_message(embed=error_embed(str(exc)), ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        try:
            history = await asyncio.to_thread(conversation.history, channel.id) if in_thread else []
            result = await asyncio.to_thread(ai_ask.ask, question, f'discord:{interaction.user.id}:{interaction.user}',
                                             'discord', history)
        except ai_ask.AskError as exc:
            await interaction.followup.send(embed=error_embed(str(exc)))
            return
        msg = await interaction.followup.send(embed=_answer_embed(question, result), wait=True)
        thread_id = channel.id if in_thread else None
        if not in_thread:
            # 從這則回覆開討論串，之後在串裡追問會帶上前文
            try:
                thread = await msg.create_thread(name=question[:THREAD_NAME_MAX] or 'AI 問答', auto_archive_duration=60)
                thread_id = thread.id
                hint = ('在這個討論串直接打字就能追問' if getattr(self.bot, 'message_content', False)
                        else '在這個討論串用 /ask 追問會接著前面的內容')
                await thread.send(f'💬 {hint}。')
            except (discord.Forbidden, discord.HTTPException):
                log.info('不能開討論串（機器人沒有「建立公開討論串」權限？），只回答不記對話')
        if thread_id:
            await asyncio.to_thread(conversation.append, thread_id, question, result['answer'])

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """AI 問答開的討論串裡直接打字＝追問（後台打開「討論串直接打字追問」才收得到訊息內容）。"""
        if not getattr(self.bot, 'message_content', False) or message.author.bot:
            return
        channel = message.channel
        if not isinstance(channel, discord.Thread):
            return
        question = (message.content or '').strip()
        if not question or question.startswith('/'):
            return
        if not await asyncio.to_thread(conversation.exists, channel.id):
            return
        try:
            async with channel.typing():
                result = await _ask(question, message.author, channel.id)
        except ai_ask.AskError as exc:
            await message.reply(embed=error_embed(str(exc)), mention_author=False)
            return
        await message.reply(embed=_answer_embed(question, result), mention_author=False)
        await asyncio.to_thread(conversation.append, channel.id, question, result['answer'])


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Ask(bot))
