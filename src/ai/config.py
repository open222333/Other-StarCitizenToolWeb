"""AI 問答的後台設定（app_settings 的 ai_config 一筆）。

API key 是機密：status() 只回「有沒有設定、末 4 碼」，不會把完整 key 回給前端，也不寫進操作紀錄。

同一家可以有好幾把 key（例如朋友各自提供的免費 key）：providers.<家>.keys = [{id, api_key, owner, enabled,
daily_limit, created_at}]。照順序用，某把被限流／出錯就冷卻那一把、換同一家的下一把；同一家都不能用才換下一家。
daily_limit＝這把 key 每天最多用幾次（沒填＝不限），到了就換下一把，不會把提供者的額度用光。
舊版只有一把（providers.<家>.api_key），讀取時當成清單的第一把（id＝legacy），下次儲存就改存成清單。
"""

import secrets
from datetime import datetime

from src.mongo import get_db

CONFIG_ID = 'ai_config'
KEY_MAX = 300
MODEL_MAX = 100
OWNER_MAX = 40
KEYS_MAX = 20            # 每家最多幾把
DAILY_LIMIT_MAX = 100000

#: 支援的供應商（OpenAI 相容 API）；模型名稱後台可以改，這裡只是預設值
PROVIDERS = {
    'gemini': {
        'label': 'Google Gemini',
        'base_url': 'https://generativelanguage.googleapis.com/v1beta/openai',
        'default_model': 'gemini-3.5-flash-lite',
        'key_url': 'https://aistudio.google.com/apikey',
    },
    'groq': {
        'label': 'Groq',
        'base_url': 'https://api.groq.com/openai/v1',
        'default_model': 'openai/gpt-oss-120b',
        'key_url': 'https://console.groq.com/keys',
    },
    'openai': {
        'label': 'OpenAI（ChatGPT）',
        'base_url': 'https://api.openai.com/v1',
        'default_model': 'gpt-5.4-mini',
        'key_url': 'https://platform.openai.com/api-keys',
        # GPT-5 系列只接受預設的 temperature，帶了會 400
        'no_temperature': True,
    },
    # Cerebras 2026-07 起沒有免費額度（綁卡才有一次性 5 美元、30 天試用），要付費才能長期用
    'cerebras': {
        'label': 'Cerebras（沒有免費額度）',
        'base_url': 'https://api.cerebras.ai/v1',
        'default_model': 'gpt-oss-120b',
        'key_url': 'https://cloud.cerebras.ai/',
    },
    'openrouter': {
        'label': 'OpenRouter（免費模型）',
        'base_url': 'https://openrouter.ai/api/v1',
        'default_model': 'openai/gpt-oss-120b:free',
        'key_url': 'https://openrouter.ai/settings/keys',
        # 模型清單幾百個、大多付費：只收免費（:free 或價格 0）而且支援工具呼叫的
        'free_only': True,
    },
    # 以下四家（Z1–Z4，2026-12 查的現況）：免費但各有限制，後台說明寫在 label 裡
    # NVIDIA NIM（build.nvidia.com）：免費開發者帳號、每分鐘約 40 次，條款限開發／測試用途
    'nvidia': {
        'label': 'NVIDIA NIM（免費試用，每分鐘約 40 次）',
        'base_url': 'https://integrate.api.nvidia.com/v1',
        'default_model': 'openai/gpt-oss-120b',
        'key_url': 'https://build.nvidia.com/settings/api-keys',
    },
    # Mistral：Free mode（原 Experiment 計畫）不用綁卡，但免費方案的請求可能被拿去訓練模型（後台可關）
    'mistral': {
        'label': 'Mistral（免費模式，資料可能用於訓練）',
        'base_url': 'https://api.mistral.ai/v1',
        'default_model': 'mistral-small-latest',
        'key_url': 'https://console.mistral.ai/api-keys',
    },
    # Cloudflare Workers AI：每天 10,000 neurons 免費；網址要帶帳號 ID（後台填 account_id）
    'cloudflare': {
        'label': 'Cloudflare Workers AI（每天 10,000 neurons）',
        'base_url': 'https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1',
        'default_model': '@cf/openai/gpt-oss-120b',
        'key_url': 'https://dash.cloudflare.com/profile/api-tokens',
        'needs_account': True,
    },
    # Cohere：試用 key 每月 1,000 次、條款不能商用（公會內部工具使用前請自行確認）
    'cohere': {
        'label': 'Cohere（試用 key 每月 1,000 次）',
        'base_url': 'https://api.cohere.ai/compatibility/v1',
        'default_model': 'command-a-03-2025',
        'key_url': 'https://dashboard.cohere.com/api-keys',
    },
}
DEFAULT_ORDER = ['gemini', 'groq', 'openrouter', 'nvidia', 'mistral', 'cloudflare', 'cohere', 'cerebras', 'openai']
ACCOUNT_ID_MAX = 64


