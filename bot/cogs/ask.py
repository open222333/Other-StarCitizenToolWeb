"""/ask —— 用 AI 聊天，需要的資料從資料庫查（公會持有、價格、規格、配方、任務、礦物、地點、維克洛…）。

AI 供應商輪換、工具、紀錄、每人限流都在 src/ai/（後台「系統設定 › AI 問答」設定 key 與順序）。
AI 呼叫是同步的 httpx，丟到 thread 跑，不卡住機器人。

對話記憶（src/ai/conversation.py）：不開討論串，記「這個人在這個頻道」最近的問答——
同一個人在同一個頻道、後台設定的時間內（預設 1 小時）再 /ask，就接上他自己的上一題；
/ask 選「重新開始」會清掉前文。後台打開「直接打字追問」（要 Message Content Intent）時，
回覆機器人的回答或 @機器人 也算追問（on_message）。

排隊（AskQueue）：免費額度每分鐘的 token 很少，兩個人同時問很容易一起被限流。所以機器人一次只同時回答
後台設定的題數（AI 問答設定 concurrency，預設 1），其他人排隊，先看到「排隊中，前面還有 N 位」，輪到時再換成回答；
排太久（QUEUE_MAX_WAIT）才回錯誤。被限流時同一把 key 等幾秒重試的部分在 src/ai/router.py。
"""

import asyncio
import logging
import re
import time

import discord
from discord import app_commands
from discord.ext import commands

from bot.ui import COLOR_INFO, DISCLAIMER, base_embed, error_embed
from src.ai import ask as ai_ask
from src.ai import config as ai_config
from src.ai import conversation

#: Discord embed 描述上限 4096 字，留一點空間
ANSWER_MAX = 3900
#: 回答的 embed 標題開頭，on_message 用它認出「這是 AI 問答的回答」
TITLE_MARK = '🤖 '

log = logging.getLogger('sc-bot.ask')

#: 排隊最多等幾秒（Discord 的回覆最多可以等 15 分鐘，留點餘裕）
QUEUE_MAX_WAIT = 600


class QueueTimeout(Exception):
    pass


class _LatestNotifier:
    """排隊位置更新（edit_original_response／reply 是網路請求）在鎖外面另外送（X5）：
    不擋住別人釋放名額；同時有好幾次更新時只送最新的那個位置，舊的不會晚到蓋掉新的。"""

    def __init__(self, fn) -> None:
        self.fn = fn
        self.value = None
        self.task = None

    def push(self, value) -> None:
        self.value = value
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        sent = None
        while self.value != sent:
            sent = self.value
            try:
                await self.fn(sent)
            except Exception:
                pass


class AskQueue:
    """先到先得的排隊：同時最多 limit 題在跑，其他人照順序等。on_wait(前面幾位) 在要等、或位置變了時呼叫。"""

    def __init__(self) -> None:
        self.cond = asyncio.Condition()
        self.waiting: list = []
        self.running = 0
        self.limit = 1

    async def run(self, fn, on_wait=None, limit: int = None, max_wait: float = QUEUE_MAX_WAIT):
        if limit:
            self.limit = max(1, int(limit))
        me = object()
        deadline = time.monotonic() + max_wait
        last = None
        notifier = _LatestNotifier(on_wait) if on_wait else None
        async with self.cond:
            self.waiting.append(me)
            try:
                while not (self.waiting[0] is me and self.running < self.limit):
                    ahead = self.waiting.index(me) + self.running
                    if notifier and ahead != last:
                        last = ahead
                        notifier.push(ahead)   # 鎖外面送，不拖慢整條隊伍
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise QueueTimeout()
                    try:
                        await asyncio.wait_for(self.cond.wait(), timeout=left)
                    except asyncio.TimeoutError:
                        raise QueueTimeout()
            except BaseException:
                self.waiting.remove(me)
                self.cond.notify_all()
                raise
            self.waiting.pop(0)
            self.running += 1
            self.cond.notify_all()
        try:
            return await fn()
        finally:
            async with self.cond:
                self.running -= 1
                self.cond.notify_all()


QUEUE = AskQueue()


async def _concurrency() -> int:
    try:
        return int((await asyncio.to_thread(ai_config.load)).get('concurrency') or 1)
    except Exception:
        return 1


async def queued_answer(question: str, user, channel, restart: bool = False, on_wait=None) -> tuple:
    """排隊後再問 AI（見 AskQueue）。排太久丟 AskError。"""
    try:
        return await QUEUE.run(lambda: answer(question, user, channel, restart), on_wait=on_wait,
                               limit=await _concurrency())
    except QueueTimeout:
        raise ai_ask.AskError('排隊太久了，請稍後再問一次。')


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

        async def on_wait(ahead):
            await interaction.edit_original_response(content=f'⏳ 排隊中，前面還有 {ahead} 位，輪到時會在這裡回答…')
        try:
            result, turns = await queued_answer(question, interaction.user, interaction.channel, restart, on_wait)
        except ai_ask.AskError as exc:
            await interaction.edit_original_response(content=None, embed=error_embed(str(exc)))
            return
        await interaction.edit_original_response(content=None, embed=_answer_embed(question, result, turns))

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
        notice = None

        async def on_wait(ahead):
            nonlocal notice
            text = f'⏳ 排隊中，前面還有 {ahead} 位…'
            if notice is None:
                notice = await message.reply(text, mention_author=False)
            else:
                await notice.edit(content=text)
        try:
            await asyncio.to_thread(ai_ask.check_rate, f'discord:{message.author.id}')
            result, turns = await queued_answer(question, message.author, message.channel, on_wait=on_wait)
        except ai_ask.AskError as exc:
            embed = error_embed(str(exc))
            if notice is not None:
                await notice.edit(content=None, embed=embed)
            else:
                await message.reply(embed=embed, mention_author=False)
            return
        embed = _answer_embed(question, result, turns)
        if notice is not None:
            await notice.edit(content=None, embed=embed)
        else:
            await message.reply(embed=embed, mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Ask(bot))
