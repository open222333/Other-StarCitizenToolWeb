"""照順序呼叫 AI 供應商（OpenAI 相容 /chat/completions），被限流或出錯就冷卻並換下一家。

同一家可以有好幾把 key（見 config.py），冷卻與用量都是「每把 key」分開算，<id> = <供應商>:<key id>。
冷卻與用量放 Redis（多個 worker／機器人共用）：
  ai:cooldown:<id>         有值＝冷卻中（TTL 就是冷卻秒數）
  ai:count:<id>:<日期>      那天成功呼叫次數（留 8 天，給後台看近 7 天用量）
  ai:error:<id>            最後一次錯誤（給後台看，留 1 天）
  ai:quota:<id>            最後一次回應帶的剩餘額度（x-ratelimit-* 標頭，Groq／OpenAI 有、Gemini 沒有；留 2 天）
key 有設每日上限、今天已經用到上限時直接跳過，換下一把。
剩餘額度只從平常的回應順便讀，不會為了查額度另外發請求（那樣會吃額度）。
Redis 連不上時退回這個行程的記憶體（只是少了跨行程共用）。
"""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

import src.redis_client as redis_client
from src.ai import config

TIMEOUT = 25
COOLDOWN_RATE_LIMIT = 60      # 429 沒給 Retry-After 時
COOLDOWN_SERVER = 30          # 5xx／連線錯誤／逾時
COOLDOWN_CLIENT = 600         # 401／403／400：多半是 key 或模型設錯，等管理員改

_memory: dict = {}            # Redis 不能用時的備援 {key: (expire_ts, value)}


class AllBusy(Exception):
    """所有供應商都在冷卻、沒設定或都失敗。"""


class ProviderError(Exception):
    """cooldown＝這把 key 要冷卻幾秒；retry＝被限流時供應商說幾秒後可以再試（短的話同一把 key 等一下重試）。"""

    def __init__(self, message, cooldown, retry=None):
        super().__init__(message)
        self.cooldown = cooldown
        self.retry = retry


#: 被限流（429）時，等待時間在這個秒數以內就同一把 key 等一下重試，不冷卻、不換下一家
RETRY_WAIT_MAX = 20
#: 同一把 key 最多重試幾次
RETRY_TIMES = 2
#: 一題（一次 chat 呼叫）最多總共等幾秒，超過就照舊冷卻、換下一把
RETRY_BUDGET = 40
#: 429 沒說要等多久時，先等這麼久試一次
RETRY_DEFAULT = 3
_RETRY_BODY_RE = re.compile(r'(?:retry(?:Delay)?|try again)["\s:]*(?:in\s*)?["\s]*([0-9.]+)\s*(ms|s)\b', re.IGNORECASE)


def _retry_after(res) -> Optional[float]:
    """429 回應 → 建議幾秒後再試：retry-after 標頭 → x-ratelimit-reset-* 標頭 → 內文的 retry in Xs／retryDelay。"""
    h = res.headers
    try:
        if h.get('retry-after'):
            return float(h.get('retry-after'))
    except ValueError:
        pass
    waits = [w for w in (_seconds(h.get('x-ratelimit-reset-requests')), _seconds(h.get('x-ratelimit-reset-tokens')))
             if w is not None]
    if waits:
        return min(waits) if all(w > 0 for w in waits) else max(waits)
    m = _RETRY_BODY_RE.search(res.text or '')
    if m:
        n = float(m.group(1))
        return n / 1000 if m.group(2).lower() == 'ms' else n
    return None


def _r():
    try:
        r = redis_client.get_redis()
        r.ping()
        return r
    except Exception:
        return None


def _set(name, value, ttl):
    r = _r()
    if r is not None:
        r.set(name, value, ex=max(1, int(ttl)))
    else:
        _memory[name] = (time.time() + ttl, value)


def _get(name):
    r = _r()
    if r is not None:
        return r.get(name)
    hit = _memory.get(name)
    if hit and hit[0] > time.time():
        return hit[1]
    _memory.pop(name, None)
    return None


def _ttl(name) -> int:
    r = _r()
    if r is not None:
        return max(0, int(r.ttl(name) or 0))
    hit = _memory.get(name)
    return max(0, int(hit[0] - time.time())) if hit else 0


def _today() -> str:
    return datetime.now(timezone.utc).strftime('%Y%m%d')


def _days(n: int) -> list:
    now = datetime.now(timezone.utc)
    return [(now - timedelta(days=i)).strftime('%Y%m%d') for i in range(n)]


def _kid(p: dict) -> str:
    return f"{p['key']}:{p.get('key_id') or 'legacy'}"


