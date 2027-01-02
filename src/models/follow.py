"""關注（玩家想留意的遊戲資料）：collection `follows`，每位玩家各自一份；共用的部分見 src/models/saved_list.py。

kind：
    mission    任務（mission_master）
    blueprint  藍圖（blueprint_master）
    faction    勢力（faction_master）
    wikelo     維克洛交易（wikelo_trades）
    mineral    礦物（礦床成分的 resource_key，mining_deposit_master）
    commodity  商品（UEX 商品 id）
玩家頁面不顯示的不能加入；加入後才不顯示或下架的，清單只留名稱並標「已下架」。
"""
from src.models.saved_list import SavedList

KIND_LABELS = {'mission': '任務', 'blueprint': '藍圖', 'faction': '勢力', 'wikelo': '維克洛',
               'mineral': '礦物', 'commodity': '商品'}
KINDS = tuple(KIND_LABELS)
#: 名稱在 title／title_zh 的種類，其他是 name／name_zh
_TITLED = ('mission', 'wikelo')


class FollowError(ValueError):
    """使用者錯誤（訊息直接給玩家看）。"""


FOLLOWS = SavedList('follows', '關注', KINDS, 300, FollowError)


# ── 各種類的主檔：ids → {id: 列表欄位}，只有現行而且玩家頁面顯示的 ──────────

def _shown(docs: dict) -> dict:
    from src.models.visibility import is_visible
    return {i: d for i, d in docs.items() if d.get('is_current') is not False and is_visible(d)}


def _missions(ids) -> dict:
    from src.models.mission import Mission
    return _shown(Mission.briefs_by_ids(ids))


def _blueprints(ids) -> dict:
    """另有 mission_count＝會給它的任務數、event＝活動進度獎勵。"""
    from src.models.blueprint_event import attach_unlocks
    from src.models.item import BlueprintMaster
    docs = _shown(BlueprintMaster.by_ids(ids))
    for i, doc in docs.items():
        doc.setdefault('_id', i)
    attach_unlocks(docs.values(), visible_only=True)
    return docs


def _factions(ids) -> dict:
    from src.models.mission import Faction
    fields = ('name', 'name_zh', 'lawful', 'scopes', 'mission_types', 'mission_count', 'blueprint_mission_count')
    return {f['_id']: {k: f.get(k) for k in fields} for f in Faction.list_all(visible_only=True) if f['_id'] in ids}


def _wikelo(ids) -> dict:
    from src.models import wikelo
    return {i: doc for i in ids if (doc := wikelo.get(i, visible_only=True))}


def _minerals(ids) -> dict:
    """uex＝關聯的 UEX 商品、price＝買賣價摘要（精煉品與原礦合起來）。"""
    from src.models.mining import MiningDeposit
    from src.models.uex_commodity_price import price_summaries
    out: dict = {}
    for dep in MiningDeposit.list_all(visible_only=True):
        for p in dep.get('parts') or []:
            key = p.get('resource_key') or p.get('resource_name')
            if key in ids and key not in out and p.get('resource_name'):
                uex = p.get('uex') or {}
                out[key] = {'name': p['resource_name'], 'name_zh': p.get('resource_name_zh'),
                            'uex': uex, 'kind': uex.get('kind')}
    prices = price_summaries([i for d in out.values() for i in (d['uex'].get('id'), d['uex'].get('raw_id')) if i])
    for d in out.values():
        both = [prices[i] for i in (d['uex'].get('id'), d['uex'].get('raw_id')) if i in prices]
        d['price'] = {'buy_min': min((p['buy_min'] for p in both if p['buy_min']), default=None),
                      'sell_max': max((p['sell_max'] for p in both if p['sell_max']), default=None)}
    return out


def _commodities(ids) -> dict:
    from src.models.uex_commodity_price import commodity_briefs, price_summaries
    from src.models.visibility import hidden_ids
    from src.sc_zh import item_name_zh, mining_resource_name_zh
    hidden = {str(i) for i in hidden_ids('commodities')}
    docs = {i: d for i, d in commodity_briefs(ids).items() if i not in hidden}
    prices = price_summaries(docs)
    return {i: {**d, 'name_zh': mining_resource_name_zh(name=d['name'] or '') or item_name_zh(d['name'] or ''),
                'price': prices.get(i)} for i, d in docs.items()}


_MASTERS = {'mission': _missions, 'blueprint': _blueprints, 'faction': _factions, 'wikelo': _wikelo,
            'mineral': _minerals, 'commodity': _commodities}


def _masters(kind: str, ids: list) -> dict:
    return _MASTERS[kind](ids) if ids else {}


def _lookup_name(kind: str, ref_id: str):
    doc = _masters(kind, [ref_id]).get(ref_id) or {}
    return doc.get('title' if kind in _TITLED else 'name') or None


def add(player_id, kind: str, ref_id) -> dict:
    return FOLLOWS.add(player_id, kind, ref_id, _lookup_name)


def list_for_player(player_id) -> list:
    """新加入的在前。每列：_id, kind, kind_label, ref_id, name, name_zh, created_at, missing（已下架或不顯示）,
    data（主檔的列表欄位，見上面各種類；missing 時是 None）。"""
    docs = [d for d in FOLLOWS.docs(player_id) if d['kind'] in _MASTERS]
    masters = {k: _masters(k, [d['ref_id'] for d in docs if d['kind'] == k]) for k in KINDS}
    rows = []
    for d in docs:
        kind = d['kind']
        master = masters[kind].get(d['ref_id'])
        title = 'title' if kind in _TITLED else 'name'
        name = (master or {}).get(title) or d.get('name')
        name_zh = (master or {}).get(f'{title}_zh')
        rows.append({**FOLLOWS.key(d), 'kind_label': KIND_LABELS[kind], 'name': name,
                     'name_zh': name_zh if name_zh and name_zh != name else None,
                     'created_at': d.get('created_at'), 'missing': master is None, 'data': master})
    return rows
