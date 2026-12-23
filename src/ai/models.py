"""AI 供應商的模型清單（`ai_models` collection），排程定期從各家 `/models` 更新。

一個模型一筆，_id = `<供應商>:<模型 id>`：
  provider, model, chat（看起來是對話模型；嵌入、語音、圖片、審查類是 False）, owned_by, context_window,
  released_at（供應商給的建立時間，有才存）,
  created_at（新增日期：第一次在清單裡看到）, disabled_at（停用日期：清單裡不見了；又出現會清掉）,
  updated_at（最後編輯日期：新增、停用、恢復或資料有變時更新）, last_seen_at（最後一次在清單裡看到）

只有「這一輪有抓成功」的供應商才會把不見的模型標成停用——沒設 key 或抓失敗的那家不動。
後台「AI 問答」的模型下拉選單只列 chat=True 而且沒停用的；設定的模型被停用時，
config.active_providers() 會改用該家的預設模型。
"""

import re
from datetime import datetime

import httpx

from src.mongo import get_db

COLLECTION = 'ai_models'
TIMEOUT = 20

# 名稱有這些字的不是對話模型（嵌入、語音、圖片、影片、審查、搜尋專用…）
_NON_CHAT = re.compile(
    r'embed|whisper|tts|transcribe|dall-e|image|imagen|veo|sora|audio|realtime|moderation|guard|'
    r'aqa|search|davinci|babbage|computer-use|orpheus|playai|lyria|native-audio', re.I)


class ModelSyncError(Exception):
    pass


def _col():
    return get_db()[COLLECTION]


def is_chat(model_id: str) -> bool:
    return not _NON_CHAT.search(model_id or '')


def _fetch(base_url: str, api_key: str) -> list:
    """GET {base_url}/models（OpenAI 相容），回傳 [{id, owned_by, created, context_window, active}]。測試會替換這支。"""
    try:
        res = httpx.get(f'{base_url}/models', timeout=TIMEOUT, headers={'Authorization': f'Bearer {api_key}'})
    except httpx.HTTPError as exc:
        raise ModelSyncError(f'連線失敗：{exc.__class__.__name__}')
    if res.status_code >= 400:
        raise ModelSyncError(f'請求被拒（{res.status_code}）：{res.text[:200]}')
    try:
        rows = (res.json() or {}).get('data') or []
    except ValueError:
        raise ModelSyncError('回應不是 JSON')
    if not isinstance(rows, list):
        raise ModelSyncError('回應格式不對')
    return rows


def _norm(row: dict) -> dict:
    mid = str(row.get('id') or '').strip()
    if mid.startswith('models/'):          # Gemini 的 OpenAI 相容 API 回 models/gemini-…
        mid = mid[len('models/'):]
    created = row.get('created')
    released = datetime.utcfromtimestamp(created) if isinstance(created, (int, float)) and created > 0 else None
    ctx = row.get('context_window') or row.get('context_length')     # OpenRouter 用 context_length
    return {
        'model': mid,
        'owned_by': row.get('owned_by') or '',
        'context_window': ctx if isinstance(ctx, int) else None,
        'released_at': released,
        'active': row.get('active') is not False,    # Groq 會給 active
    }


def _free_with_tools(row: dict) -> bool:
    """OpenRouter：免費（id 結尾 :free，或輸入、輸出價格都是 0）而且支援工具呼叫（有給 supported_parameters 時）。"""
    mid = str(row.get('id') or '')
    pricing = row.get('pricing') or {}
    free = mid.endswith(':free') or (str(pricing.get('prompt')) in ('0', '0.0') and str(pricing.get('completion')) in ('0', '0.0'))
    params = row.get('supported_parameters')
    return free and (not isinstance(params, list) or 'tools' in params)


