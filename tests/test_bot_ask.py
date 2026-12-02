"""bot/cogs/ask.py：不開討論串，記「這個人在這個頻道」的對話，同一個人再 /ask 接上自己的上一題。"""
import asyncio
from datetime import datetime, timedelta

import pytest

discord = pytest.importorskip('discord')
from bot.cogs import ask as ask_cog  # noqa: E402
from src.ai import ask as ai_ask, config, conversation  # noqa: E402
from src.mongo import get_db  # noqa: E402


class Obj:
    def __init__(self, id_):
        self.id = id_

    def __str__(self):
        return f'user{self.id}'


@pytest.fixture
def fake_ai(app, monkeypatch):
    seen = []

    def fake_ask(question, asker='', source='', history=None):
        seen.append((question, list(history or [])))
        return {'answer': f'答：{question}', 'providers': ['groq'], 'keys': ['Groq #1'], 'tools': [], 'ms': 1}
    monkeypatch.setattr(ai_ask, 'ask', fake_ask)
    return seen


def test_same_user_same_channel_continues(fake_ai):
    ch, me, other = Obj(10), Obj(1), Obj(2)
    _, turns = asyncio.run(ask_cog.answer('維克洛換北極星需要什麼', me, ch))
    assert turns == 0
    _, turns = asyncio.run(ask_cog.answer('那要幾個？', me, ch))
    assert turns == 1 and fake_ai[-1][1][0]['content'] == '維克洛換北極星需要什麼'
    # 別人在同一個頻道、我在別的頻道：各自獨立
    asyncio.run(ask_cog.answer('C2 多少', other, ch))
    assert fake_ai[-1][1] == []
    asyncio.run(ask_cog.answer('C2 多少', me, Obj(11)))
    assert fake_ai[-1][1] == []


def test_restart_clears_history(fake_ai):
    ch, me = Obj(20), Obj(1)
    asyncio.run(ask_cog.answer('第一題', me, ch))
    _, turns = asyncio.run(ask_cog.answer('新話題', me, ch, restart=True))
    assert turns == 0 and fake_ai[-1][1] == []


def test_conversation_minutes_setting(app):
    assert config.status()['conversation_minutes'] == 60
    config.update({'conversation_minutes': 7 * 24 * 60})
    k = conversation.key(1, 2)
    conversation.append(k, 'q', 'a', now=datetime.utcnow() - timedelta(days=6))
    assert conversation.history(k), '設 7 天：6 天前的還接得上'
    config.update({'conversation_minutes': 60})
    assert conversation.history(k) == []
    for bad in (4, 7 * 24 * 60 + 1, 'x'):
        with pytest.raises(ValueError):
            config.update({'conversation_minutes': bad})
    assert get_db()['ai_conversations'].find_one({'_id': k})
