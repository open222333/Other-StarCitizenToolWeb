"""遊戲版本：只記 LIVE、PTU 兩種，各一筆最新的（collection `game_version_status`，_id='status'）。

來源是 SC CargoDeck 的官方公開 MCP Server（https://sccargodeck.com/mcp，Streamable HTTP、
無狀態、唯讀）的 `get_cargodeck_status` 工具，回傳裡有 livePatch／ptuPatch（例如 "5.0.0"、
沒有 PTU 時是 null）。同步項目「遊戲版本」每小時打一次（tasks/scdata_sync.py）。

另外一個版本是「資料版本」：本站主檔（Wiki API 同步）實際是哪個 patch，取現行物品／載具
的 game_version（例如 4.10.3-LIVE.13165946）。資料版本比遊戲 LIVE 舊，就代表 Wiki 還沒更新，
畫面要提示玩家數值可能還是舊的。

抓不到或格式不對就丟 GameVersionError，保留上一次的結果（不會清掉）。
"""

import json
import re
from datetime import datetime
from typing import Optional

from src.mongo import get_db
from src.sync_version import LatestCache, run_ids

MCP_URL = 'https://sccargodeck.com/mcp'
TOOL = 'get_cargodeck_status'
COLLECTION = 'game_version_status'
_DOC_ID = 'status'

_VERSION_RE = re.compile(r'^\d+\.\d+(?:\.\d+)?')


class GameVersionError(Exception):
    pass


def version_tuple(text) -> tuple:
    """'4.10.3-LIVE.13165946' → (4, 10, 3)；不是版本號回 ()。"""
    m = _VERSION_RE.match((text or '').strip())
    return tuple(int(x) for x in m.group(0).split('.')) if m else ()


def short_version(text) -> Optional[str]:
    """'4.10.3-LIVE.13165946' → '4.10.3'；不是版本號回 None。"""
    m = _VERSION_RE.match((text or '').strip())
    return m.group(0) if m else None


def _rpc_payload(resp) -> dict:
    """Streamable HTTP 可能回 JSON 或 SSE（text/event-stream 的 data: 行），兩種都收。"""
    ctype = (resp.headers.get('content-type') or '').lower()
    if 'text/event-stream' in ctype:
        for line in resp.text.splitlines():
            if line.startswith('data:'):
                body = json.loads(line[5:].strip())
                if 'result' in body or 'error' in body:
                    return body
        raise GameVersionError('SC CargoDeck 回的事件流裡沒有結果')
    return resp.json()


def parse_status(body: dict) -> dict:
    """MCP tools/call 的回應 → {live, ptu, live_full, ptu_full, source_refreshed_at}（*_full 是上游給的完整字串）。"""
    if body.get('error'):
        raise GameVersionError(f"SC CargoDeck 回錯誤：{body['error'].get('message') or body['error']}")
    result = body.get('result') or {}
    if result.get('isError'):
        raise GameVersionError('SC CargoDeck 的工具回報錯誤')
    texts = [c.get('text') for c in result.get('content') or [] if c.get('type') == 'text' and c.get('text')]
    data = result.get('structuredContent')
    if not isinstance(data, dict):
        try:
            data = json.loads(texts[0]) if texts else None
        except ValueError as err:
            raise GameVersionError('SC CargoDeck 回的內容不是 JSON') from err
    if not isinstance(data, dict):
        raise GameVersionError('SC CargoDeck 回的內容格式不對')
    live = short_version(data.get('livePatch'))
    if not live:
        raise GameVersionError(f"SC CargoDeck 沒有 LIVE 版本號（livePatch={data.get('livePatch')!r}）")
    full = lambda v: (str(v).strip()[:60] or None) if v else None  # noqa: E731 — 完整版號（含 -LIVE.<build>）
    return {'live': live, 'ptu': short_version(data.get('ptuPatch')),
            'live_full': full(data.get('livePatch')), 'ptu_full': full(data.get('ptuPatch')) if short_version(data.get('ptuPatch')) else None,
            'source_refreshed_at': data.get('lastRefreshUtc')}


def fetch(client) -> dict:
    """呼叫 MCP 的 get_cargodeck_status（無狀態，不用先 initialize）。"""
    try:
        resp = client.post(MCP_URL, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                          'params': {'name': TOOL, 'arguments': {}}},
                           headers={'Accept': 'application/json, text/event-stream'})
    except Exception as err:  # 連線錯誤、逾時
        raise GameVersionError(f'連不到 SC CargoDeck：{err}') from err
    if resp.status_code != 200:
        raise GameVersionError(f'SC CargoDeck 回 HTTP {resp.status_code}')
    try:
        body = _rpc_payload(resp)
    except ValueError as err:
        raise GameVersionError('SC CargoDeck 回的不是 JSON') from err
    return parse_status(body)


def save(info: dict, stamp: Optional[datetime] = None) -> dict:
    """寫入最新的 LIVE／PTU；版本號變了才更新 *_since（第一次看到這個版本的時間）。回傳 {changed: [...]}。"""
    stamp = stamp or datetime.utcnow()
    col = get_db()[COLLECTION]
    old = col.find_one({'_id': _DOC_ID}) or {}
    fields = {'fetched_at': stamp, 'source': 'SC CargoDeck', 'source_refreshed_at': info.get('source_refreshed_at')}
    changed = []
    for channel in ('live', 'ptu'):
        value = info.get(channel)
        fields[channel] = value
        fields[f'{channel}_full'] = info.get(f'{channel}_full') or value
        if value != old.get(channel):
            fields[f'{channel}_since'] = stamp if value else None
            changed.append(channel)
    col.update_one({'_id': _DOC_ID}, {'$set': fields}, upsert=True)
    return {'changed': changed, 'live': info.get('live'), 'ptu': info.get('ptu')}


def _data_version_uncached() -> Optional[str]:
    db = get_db()
    found = set()
    for name in ('vehicle_master', 'item_master'):
        found.update(v for v in db[name].distinct('game_version', {'is_current': True}) if v)
    return max(found, key=version_tuple) if found else None


#: 資料版本只在物品／載具同步後才會變：以兩者最後的 run_id 當版本快取（src/sync_version.py）
_data_version_cache = LatestCache(lambda: {'v': _data_version_uncached()})


def data_version() -> Optional[str]:
    """本站主檔實際的遊戲版本（現行物品／載具最新的 game_version，完整字串）；物品、載具同步後才重查。"""
    return _data_version_cache.get(run_ids('items', 'vehicles'))['v']


def status() -> dict:
    """給前端：{data, data_full, live, live_since, live_full, ptu, ptu_since, ptu_full, fetched_at, data_outdated}。
    *_full 是完整版號（例如 5.0.0-LIVE.13468618，上游沒給 build 時跟短版號一樣）。

    data_outdated：資料版本比遊戲 LIVE 舊（Wiki 還沒更新到新 patch）。
    """
    doc = get_db()[COLLECTION].find_one({'_id': _DOC_ID}) or {}
    full = data_version()
    data = short_version(full)
    live = doc.get('live')
    return {
        'data': data, 'data_full': full,
        'live': live, 'live_since': doc.get('live_since'), 'live_full': doc.get('live_full') or live,
        'ptu': doc.get('ptu'), 'ptu_since': doc.get('ptu_since'), 'ptu_full': doc.get('ptu_full') or doc.get('ptu'),
        'fetched_at': doc.get('fetched_at'),
        'data_outdated': bool(data and live and version_tuple(data) < version_tuple(live)),
    }
