"""AI 問答的網路搜尋（工具 web_search）：資料庫查不到時，照「官方 → 論壇 → 影片」找公開資訊。

搜尋服務在後台「AI 問答 › 網路搜尋」設定（存在 ai_config 的 search：provider、api_key）：
  - tavily：https://tavily.com ，免費方案每月約 1,000 次、不用信用卡（include_domains 限定網站）
  - brave：https://brave.com/search/api/ ，每月約 $5 免費額度、要綁卡（用 site: 限定網站）
沒設就不提供 web_search 工具（AI 只能用資料庫）。
每月上限（search.monthly_limit，預設 950）：本月次數用到上限就不再打搜尋服務（快取的結果照給），
AI 也拿不到 web_search 工具，避免超過免費額度被收費。

只回標題、網址、摘要（不抓整頁），結果放 Redis 快取 1 小時、同樣的查詢不重打；每月用量記在 ai:search:<年月>。
"""

import hashlib
import json
import time
from datetime import datetime, timezone

import httpx

import src.redis_client as redis_client

TIMEOUT = 15
MAX_RESULTS = 6
CACHE_TTL = 3600
SNIPPET_MAX = 400

#: 範圍 → 網站（優先順序：官方 → 論壇 → 影片）
SCOPES = {
    'official': ['robertsspaceindustries.com', 'support.robertsspaceindustries.com'],
    'forum': ['reddit.com/r/starcitizen', 'robertsspaceindustries.com/spectrum', 'starcitizen.tools'],
    'video': ['youtube.com', 'bilibili.com'],
}
SCOPES['all'] = [d for k in ('official', 'forum', 'video') for d in SCOPES[k]]
SCOPE_LABELS = {'official': '官方', 'forum': '論壇／Wiki', 'video': '影片（YouTube、bilibili）', 'all': '全部'}
PROVIDERS = {'tavily': 'Tavily', 'brave': 'Brave Search'}

_memory: dict = {}


class SearchError(Exception):
    pass


def _r():
    try:
        r = redis_client.get_redis()
        r.ping()
        return r
    except Exception:
        return None


def _cache_get(key):
    r = _r()
    if r is not None:
        raw = r.get(key)
        return json.loads(raw) if raw else None
    hit = _memory.get(key)
    return hit[1] if hit and hit[0] > time.time() else None


def _cache_set(key, value):
    r = _r()
    if r is not None:
        r.set(key, json.dumps(value, ensure_ascii=False), ex=CACHE_TTL)
    else:
        _memory[key] = (time.time() + CACHE_TTL, value)


def _month() -> str:
    return datetime.now(timezone.utc).strftime('%Y%m')


def _count():
    name = f'ai:search:{_month()}'
    r = _r()
    if r is not None:
        r.incr(name)
        r.expire(name, 40 * 86400)
    else:
        exp, n = _memory.get(name, (time.time() + 40 * 86400, 0))
        _memory[name] = (exp, n + 1)


def month_usage() -> int:
    name = f'ai:search:{_month()}'
    r = _r()
    if r is not None:
        return int(r.get(name) or 0)
    return int((_memory.get(name) or (0, 0))[1])


def configured(cfg: dict = None) -> bool:
    from src.ai import config
    cfg = cfg if cfg is not None else (config.load().get('search') or {})
    return cfg.get('provider') in PROVIDERS and bool(cfg.get('api_key'))


def exhausted(cfg: dict = None) -> bool:
    """本月次數已經用到上限。"""
    from src.ai import config
    cfg = cfg if cfg is not None else (config.load().get('search') or {})
    limit = cfg.get('monthly_limit') or config.DEFAULT_SEARCH_MONTHLY_LIMIT
    return month_usage() >= limit


def usable(cfg: dict = None) -> bool:
    """有設定、而且本月還沒用完。"""
    from src.ai import config
    cfg = cfg if cfg is not None else (config.load().get('search') or {})
    return configured(cfg) and not exhausted(cfg)


def _tavily(api_key: str, query: str, domains: list) -> list:
    res = httpx.post('https://api.tavily.com/search', timeout=TIMEOUT,
                     headers={'Authorization': f'Bearer {api_key}'},
                     json={'query': query, 'max_results': MAX_RESULTS, 'search_depth': 'basic',
                           'include_domains': domains})
    if res.status_code >= 400:
        raise SearchError(f'Tavily 回 {res.status_code}：{res.text[:150]}')
    return [{'title': r.get('title'), 'url': r.get('url'), 'snippet': r.get('content'),
             'date': r.get('published_date')} for r in (res.json() or {}).get('results') or []]


def _brave(api_key: str, query: str, domains: list) -> list:
    sites = ' OR '.join(f'site:{d}' for d in domains)
    res = httpx.get('https://api.search.brave.com/res/v1/web/search', timeout=TIMEOUT,
                    headers={'X-Subscription-Token': api_key, 'Accept': 'application/json'},
                    params={'q': f'{query} ({sites})' if sites else query, 'count': MAX_RESULTS})
    if res.status_code >= 400:
        raise SearchError(f'Brave 回 {res.status_code}：{res.text[:150]}')
    rows = ((res.json() or {}).get('web') or {}).get('results') or []
    return [{'title': r.get('title'), 'url': r.get('url'), 'snippet': r.get('description'),
             'date': r.get('page_age') or r.get('age')} for r in rows]


def _call(provider: str, api_key: str, query: str, domains: list) -> list:
    """實際打搜尋服務（測試會替換這支）。"""
    try:
        if provider == 'tavily':
            return _tavily(api_key, query, domains)
        if provider == 'brave':
            return _brave(api_key, query, domains)
    except httpx.HTTPError as exc:
        raise SearchError(f'連線失敗：{exc.__class__.__name__}')
    raise SearchError('沒有設定搜尋服務')


def search(query: str, scope: str = 'all', cfg: dict = None) -> dict:
    """搜尋公開資訊。回傳 {found, scope, results: [{title, url, snippet, date}]}；沒設定或失敗丟 SearchError。"""
    from src.ai import config
    cfg = cfg or config.load().get('search') or {}
    provider, api_key = cfg.get('provider'), cfg.get('api_key')
    if provider not in PROVIDERS or not api_key:
        raise SearchError('還沒有設定網路搜尋')
    query = (query or '').strip()[:200]
    if not query:
        raise SearchError('沒有搜尋關鍵字')
    scope = scope if scope in SCOPES else 'all'
    key = 'ai:search:cache:' + hashlib.sha1(f'{provider}|{scope}|{query}'.encode()).hexdigest()
    cached = _cache_get(key)
    if cached is not None:
        return cached
    if exhausted(cfg):
        raise SearchError(f"本月網路搜尋已達上限（{cfg.get('monthly_limit')} 次），下個月 1 號（UTC）恢復")
    rows = _call(provider, api_key, f'Star Citizen {query}' if 'star citizen' not in query.lower() else query,
                 SCOPES[scope])
    _count()
    results = []
    for r in rows[:MAX_RESULTS]:
        if not r.get('url'):
            continue
        snippet = (r.get('snippet') or '').strip()
        results.append({'title': (r.get('title') or '').strip()[:200], 'url': r['url'],
                        'snippet': snippet[:SNIPPET_MAX] + ('…' if len(snippet) > SNIPPET_MAX else ''),
                        'date': r.get('date')})
    out = {'found': bool(results), 'scope': SCOPE_LABELS[scope], 'results': results}
    _cache_set(key, out)
    return out