def base_url_of(key: str, p: dict = None) -> str:
    """供應商的 API 網址；Cloudflare 這種網址要帶帳號 ID 的，用後台填的 account_id 補上（沒填回空字串）。"""
    meta = PROVIDERS[key]
    if not meta.get('needs_account'):
        return meta['base_url']
    account = ((p or {}).get('account_id') or '').strip()
    return meta['base_url'].format(account_id=account) if account else ''

RULES_MAX = 4000
#: 預設回答規範（後台「AI 問答 › 回答規範」可以改；清空或「恢復預設」就用這份）
DEFAULT_RULES = '''你是星際公民（Star Citizen）公會工具網站的 AI 助理，用繁體中文回答，可以像一般聊天一樣回答各種問題。

【查資料的順序】
1. 先查資料庫：公會資料（誰有什麼物品、藍圖、船艦）、價格與哪裡買、船艦與物品規格、物品分類清單、藍圖配方、任務、礦物、地點、維克洛交易，一定要先用工具查。
2. 資料庫查不到，再用網路搜尋（web_search），依序：official（官方網站、官方支援）→ forum（Reddit、Spectrum、星際公民 Wiki）→ video（YouTube、bilibili）。
3. 都查不到就直接說查不到，可以建議玩家去哪裡找。

【不能編造】
- 物品、船艦、任務、地點的名稱和數字，只能寫工具或搜尋結果裡有的；沒查到的不要猜、不要自己列清單。
- 要「列出有哪些」（例如有哪些 FPS 武器）一定用 item_search，只列查到的。
- 用到網路搜尋的內容，要附上來源網址，並註明是網路資料。
- 遊戲玩法、機制、劇情、閒聊可以用你自己的知識回答，但那段開頭要標「（一般知識，可能已過時）」，因為遊戲常改版。

【格式】
- 船艦價格分兩種，分開列：遊戲內價格寫 aUEC，官網現金價寫美金（USD）。
- 數量、地點、玩家名稱照工具結果原樣寫；名稱有中文就用中文，必要時附英文。
- 回答簡短、用條列；超過 10 筆只列前 10 筆並說還有多少。
- 對話裡前面提過的東西（例如「那租的呢？」）照前文理解。'''
SEARCH_PROVIDERS = ('tavily', 'brave')
#: 網路搜尋每月上限（預設留一點緩衝，免得超過免費額度被收費）
DEFAULT_SEARCH_MONTHLY_LIMIT = 950
SEARCH_MONTHLY_LIMIT_MAX = 100000

#: 以前的預設模型，已被供應商下架（2026：gemini-2.5-flash 不開放新使用者、Groq 8/16 關掉 llama-3.3-70b）。
#: 資料庫裡存的是這些就當成沒設定，改用現在的預設值，管理員不用手動改。
RETIRED_DEFAULTS = {
    'gemini': {'gemini-2.5-flash'},
    'groq': {'llama-3.3-70b-versatile'},
}
DEFAULT_LIMITS = {'user_per_minute': 3, 'user_per_day': 50}
#: 對話記憶：同一個人在同一個頻道閒置幾分鐘內再 /ask 會接上前文（src/ai/conversation.py），範圍 5 分鐘～7 天
DEFAULT_CONVERSATION_MINUTES = 60
#: Discord 同時回答幾題（其他人排隊，bot/cogs/ask.py 的 AskQueue）；免費額度小，預設一次一題
DEFAULT_CONCURRENCY = 1
#: 分配方式：order＝照順序（第一家能用就一直用，不能用才換下一家）、round_robin＝輪流（每一題換下一把 key）
STRATEGIES = ('order', 'round_robin')
CONCURRENCY_RANGE = (1, 5)
CONVERSATION_MINUTES_RANGE = (5, 7 * 24 * 60)


def _col():
    return get_db()['app_settings']


def _mask(key: str) -> str:
    return '••••' + key[-4:] if len(key) > 4 else '••••'


def _new_id() -> str:
    return secrets.token_hex(4)


