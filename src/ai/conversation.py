"""AI 問答的對話記憶：`ai_conversations` collection，一人一頻道一筆，_id＝`<頻道 id>:<使用者 id>`。

同一個人在同一個頻道再 /ask，就接上他自己前幾輪的問答（不開討論串）。只存問題和最後的答案（不存工具結果），
最多 MAX_TURNS 輪；閒置超過後台設定的分鐘數（AI 問答設定 conversation_minutes，預設 60）就當成新的對話；
/ask 帶「重新開始」會清掉。文件閒置 8 天後由 TTL 索引自動刪掉（見 src/mongo.py）。
"""

from datetime import datetime, timedelta

from src.mongo import get_db

COLLECTION = 'ai_conversations'
MAX_TURNS = 6
IDLE_MINUTES = 60
CONTENT_MAX = 2000


def _col():
    return get_db()[COLLECTION]


def key(channel_id, user_id) -> str:
    """一人一頻道的對話 key。"""
    return f'{channel_id}:{user_id}'


def _idle(idle_minutes) -> int:
    if idle_minutes:
        return int(idle_minutes)
    try:
        from src.ai import config
        return int(config.load().get('conversation_minutes') or IDLE_MINUTES)
    except Exception:
        return IDLE_MINUTES


def history(conv_id, now: datetime = None, idle_minutes: int = None) -> list:
    """前幾輪的 [{role, content}]（舊的在前）；沒有或閒置太久回空清單。"""
    if not conv_id:
        return []
    doc = _col().find_one({'_id': str(conv_id)})
    if not doc:
        return []
    now = now or datetime.utcnow()
    if doc.get('updated_at') and now - doc['updated_at'] > timedelta(minutes=_idle(idle_minutes)):
        return []
    return [{'role': m['role'], 'content': m['content']} for m in doc.get('messages') or []]


def append(conv_id, question: str, answer: str, now: datetime = None, idle_minutes: int = None) -> None:
    """記下一輪問答（只留最後 MAX_TURNS 輪）；閒置太久的舊內容先清掉。"""
    if not conv_id:
        return
    now = now or datetime.utcnow()
    keep = history(conv_id, now, idle_minutes)
    msgs = keep + [{'role': 'user', 'content': (question or '')[:CONTENT_MAX]},
                   {'role': 'assistant', 'content': (answer or '')[:CONTENT_MAX]}]
    _col().update_one({'_id': str(conv_id)}, {
        '$set': {'messages': msgs[-MAX_TURNS * 2:], 'updated_at': now},
        '$setOnInsert': {'created_at': now}}, upsert=True)


def clear(conv_id) -> None:
    """重新開始：清掉這段對話。"""
    if conv_id:
        _col().delete_one({'_id': str(conv_id)})