def _count_ok(kid):
    name = f'ai:count:{kid}:{_today()}'
    r = _r()
    if r is not None:
        r.incr(name)
        r.expire(name, 8 * 86400)
    else:
        exp, val = _memory.get(name, (time.time() + 8 * 86400, 0))
        _memory[name] = (exp, int(val) + 1)


def cooldown(kid, seconds, message=''):
    _set(f'ai:cooldown:{kid}', '1', seconds)
    if message:
        _set(f'ai:error:{kid}', f'{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC {message}', 86400)


_DURATION = re.compile(r'(\d+(?:\.\d+)?)(ms|h|m|s)')
_UNIT = {'h': 3600, 'm': 60, 's': 1, 'ms': 0.001}


def _seconds(text) -> float:
    """x-ratelimit-reset-* 的時間長度（'2m59.56s'、'7.66s'、'120ms'、'1h0m0s'）→ 秒；看不懂回 None。"""
    text = str(text or '').strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    parts = _DURATION.findall(text)
    return sum(float(n) * _UNIT[u] for n, u in parts) if parts else None


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def parse_quota(headers, now: datetime = None) -> dict:
    """回應標頭 → {requests: {limit, remaining, reset_at}, tokens: {...}, at}；沒有任何 x-ratelimit 標頭回 None。"""
    now = now or datetime.now(timezone.utc)
    out = {}
    for kind in ('requests', 'tokens'):
        limit = _int(headers.get(f'x-ratelimit-limit-{kind}'))
        remaining = _int(headers.get(f'x-ratelimit-remaining-{kind}'))
        if limit is None and remaining is None:
            continue
        wait = _seconds(headers.get(f'x-ratelimit-reset-{kind}'))
        out[kind] = {'limit': limit, 'remaining': remaining,
                     'reset_at': (now + timedelta(seconds=wait)).isoformat() if wait is not None else None}
    if not out:
        return None
    out['at'] = now.isoformat()
    return out


def _save_quota(kid: str, headers):
    try:
        quota = parse_quota(headers)
        if quota:
            _set(f'ai:quota:{kid}', json.dumps(quota), 2 * 86400)
    except Exception:
        pass


def _quota(kid: str):
    raw = _get(f'ai:quota:{kid}')
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _key_status(kid: str) -> dict:
    days = _days(7)
    counts = [int(_get(f'ai:count:{kid}:{d}') or 0) for d in days]
    return {
        'cooldown': _ttl(f'ai:cooldown:{kid}') if _get(f'ai:cooldown:{kid}') else 0,
        'today': counts[0],
        'week': sum(counts),
        'last_error': _get(f'ai:error:{kid}') or '',
        'quota': _quota(kid),
    }


def runtime_status() -> dict:
    """每家目前狀態：{家: {cooldown, today, week, last_error, keys: {key id: {cooldown, today, week, last_error}}}}。

    家的 cooldown：啟用的 key 全部都在冷卻時取最短的剩餘秒數，否則 0；today／week 是各把加總；
    last_error 取最新的一則。
    """
    cfg = config.load()
    out = {}
    for key in config.PROVIDERS:
        keys = {k['id']: {**_key_status(f"{key}:{k['id']}"), 'enabled': k['enabled']} for k in cfg['providers'][key]['keys']}
        active = [v for v in keys.values() if v['enabled']]
        errors = sorted((v['last_error'] for v in keys.values() if v['last_error']), reverse=True)
        out[key] = {
            'cooldown': min(v['cooldown'] for v in active) if active and all(v['cooldown'] for v in active) else 0,
            'today': sum(v['today'] for v in keys.values()),
            'week': sum(v['week'] for v in keys.values()),
            'last_error': errors[0] if errors else '',
            'keys': {kid: {k: v for k, v in st.items() if k != 'enabled'} for kid, st in keys.items()},
        }
    return out


def _post(provider: dict, payload: dict) -> dict:
    """送出一次請求；把各種失敗轉成 ProviderError（帶冷卻秒數）。測試會替換這支。"""
    try:
        res = httpx.post(f"{provider['base_url']}/chat/completions", json=payload, timeout=TIMEOUT,
                         headers={'Authorization': f"Bearer {provider['api_key']}"})
    except httpx.TimeoutException:
        raise ProviderError('逾時', COOLDOWN_SERVER)
    except httpx.HTTPError as exc:
        raise ProviderError(f'連線失敗：{exc.__class__.__name__}', COOLDOWN_SERVER)
    if provider.get('key'):
        _save_quota(_kid(provider), res.headers)
    if res.status_code == 429:
        hint = _retry_after(res)
        wait = int(hint) if hint is not None else COOLDOWN_RATE_LIMIT
        raise ProviderError('額度用完／被限流（429）', max(5, min(wait, 86400)),
                            retry=hint if hint is not None else RETRY_DEFAULT)
    if res.status_code >= 500:
        raise ProviderError(f'伺服器錯誤（{res.status_code}）', COOLDOWN_SERVER)
    if res.status_code >= 400:
        text = res.text or ''
        if res.status_code == 404 or 'model_not_found' in text or 'no longer available' in text:
            raise ProviderError(f'模型「{provider.get("model")}」已下架或沒有權限，請到後台「AI 問答」換模型'
                                f'（{res.status_code}）：{text[:150]}', COOLDOWN_CLIENT)
        raise ProviderError(f'請求被拒（{res.status_code}）：{text[:200]}', COOLDOWN_CLIENT)
    try:
        return res.json()
    except ValueError:
        raise ProviderError('回應不是 JSON', COOLDOWN_SERVER)


