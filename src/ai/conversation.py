"""AI 問答的對話記憶（Discord 討論串）：`ai_conversations` collection，一個討論串一筆，_id＝討論串 id。

/ask 回答後機器人開一個討論串，之後在串裡追問（再用 /ask，或後台打開「討論串直接打字追問」後直接打字）
會帶上前幾輪的問答。只存問題和最後的答案（不存工具結果），最多 MAX_TURNS 輪；
閒置超過 IDLE_MINUTES 就當成新的對話；文件 TTL 一天後自動刪掉。
"""

from datetime import datetime, timedelta

from src.mongo import get_db

COLLECTION = 'ai_conversations'
MAX_TURNS = 6
IDLE_MINUTES = 60
CONTENT_MAX = 2000


def _col():
    return get_db()[COLLECTION]


def exists(conv_id) -> bool:
    """這個討論串是不是 AI 問答開的（閒置太久也算，只是不帶歷史）。"""
    return bool(conv_id) and _col().find_one({'_id': str(conv_id)}, {'_id': 1}) is not None


def history(conv_id, now: datetime = None) -> list:
    """前幾輪的 [{role, content}]（舊的在前）；沒有或閒置太久回空清單。"""
    if not conv_id:
        return []
    doc = _col().find_one({'_id': str(conv_id)})
    if not doc:
        return []
    now = now or datetime.utcnow()
    if doc.get('updated_at') and now - doc['updated_at'] > timedelta(minutes=IDLE_MINUTES):
        return []
    return [{'role': m['role'], 'content': m['content']} for m in doc.get('messages') or []]


def append(conv_id, question: str, answer: str, now: datetime = None) -> None:
    """記下一輪問答（只留最後 MAX_TURNS 輪）；閒置太久的舊內容先清掉。"""
    if not conv_id:
        return
    now = now or datetime.utcnow()
    keep = history(conv_id, now)
    msgs = keep + [{'role': 'user', 'content': (question or '')[:CONTENT_MAX]},
                   {'role': 'assistant', 'content': (answer or '')[:CONTENT_MAX]}]
    _col().update_one({'_id': str(conv_id)}, {
        '$set': {'messages': msgs[-MAX_TURNS * 2:], 'updated_at': now},
        '$setOnInsert': {'created_at': now}}, upsert=True)
