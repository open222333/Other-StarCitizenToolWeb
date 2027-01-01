"""購買地點（星系／行星／地點）的反向篩選：物品（uex_item_price）、艦船（uex_vehicle_price）、
商品（uex_commodity_price）共用。

各自準備索引 {id: [(星系, 行星, 地點, 購買價)]}（只放有購買價的），選項與比對規則都在這裡。
"""
from src.mongo import get_db

#: 列表 API 的查詢參數，順序同索引的前三欄；另有 buy_only=1（只有這裡買得到，要有選地點才算）
PARAMS = ('buy_system', 'buy_planet', 'buy_place')


def options(index: dict, hidden=frozenset()) -> list:
    """三段篩選的選項（去重、依名稱排序）：[{system, planet, place}]。
    hidden＝列表不會出現的 id：只賣這些的地點不列，不然選了是空的。"""
    seen = {row[:3] for key, rows in index.items() if key not in hidden for row in rows if any(row[:3])}
    return [{'system': s, 'planet': p, 'place': x}
            for s, p, x in sorted(seen, key=lambda a: tuple((v or '').lower() for v in a))]


def unlisted_ids(collection: str, ids, visible_only: bool) -> set:
    """主檔裡不會列出來的 id：已下架的；玩家端（visible_only）再加上「玩家頁面不顯示」的。"""
    conds = [{'is_current': False}] + ([{'player_visible': False}] if visible_only else [])
    return {d['_id'] for d in get_db()[collection].find({'_id': {'$in': list(ids)}, '$or': conds}, {'_id': 1})}


def cheapest(rows: list) -> dict:
    """索引的幾列（同一個東西）→ {buy_min, buy_count, buy_at}；
    buy_at＝最低價在哪裡：{location: [星系, 行星, 地點]（沒有的不放）, count: 同價的有幾處}。"""
    low = min(r[3] for r in rows)
    places = sorted({r[:3] for r in rows if r[3] == low}, key=lambda a: tuple((v or '').lower() for v in a))
    return {'buy_min': low, 'buy_count': len(rows),
            'buy_at': {'location': [x for x in places[0] if x], 'count': len(places)}}


def bought_in(index: dict, star_systems=None, planets=None, places=None, only: bool = False) -> dict:
    """在所選地點買得到的：{id: cheapest 的結果（只算所選地點的）＋cheaper}。
    三段之間要同時符合（同一個終端），同一段多選取聯集；only＝只留其他地方都沒賣的。
    cheaper＝其他地方更便宜時的 {buy_min, buy_at}，沒有是 None。"""
    wants = [{v for v in vals or [] if v} for vals in (star_systems, planets, places)]
    out = {}
    for key, rows in index.items():
        hits = [r for r in rows if all(not w or r[i] in w for i, w in enumerate(wants))]
        if not hits or (only and len(hits) < len(rows)):
            continue
        here, best = cheapest(hits), cheapest(rows)
        cheaper = {k: best[k] for k in ('buy_min', 'buy_at')} if best['buy_min'] < here['buy_min'] else None
        out[key] = {**here, 'cheaper': cheaper}
    return out


def override_prices(rows: list, bought: dict, base: dict) -> list:
    """列表的 uex_price 購買價換成所選地點的（bought＝bought_in 的結果，None＝沒選地點，不動）；
    base＝原本沒有價格的列要補的其他欄位。"""
    for row in rows if bought is not None else ():
        if row.get('_id') in bought:
            row['uex_price'] = {**(row.get('uex_price') or base), **bought[row['_id']]}
    return rows
