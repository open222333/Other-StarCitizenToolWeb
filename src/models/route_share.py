"""航線規劃的分享連結（玩家頁「航線 › 航線規劃」的「分享」）。

分享時把表單（起點、途經站點、終點、船、油量、定期回站、表單貨物…）存成一份快照，回傳短代碼；
網址 ?tab=route&sub=plan&r=<代碼>，任何人（不用登入）打開就填入表單並自動規劃。
代碼＝快照內容的雜湊（同一份表單分享幾次都是同一個代碼，不會一直新增）；之後原表單再改不影響已分享的。
只存白名單欄位，限制大小，不存任何使用者資料。
集合 route_shares：{_id: 代碼, data, created_at, last_used_at, hits}；一年沒人開（last_used_at）自動刪（TTL 索引）
"""
import base64
import hashlib
import json
from datetime import datetime, timezone

from src.mongo import get_db

COLLECTION = 'route_shares'
CODE_LEN = 10
MAX_BYTES = 64 * 1024
MAX_STOPS = 300
MAX_CARGO_PER_PLACE = 50
_TEXT_MAX = 200


class RouteShareError(ValueError):
    pass


def _col():
    return get_db()[COLLECTION]


def _text(v, limit=_TEXT_MAX) -> str:
    return str(v)[:limit] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ''


def _place(p) -> dict:
    p = p if isinstance(p, dict) else {}
    return {'id': _text(p.get('id')), 'text': _text(p.get('text'))}


def _cargo_list(v) -> list:
    """表單上某一站的裝卸（components/StopCargoEditor.vue 的 simple 模式）：只留純量欄位。"""
    out = []
    for e in (v if isinstance(v, list) else [])[:MAX_CARGO_PER_PLACE]:
        if not isinstance(e, dict):
            continue
        out.append({str(k)[:40]: (x if isinstance(x, (bool, int, float)) else _text(x))
                    for k, x in list(e.items())[:20] if isinstance(x, (str, int, float, bool)) or x is None})
    return out


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def normalize(body) -> dict:
    """只留航線表單會用到的欄位（跟 RoutePlanner.vue 的 routeSnapshot 對應）。"""
    if not isinstance(body, dict):
        raise RouteShareError('格式錯誤')
    stops = []
    for s in (body.get('stops') if isinstance(body.get('stops'), list) else [])[:MAX_STOPS]:
        if isinstance(s, dict):
            stops.append({**_place(s), 'on': s.get('on') is not False, 'auto': bool(s.get('auto')),
                          'cargo': _cargo_list(s.get('cargo'))})
    fuel = body.get('startFuel') if isinstance(body.get('startFuel'), dict) else {}
    data = {
        'start': _place(body.get('start')),
        'end': _place(body.get('end')),
        'endMode': body.get('endMode') if body.get('endMode') in ('none', 'start', 'fixed') else 'none',
        'stops': stops,
        'autoOrder': body.get('autoOrder') is not False,
        'shipId': _text(body.get('shipId')),
        'shipText': _text(body.get('shipText')),
        'qdId': _text(body.get('qdId')),
        'externalCargo': bool(body.get('externalCargo')),
        'startFuel': {'mode': 'amount' if fuel.get('mode') == 'amount' else 'pct', 'value': _num(fuel.get('value'))},
        'hubOn': bool(body.get('hubOn')),
        'hub': _place(body.get('hub')),
        'hubEvery': int(body['hubEvery']) if isinstance(body.get('hubEvery'), int) and 1 <= body['hubEvery'] <= 40 else 3,
        'startCargo': _cargo_list(body.get('startCargo')),
        'endCargo': _cargo_list(body.get('endCargo')),
    }
    if not data['start']['id']:
        raise RouteShareError('請先選起點')
    return data


def _code(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_BYTES:
        raise RouteShareError('路線太大，無法分享')
    digest = hashlib.sha256(raw).digest()
    return base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')[:CODE_LEN]


def create(body) -> str:
    data = normalize(body)
    code = _code(data)
    now = datetime.now(timezone.utc)
    # last_used_at：TTL 索引用（src/mongo.py，一年沒人開就刪）；同一份再分享一次也算用過
    _col().update_one({'_id': code}, {'$setOnInsert': {'data': data, 'created_at': now, 'hits': 0},
                                      '$set': {'last_used_at': now}}, upsert=True)
    return code


def get(code: str):
    code = str(code or '')[:CODE_LEN + 2]
    doc = _col().find_one_and_update({'_id': code}, {'$set': {'last_used_at': datetime.now(timezone.utc)},
                                                    '$inc': {'hits': 1}})
    return doc.get('data') if doc else None