def save(provider: str, rows: list, now: datetime = None) -> dict:
    """把某家這一輪抓到的清單寫進去：新的新增、不見的停用、又出現的恢復。回傳 {seen, added, disabled, restored}。"""
    now = now or datetime.utcnow()
    col = _col()
    existing = {d['model']: d for d in col.find({'provider': provider})}
    seen = set()
    added = restored = 0
    for raw in rows:
        r = _norm(raw)
        if not r['model'] or not r['active'] or r['model'] in seen:
            continue
        seen.add(r['model'])
        fields = {'owned_by': r['owned_by'], 'context_window': r['context_window'], 'released_at': r['released_at'],
                  'chat': is_chat(r['model'])}
        old = existing.get(r['model'])
        if old is None:
            col.insert_one({'_id': f'{provider}:{r["model"]}', 'provider': provider, 'model': r['model'], **fields,
                            'created_at': now, 'disabled_at': None, 'updated_at': now, 'last_seen_at': now})
            added += 1
            continue
        sets = {'last_seen_at': now}
        changed = {k: v for k, v in fields.items() if old.get(k) != v}
        if old.get('disabled_at'):
            changed['disabled_at'] = None
            restored += 1
        if changed:
            sets.update(changed, updated_at=now)
        col.update_one({'_id': old['_id']}, {'$set': sets})
    gone = [m for m, d in existing.items() if m not in seen and not d.get('disabled_at')]
    if gone:
        col.update_many({'provider': provider, 'model': {'$in': gone}},
                        {'$set': {'disabled_at': now, 'updated_at': now}})
    return {'seen': len(seen), 'added': added, 'disabled': len(gone), 'restored': restored}


def sync() -> dict:
    """抓每一家（有設 API key 的）模型清單。回傳 {providers: {key: stats 或 {error}}, seen, written, retired}。

    一家都沒設 key、或全部失敗時丟 ModelSyncError。
    """
    from src.ai import config
    cfg = config.load()
    out, errors = {}, []
    for key, meta in config.PROVIDERS.items():
        keys = [k['api_key'] for k in cfg['providers'][key]['keys'] if k['enabled']]
        if not keys:
            out[key] = {'skipped': '沒有 API key'}
            continue
        # 同一家有好幾把：照順序試，第一把成功就好
        last = None
        for api_key in keys:
            try:
                base_url = config.base_url_of(key, cfg['providers'][key])
                if not base_url:
                    raise ModelSyncError('還沒填帳號 ID')
                rows = _fetch(base_url, api_key)
                if meta.get('free_only'):
                    rows = [r for r in rows if isinstance(r, dict) and _free_with_tools(r)]
                out[key] = save(key, rows)
                break
            except ModelSyncError as exc:
                last = exc
        else:
            out[key] = {'error': str(last)}
            errors.append(f'{meta["label"]}：{last}')
    ok = [s for s in out.values() if 'seen' in s]
    if not ok:
        raise ModelSyncError('；'.join(errors) or '沒有任何 AI 供應商設定 API key')
    return {'providers': out, 'errors': errors,
            'seen': sum(s['seen'] for s in ok), 'written': sum(s['added'] + s['restored'] for s in ok),
            'retired': sum(s['disabled'] for s in ok)}


def list_models(provider: str = None, include_disabled: bool = True, chat_only: bool = True) -> list:
    filt = {}
    if provider:
        filt['provider'] = provider
    if not include_disabled:
        filt['disabled_at'] = None
    if chat_only:
        filt['chat'] = True
    rows = list(_col().find(filt, {'_id': 0}).sort([('provider', 1), ('disabled_at', 1), ('model', 1)]))
    return rows


def disabled_set(provider: str) -> set:
    """這家已停用的模型 id（清單裡曾經有、現在不見了）。"""
    return {d['model'] for d in _col().find({'provider': provider, 'disabled_at': {'$ne': None}}, {'model': 1})}


def last_synced_at():
    doc = _col().find_one({}, {'last_seen_at': 1}, sort=[('last_seen_at', -1)])
    return doc.get('last_seen_at') if doc else None