def key_format_ok(api_key: str) -> bool:
    """API key 只會是可見的英數符號（ASCII、沒有空白）。貼成中文說明文字之類的，送出時 HTTP 標頭會直接編碼失敗。"""
    return bool(api_key) and api_key.isascii() and api_key.isprintable() and not any(c.isspace() for c in api_key)


def _keys_of(p: dict) -> list:
    """存的 key 清單（相容舊版單一 api_key）。格式不對的 key（invalid）一律當作停用，後台標出來。"""
    keys = p.get('keys')
    if isinstance(keys, list):
        out = []
        for k in keys:
            if isinstance(k, dict) and (k.get('api_key') or '').strip() and k.get('id'):
                ok = key_format_ok(k['api_key'].strip())
                out.append({'id': str(k['id']), 'api_key': k['api_key'].strip(), 'owner': (k.get('owner') or '').strip(),
                            'enabled': k.get('enabled', True) is not False and ok, 'invalid': not ok,
                            'daily_limit': k.get('daily_limit') if isinstance(k.get('daily_limit'), int) else None,
                            'created_at': k.get('created_at')})
        return out
    legacy = (p.get('api_key') or '').strip()
    ok = key_format_ok(legacy)
    return [{'id': 'legacy', 'api_key': legacy, 'owner': '', 'enabled': ok, 'invalid': not ok, 'daily_limit': None,
             'created_at': None}] if legacy else []


def load() -> dict:
    """完整設定（含 API key，只給後端用）。缺的欄位補預設值。"""
    doc = _col().find_one({'_id': CONFIG_ID}) or {}
    saved = doc.get('providers') or {}
    providers = {}
    for key, meta in PROVIDERS.items():
        p = saved.get(key) or {}
        model = (p.get('model') or '').strip()
        if model in RETIRED_DEFAULTS.get(key, ()):
            model = ''
        keys = _keys_of(p)
        providers[key] = {
            'enabled': p.get('enabled', True) is not False,
            # 輪流時不參與輪流、只在其他家都不能用時才用（例如付費的 OpenAI）
            'backup_only': bool(p.get('backup_only')),
            'keys': keys,
            # 第一把能用的 key（模型清單排程、相容舊程式用）
            'api_key': next((k['api_key'] for k in keys if k['enabled']), ''),
            'model': model or meta['default_model'],
            'account_id': (p.get('account_id') or '').strip(),
        }
    order = [k for k in (doc.get('order') or []) if k in PROVIDERS]
    order += [k for k in DEFAULT_ORDER if k not in order]
    return {
        'enabled': bool(doc.get('enabled', False)),
        'order': order,
        'providers': providers,
        'user_per_minute': int(doc.get('user_per_minute') or DEFAULT_LIMITS['user_per_minute']),
        'user_per_day': int(doc.get('user_per_day') or DEFAULT_LIMITS['user_per_day']),
        'conversation_minutes': int(doc.get('conversation_minutes') or DEFAULT_CONVERSATION_MINUTES),
        'concurrency': int(doc.get('concurrency') or DEFAULT_CONCURRENCY),
        'strategy': doc.get('strategy') if doc.get('strategy') in STRATEGIES else 'order',
        # 每人限流可以分別關掉（關掉＝不限次數），預設開
        'user_per_minute_on': doc.get('user_per_minute_on', True) is not False,
        'user_per_day_on': doc.get('user_per_day_on', True) is not False,
        'rules': (doc.get('rules') or '').strip() or DEFAULT_RULES,
        'rules_custom': bool((doc.get('rules') or '').strip()),
        'search': {'provider': (doc.get('search') or {}).get('provider') or '',
                   'api_key': (doc.get('search') or {}).get('api_key') or '',
                   'monthly_limit': int((doc.get('search') or {}).get('monthly_limit') or DEFAULT_SEARCH_MONTHLY_LIMIT)},
        'updated_at': doc.get('updated_at'),
        'updated_by': doc.get('updated_by'),
    }


def key_label(provider: str, k: dict, index: int = None) -> str:
    """給人看的 key 名稱：「Groq #2（小明）」。"""
    meta = PROVIDERS.get(provider, {})
    num = f' #{index + 1}' if index is not None else ''
    return f"{meta.get('label', provider)}{num}" + (f"（{k['owner']}）" if k.get('owner') else '')