def _post_retrying(p: dict, payload: dict, budget: dict) -> dict:
    """送出；被限流而且供應商說的等待時間短（≤ RETRY_WAIT_MAX）就同一把 key 等一下重試，
    不要一被限流就冷卻 60 秒、換下一家（兩個人同時問時，常常只是那一分鐘的 token 用完，幾秒後就好）。"""
    for attempt in range(RETRY_TIMES + 1):
        try:
            return _post(p, payload)
        except ProviderError as exc:
            wait = exc.retry
            if wait is None or attempt == RETRY_TIMES or wait > RETRY_WAIT_MAX or wait > budget['left']:
                raise
            wait = max(0.0, wait) + 0.5
            budget['left'] -= wait
            time.sleep(wait)
    raise ProviderError('重試後仍失敗', COOLDOWN_SERVER)


def _next_turn() -> int:
    """輪流用的計數（Redis 共用，多個 worker／機器人一起輪）。"""
    r = _r()
    if r is not None:
        try:
            return int(r.incr('ai:rr'))
        except Exception:
            pass
    n = int(_memory.get('ai:rr', (0, 0))[1]) + 1
    _memory['ai:rr'] = (time.time() + 86400 * 365, n)
    return n


def plan_providers() -> list:
    """這一題要依序試的 key。照順序：後台的順序；輪流：參與輪流的 key 每題從下一把開始轉一格，
    「只當備援」的接在最後（其他都不能用時才用）。"""
    providers = config.active_providers()
    if config.load().get('strategy') != 'round_robin':
        return providers
    rotating = [p for p in providers if not p.get('backup_only')]
    backup = [p for p in providers if p.get('backup_only')]
    if rotating:
        i = _next_turn() % len(rotating)
        rotating = rotating[i:] + rotating[:i]
    return rotating + backup


def chat(messages: list, tools: list, plan: dict = None) -> tuple:
    """回傳 (assistant message dict, 供應商 key, 用的那把 key 的名稱)。全部失敗丟 AllBusy。

    plan：同一題的多輪（查資料 → 再問）共用的 dict。第一輪決定這題的 key 順序（輪流時轉一格），
    之後幾輪從上一輪成功的那把開始——同一題盡量用同一家，不要查到一半換家（各家的工具呼叫格式不完全一樣）。
    """
    if plan is not None and plan.get('providers'):
        providers = plan['providers']
    else:
        providers = plan_providers()
        if plan is not None:
            plan['providers'] = providers
    if not providers:
        raise AllBusy('還沒有設定任何 AI 供應商的 API key')
    errors = []
    budget = {'left': RETRY_BUDGET}
    for p in providers:
        kid = _kid(p)
        name = p.get('key_label') or p['label']
        if _get(f'ai:cooldown:{kid}'):
            errors.append(f'{name} 冷卻中')
            continue
        if p.get('daily_limit') and int(_get(f'ai:count:{kid}:{_today()}') or 0) >= p['daily_limit']:
            errors.append(f"{name} 今天已用到上限 {p['daily_limit']} 次")
            continue
        payload = {'model': p['model'], 'messages': messages}
        if not p.get('no_temperature'):
            payload['temperature'] = 0.2
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        try:
            body = _post_retrying(p, payload, budget)
            choice = (body.get('choices') or [{}])[0]
            message = choice.get('message')
            if not isinstance(message, dict):
                raise ProviderError('回應格式不對', COOLDOWN_SERVER)
        except ProviderError as exc:
            cooldown(kid, exc.cooldown, str(exc))
            errors.append(f'{name}：{exc}')
            continue
        _count_ok(kid)
        if plan is not None:
            plan['providers'] = [p] + [x for x in providers if x is not p]
        return message, p['key'], name
    raise AllBusy('；'.join(errors) or 'AI 暫時無法使用')
