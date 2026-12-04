"""一次 AI 問答：送出問題 → AI 決定呼叫哪些工具 → 執行 → 交回 AI，最多 MAX_ROUNDS 輪 → 中文答案。

系統提示＝後台可編輯的「回答規範」（config.DEFAULT_RULES 是預設）：先查資料庫，查不到再網路搜尋（官方 → 論壇 → 影片），
不能編造名稱和數字。history＝同一段對話前幾輪的問答（同一個人在同一個頻道，見 src/ai/conversation.py），
只帶問題和最後的答案，不帶工具結果，省 token。

紀錄寫 ai_logs（問題、提問者、用了哪幾家、呼叫了哪些工具、耗時、成功與否；30 天 TTL）。
每人限流（Discord）：照後台設定的每分鐘／每天次數，計數放 Redis。
"""

import time
from datetime import datetime, timezone

import src.redis_client as redis_client
from src.ai import config, router, tools
from src.mongo import get_db

MAX_ROUNDS = 6
#: 帶進去的對話歷史最多幾則（問＋答算兩則）、每則最多幾個字
HISTORY_MAX = 12
HISTORY_CHARS = 1500
QUESTION_MAX = 500
LOGS = 'ai_logs'

def system_prompt(cfg: dict = None) -> str:
    """後台可編輯的回答規範（config.rules）＋今天日期＋網路搜尋有沒有開。"""
    from src.ai import websearch
    cfg = cfg or config.load()
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    search = cfg.get('search') or {}
    if not websearch.configured(search):
        web = '網路搜尋：沒有開，資料庫查不到就直接說查不到，不要假裝搜尋過。'
    elif websearch.exhausted(search):
        web = '網路搜尋：本月次數已用完，資料庫查不到就直接說查不到，不要假裝搜尋過。'
    else:
        web = '網路搜尋（web_search）：已開啟。'
    return f"{cfg['rules']}\n\n今天日期：{today}（UTC）。{web}"


class AskError(Exception):
    """給使用者看的錯誤（停用、限流、全部供應商都忙）。"""


def _limit_key(user: str, span: str) -> str:
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d%H%M' if span == 'm' else '%Y%m%d')
    return f'ai:user:{user}:{span}:{stamp}'


def check_rate(user: str) -> None:
    """每人限流（後台可以分別關掉每分鐘／每天），超過丟 AskError。Redis 不能用時不擋（不要因為 Redis 掛掉整個功能停擺）。"""
    if not user:
        return
    cfg = config.load()
    try:
        r = redis_client.get_redis()
        for span, limit, ttl, text, on in (('m', cfg['user_per_minute'], 70, '每分鐘', cfg['user_per_minute_on']),
                                           ('d', cfg['user_per_day'], 90000, '每天', cfg['user_per_day_on'])):
            if not on:
                continue
            key = _limit_key(user, span)
            count = r.incr(key)
            if count == 1:
                r.expire(key, ttl)
            if count > limit:
                raise AskError(f'問太快了：{text}最多 {limit} 次，請稍後再試。')
    except AskError:
        raise
    except Exception:
        return


def _log(entry: dict) -> None:
    try:
        get_db()[LOGS].insert_one({**entry, 'created_at': datetime.utcnow()})
    except Exception:
        pass


def _history(history) -> list:
    out = []
    for m in (history or [])[-HISTORY_MAX:]:
        if isinstance(m, dict) and m.get('role') in ('user', 'assistant') and (m.get('content') or '').strip():
            out.append({'role': m['role'], 'content': str(m['content'])[:HISTORY_CHARS]})
    return out


def ask(question: str, asker: str = '', source: str = 'discord', history=None) -> dict:
    """回傳 {answer, providers: [...], keys: [...], tools: [...], ms}；失敗丟 AskError。
    history：同一段對話前面的 [{role: user|assistant, content}]（舊的在前）。"""
    question = (question or '').strip()
    if not question:
        raise AskError('請輸入問題。')
    if len(question) > QUESTION_MAX:
        raise AskError(f'問題太長了（最多 {QUESTION_MAX} 字）。')
    cfg = config.load()
    if source != 'admin' and not cfg['enabled']:
        raise AskError('AI 問答目前沒有開放。')

    start = time.time()
    available = tools.available()
    messages = [{'role': 'system', 'content': system_prompt(cfg)}, *_history(history), {'role': 'user', 'content': question}]
    used_providers, used_keys, used_tools = [], [], []
    plan: dict = {}     # 同一題的多輪共用 key 順序（見 router.chat）
    answer = ''
    try:
        for round_no in range(MAX_ROUNDS):
            # 最後一輪不給工具，逼 AI 用手上的資料作答
            message, provider, key_name = router.chat(messages, available if round_no < MAX_ROUNDS - 1 else [], plan)
            used_providers.append(provider)
            used_keys.append(key_name)
            calls = message.get('tool_calls') or []
            if not calls:
                answer = (message.get('content') or '').strip()
                break
            messages.append({'role': 'assistant', 'content': message.get('content') or '', 'tool_calls': calls})
            for call in calls:
                fn = call.get('function') or {}
                used_tools.append({'name': fn.get('name'), 'arguments': fn.get('arguments')})
                messages.append({'role': 'tool', 'tool_call_id': call.get('id') or '', 'name': fn.get('name') or '',
                                 'content': tools.run(fn.get('name'), fn.get('arguments'))})
    except router.AllBusy as exc:
        _log({'question': question, 'asker': asker, 'source': source, 'providers': used_providers,
              'keys': used_keys, 'tools': used_tools, 'ok': False, 'error': str(exc), 'ms': int((time.time() - start) * 1000)})
        raise AskError('AI 暫時忙碌或沒有設定，請稍後再試。') from exc
    if not answer:
        answer = '抱歉，這個問題我整理不出答案，換個問法試試。'
    ms = int((time.time() - start) * 1000)
    _log({'question': question, 'asker': asker, 'source': source, 'providers': used_providers,
          'keys': used_keys, 'tools': used_tools, 'ok': True, 'history': len(_history(history)), 'answer': answer[:2000], 'ms': ms})
    return {'answer': answer, 'providers': used_providers, 'keys': used_keys, 'tools': used_tools, 'ms': ms}


def recent_logs(limit: int = 30) -> list:
    rows = get_db()[LOGS].find({}, {'_id': 0}).sort('created_at', -1).limit(max(1, min(limit, 200)))
    return list(rows)