def active_providers() -> list:
    """照順序、有啟用的供應商底下每一把啟用的 key（同一家的 key 排在一起）：
    [{key, key_id, key_label, label, base_url, model, api_key, daily_limit, no_temperature}]。"""
    from src.ai import models
    cfg = load()
    out = []
    for key in cfg['order']:
        p = cfg['providers'][key]
        if not p['enabled']:
            continue
        model = p['model']
        # 模型清單（排程更新）顯示這個模型已停用：改用預設模型（預設也停用就照原設定送，讓錯誤訊息提醒管理員）
        gone = models.disabled_set(key)
        if model in gone and PROVIDERS[key]['default_model'] not in gone:
            model = PROVIDERS[key]['default_model']
        base_url = base_url_of(key, p)
        if not base_url:
            continue     # Cloudflare 沒填帳號 ID：不能用
        for i, k in enumerate(p['keys']):
            if not k['enabled']:
                continue
            out.append({'key': key, 'key_id': k['id'], 'key_label': key_label(key, k, i),
                        'label': PROVIDERS[key]['label'], 'base_url': base_url,
                        'model': model, 'api_key': k['api_key'], 'daily_limit': k['daily_limit'],
                        'no_temperature': bool(PROVIDERS[key].get('no_temperature')),
                        'backup_only': p['backup_only']})
    return out


def status() -> dict:
    """給後台看的設定（key 只給末 4 碼）。model_disabled＝模型清單顯示這個模型已停用（實際會改用預設模型）。"""
    from src.ai import models
    cfg = load()
    gone = {key: models.disabled_set(key) for key in PROVIDERS}

    def one(key):
        p = cfg['providers'][key]
        keys = [{'id': k['id'], 'owner': k['owner'], 'enabled': k['enabled'], 'daily_limit': k['daily_limit'],
                 'masked_key': _mask(k['api_key']) if not k.get('invalid') else '格式不對', 'invalid': bool(k.get('invalid')),
                 'created_at': k['created_at']} for k in p['keys']]
        return {
            'key': key, 'label': PROVIDERS[key]['label'], 'key_url': PROVIDERS[key]['key_url'],
            'default_model': PROVIDERS[key]['default_model'],
            'enabled': p['enabled'], 'backup_only': p['backup_only'],
            'model': p['model'], 'model_disabled': p['model'] in gone[key],
            'needs_account': bool(PROVIDERS[key].get('needs_account')), 'account_id': p['account_id'],
            'has_key': any(k['enabled'] for k in keys),
            'masked_key': next((k['masked_key'] for k in keys if k['enabled']), ''),
            'keys': keys,
        }
    return {
        'enabled': cfg['enabled'],
        'order': cfg['order'],
        'user_per_minute': cfg['user_per_minute'],
        'user_per_day': cfg['user_per_day'],
        'conversation_minutes': cfg['conversation_minutes'],
        'concurrency': cfg['concurrency'],
        'strategy': cfg['strategy'],
        'user_per_minute_on': cfg['user_per_minute_on'],
        'user_per_day_on': cfg['user_per_day_on'],
        'rules': cfg['rules'],
        'rules_custom': cfg['rules_custom'],
        'default_rules': DEFAULT_RULES,
        'rules_max': RULES_MAX,
        'search': {'provider': cfg['search']['provider'], 'masked_key': _mask(cfg['search']['api_key']),
                   'has_key': bool(cfg['search']['api_key']), 'month_usage': _search_usage(),
                   'monthly_limit': cfg['search']['monthly_limit'], 'monthly_limit_max': SEARCH_MONTHLY_LIMIT_MAX},
        'updated_at': cfg['updated_at'],
        'updated_by': cfg['updated_by'],
        'models_synced_at': models.last_synced_at(),
        'providers': [one(key) for key in cfg['order']],
    }


def _search_usage() -> int:
    try:
        from src.ai import websearch
        return websearch.month_usage()
    except Exception:
        return 0


def _clean_key(raw, label) -> str:
    api_key = raw.strip() if isinstance(raw, str) else None
    if api_key is None or not api_key or len(api_key) > KEY_MAX or any(c.isspace() for c in api_key):
        raise ValueError(f'{label} 的 API key 格式錯誤')
    if not key_format_ok(api_key):
        raise ValueError(f'{label} 的 API key 只會是英文、數字與符號，請確認貼的是 key 本身')
    return api_key


def _merge_keys(key: str, old: list, items) -> list:
    """providers.<家>.keys 整份換掉：有 id＝改原本那把（api_key 沒帶＝不動），沒 id＝新增（一定要有 api_key），
    原本有、這次沒列＝刪掉。順序照這次的清單。"""
    label = PROVIDERS[key]['label']
    if not isinstance(items, list) or len(items) > KEYS_MAX:
        raise ValueError(f'{label} 的 key 清單格式錯誤（最多 {KEYS_MAX} 把）')
    by_id = {k['id']: k for k in old}
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            raise ValueError(f'{label} 的 key 清單格式錯誤')
        kid = it.get('id')
        base = by_id.get(kid) if kid else None
        if kid and base is None:
            raise ValueError(f'{label} 找不到要修改的 key')
        if kid and kid in seen:
            raise ValueError(f'{label} 的 key 重複')
        owner = it.get('owner', base['owner'] if base else '')
        if not isinstance(owner, str) or len(owner.strip()) > OWNER_MAX:
            raise ValueError(f'提供者名稱最多 {OWNER_MAX} 字')
        limit = it.get('daily_limit', base['daily_limit'] if base else None)
        if limit in ('', None):
            limit = None
        else:
            try:
                limit = int(limit)
            except (TypeError, ValueError):
                raise ValueError('每日上限要是數字')
            if not 1 <= limit <= DAILY_LIMIT_MAX:
                raise ValueError(f'每日上限要在 1–{DAILY_LIMIT_MAX} 之間（不限就留空）')
        if 'api_key' in it and (it['api_key'] or base is None):
            api_key = _clean_key(it['api_key'], label)
        elif base is not None:
            api_key = base['api_key']
        else:
            raise ValueError(f'{label} 新增的 key 沒有填 API key')
        new_id = base['id'] if base and base['id'] != 'legacy' else _new_id()
        if kid:
            seen.add(kid)
        if any(o['api_key'] == api_key for o in out):
            raise ValueError(f'{label} 有兩把一樣的 API key')
        # 原本格式不對（被當成停用）、這次換了新 key：直接啟用
        fixed = bool(base and base.get('invalid') and api_key != base['api_key'])
        out.append({'id': new_id, 'api_key': api_key, 'owner': owner.strip(),
                    'enabled': fixed or bool(it.get('enabled', base['enabled'] if base else True)),
                    'daily_limit': limit,
                    'created_at': (base or {}).get('created_at') or datetime.utcnow()})
    return out


def update(data: dict, updated_by: str = '') -> dict:
    """部分更新：enabled、order、user_per_minute、user_per_day、user_per_minute_on、user_per_day_on（關掉＝不限）、conversation_minutes、concurrency、strategy（order／round_robin）、rules（回答規範，空字串＝恢復預設）、search.{provider, api_key, monthly_limit}、providers.{key}.{enabled, backup_only, model, keys}。

    keys：整份清單，見 _merge_keys。舊格式 providers.{key}.api_key 也收：空字串＝全部清掉、
    有值＝改第一把（沒有就新增一把）。格式不對丟 ValueError（訊息直接給管理員看）。
    """
    if not isinstance(data, dict):
        raise ValueError('設定格式錯誤')
    sets: dict = {}
    unsets: dict = {}
    if 'enabled' in data:
        sets['enabled'] = bool(data['enabled'])
    if 'order' in data:
        order = data['order']
        if not isinstance(order, list) or any(k not in PROVIDERS for k in order) or len(set(order)) != len(order):
            raise ValueError('供應商順序格式錯誤')
        sets['order'] = order + [k for k in DEFAULT_ORDER if k not in order]
    if 'strategy' in data:
        if data['strategy'] not in STRATEGIES:
            raise ValueError('分配方式只能是照順序或輪流')
        sets['strategy'] = data['strategy']
    if 'concurrency' in data:
        lo, hi = CONCURRENCY_RANGE
        try:
            value = int(data['concurrency'])
        except (TypeError, ValueError):
            raise ValueError('同時回答題數要是數字')
        if not lo <= value <= hi:
            raise ValueError(f'同時回答題數要在 {lo}–{hi} 之間')
        sets['concurrency'] = value
    if 'conversation_minutes' in data:
        lo, hi = CONVERSATION_MINUTES_RANGE
        try:
            value = int(data['conversation_minutes'])
        except (TypeError, ValueError):
            raise ValueError('對話記憶的分鐘數要是數字')
        if not lo <= value <= hi:
            raise ValueError(f'對話記憶要在 {lo} 分鐘～7 天（{hi} 分鐘）之間')
        sets['conversation_minutes'] = value
    for field in ('user_per_minute_on', 'user_per_day_on'):
        if field in data:
            sets[field] = bool(data[field])
    for field, lo, hi in (('user_per_minute', 1, 60), ('user_per_day', 1, 5000)):
        if field in data:
            try:
                value = int(data[field])
            except (TypeError, ValueError):
                raise ValueError('限流次數要是數字')
            if not lo <= value <= hi:
                raise ValueError(f'限流次數要在 {lo}–{hi} 之間')
            sets[field] = value
    if 'rules' in data:
        rules = data['rules']
        if not isinstance(rules, str):
            raise ValueError('回答規範格式錯誤')
        rules = rules.replace('\r\n', '\n').strip()
        if len(rules) > RULES_MAX:
            raise ValueError(f'回答規範最多 {RULES_MAX} 字')
        if not rules or rules == DEFAULT_RULES:
            unsets['rules'] = ''
        else:
            sets['rules'] = rules
    search = data.get('search')
    if search is not None:
        if not isinstance(search, dict):
            raise ValueError('網路搜尋設定格式錯誤')
        if 'provider' in search:
            if search['provider'] not in ('', None) + SEARCH_PROVIDERS:
                raise ValueError('不支援這個搜尋服務')
            sets['search.provider'] = search['provider'] or ''
        if 'monthly_limit' in search:
            try:
                value = int(search['monthly_limit'])
            except (TypeError, ValueError):
                raise ValueError('每月搜尋上限要是數字')
            if not 1 <= value <= SEARCH_MONTHLY_LIMIT_MAX:
                raise ValueError(f'每月搜尋上限要在 1–{SEARCH_MONTHLY_LIMIT_MAX} 之間')
            sets['search.monthly_limit'] = value
        if 'api_key' in search:
            raw = search['api_key']
            if isinstance(raw, str) and not raw.strip():
                sets['search.api_key'] = ''
            else:
                sets['search.api_key'] = _clean_key(raw, '網路搜尋')
    providers = data.get('providers')
    if providers is not None:
        if not isinstance(providers, dict) or any(k not in PROVIDERS for k in providers):
            raise ValueError('供應商設定格式錯誤')
        current = load()['providers']
        for key, p in providers.items():
            if not isinstance(p, dict):
                raise ValueError('供應商設定格式錯誤')
            if 'enabled' in p:
                sets[f'providers.{key}.enabled'] = bool(p['enabled'])
            if 'backup_only' in p:
                sets[f'providers.{key}.backup_only'] = bool(p['backup_only'])
            if 'model' in p:
                model = (p['model'] or '').strip() if isinstance(p['model'], str) else None
                if model is None or len(model) > MODEL_MAX or any(c.isspace() for c in model):
                    raise ValueError(f'{PROVIDERS[key]["label"]} 的模型名稱格式錯誤')
                sets[f'providers.{key}.model'] = model
            if 'account_id' in p:
                acc = p['account_id'] if isinstance(p['account_id'], str) else None
                if acc is None or len(acc.strip()) > ACCOUNT_ID_MAX or not all(c.isalnum() or c in '-_' for c in acc.strip()):
                    raise ValueError(f'{PROVIDERS[key]["label"]} 的帳號 ID 格式錯誤')
                sets[f'providers.{key}.account_id'] = acc.strip()
            keys = None
            if 'keys' in p:
                keys = _merge_keys(key, current[key]['keys'], p['keys'])
            elif 'api_key' in p:
                old = current[key]['keys']
                if isinstance(p['api_key'], str) and not p['api_key'].strip():
                    keys = []
                else:
                    api_key = _clean_key(p['api_key'], PROVIDERS[key]['label'])
                    keys = ([{**old[0], 'api_key': api_key}] + old[1:]) if old else \
                        [{'id': _new_id(), 'api_key': api_key, 'owner': '', 'enabled': True, 'daily_limit': None,
                          'created_at': datetime.utcnow()}]
                    if keys[0]['id'] == 'legacy':
                        keys[0] = {**keys[0], 'id': _new_id(), 'created_at': datetime.utcnow()}
            if keys is not None:
                sets[f'providers.{key}.keys'] = keys
                unsets[f'providers.{key}.api_key'] = ''
    if sets or unsets:
        sets['updated_at'] = datetime.utcnow()
        sets['updated_by'] = updated_by or None
        op = {'$set': sets}
        if unsets:
            op['$unset'] = unsets
        _col().update_one({'_id': CONFIG_ID}, op, upsert=True)
    return status()
