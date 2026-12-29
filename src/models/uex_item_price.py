"""物品的遊戲內買賣價（UEX，aUEC）：後台「物品」、玩家頁「倉庫 › 物品資料」。

資料（「UEX 價格」同步項目，需 token）：
  - uex_items：UEX 的物品，wiki_uuid＝item_master._id（同步時從 UEX 的 uuid 帶進來）
  - uex_items_prices：一筆＝「某物品 × 某交易終端」，price_buy > 0 代表這個終端買得到、
    price_sell > 0 代表這個終端收

UEX 沒有這個物品的價格時，退回 Wiki API 內嵌在物品原始資料（item_master_raw）uex_prices 的購買價
（舊的 /item/<id>/prices 跟 Discord bot 也是這樣，見 ItemMaster.prices）。
"""

from typing import Optional

from src.models.uex_commodity_price import TERMINALS, _id_variants, _num, terminal_summary
from src.mongo import get_db

ITEMS = 'uex_items'
PRICES = 'uex_items_prices'

#: 取得方式篩選：buy＝買得到、sell＝能賣
ACQUIRE_FIELDS = {'buy': 'price_buy', 'sell': 'price_sell'}


def _uex_ids(item_ids) -> dict:
    """{item_master._id: [UEX 物品 id（字串、數字兩種寫法）]}"""
    ids = [str(i) for i in item_ids if i]
    out: dict = {}
    if not ids:
        return out
    for row in get_db()[ITEMS].find({'wiki_uuid': {'$in': ids}}, {'id': 1, 'wiki_uuid': 1}):
        if row.get('id') is not None:
            out.setdefault(row['wiki_uuid'], []).extend(_id_variants(row['id']))
    return out


def _price_rows(uex_ids: list) -> list:
    if not uex_ids:
        return []
    return list(get_db()[PRICES].find({'id_item': {'$in': uex_ids}}))


def prices_for(item_id: str) -> dict:
    """{buy: [...], sell: [...], source: 'uex'|'wiki'|None}；buy 由便宜到貴、sell 由高到低。
    每筆 {terminal（見 terminal_summary）, price, date_modified}。"""
    rows = _price_rows(_uex_ids([item_id]).get(str(item_id), []))
    if rows:
        terminals = {str(t.get('id', t.get('_id'))): t for t in get_db()[TERMINALS].find(
            {'id': {'$in': [v for r in rows for v in _id_variants(r.get('id_terminal'))]}})}
        buy, sell = [], []
        for r in rows:
            term = terminal_summary(terminals.get(str(r.get('id_terminal'))), r)
            for key, out in (('price_buy', buy), ('price_sell', sell)):
                price = _num(r.get(key))
                if price and price > 0:
                    out.append({'terminal': term, 'price': price, 'date_modified': r.get('date_modified')})
        buy.sort(key=lambda x: x['price'])
        sell.sort(key=lambda x: -x['price'])
        return {'buy': buy, 'sell': sell, 'source': 'uex'}

    from src.models import item_raw
    buy = []
    for r in embedded_purchase(item_raw.get(item_id, ['uex_prices'])):
        price = _num(r.get('price_buy'))
        loc = r.get('starmap_location') or {}
        place, system, parent = loc.get('name'), loc.get('star_system_name'), loc.get('parent_name')
        path = [x for x in dict.fromkeys((system, parent, place)) if x]
        buy.append({'terminal': {'id': str(r['terminal_id']) if r.get('terminal_id') is not None else None,
                                 'name': r.get('terminal_name') or '', 'star_system': system or None,
                                 'planet': parent if parent and parent != system else None, 'place': place,
                                 'location': path},
                    'price': price, 'date_modified': _unix(r.get('date_updated'))})
    buy.sort(key=lambda x: x['price'])
    return {'buy': buy, 'sell': [], 'source': 'wiki' if buy else None}


def attach_summaries(rows: list, fallback: bool = False) -> list:
    """每筆加 uex_price：{buy_min, buy_count, sell_max, sell_count}（沒有價格是 None）。
    fallback＝True：UEX 價格表沒有購買價的，再看 Wiki 物品內嵌的 UEX 購買價（buy_source 'wiki'；收購價只有價格表有）。"""
    mapping = _uex_ids(r.get('_id') for r in rows)
    by_uex: dict = {}
    for p in _price_rows([v for vs in mapping.values() for v in vs]):
        by_uex.setdefault(str(p.get('id_item')), []).append(p)
    for row in rows:
        prices = [p for v in {str(x) for x in mapping.get(row.get('_id'), [])} for p in by_uex.get(v, [])]
        buys = [n for n in (_num(p.get('price_buy')) for p in prices) if n and n > 0]
        sells = [n for n in (_num(p.get('price_sell')) for p in prices) if n and n > 0]
        row['uex_price'] = {
            'buy_min': min(buys) if buys else None, 'buy_count': len(buys),
            'sell_max': max(sells) if sells else None, 'sell_count': len(sells),
        } if (buys or sells) else None
    if fallback:
        missing = [r['_id'] for r in rows if r.get('_id') and not (r.get('uex_price') or {}).get('buy_min')]
        if missing:
            from src.models import item_raw
            raws = item_raw.many(missing, ['uex_prices'])
            for row in rows:
                buys = _embedded_buys(raws.get(row.get('_id')))
                if buys:
                    base = row.get('uex_price') or {'sell_max': None, 'sell_count': 0}
                    row['uex_price'] = {**base, 'buy_min': min(buys), 'buy_count': len(buys), 'buy_source': 'wiki'}
    return rows


def _unix(value) -> Optional[int]:
    """'2026-12-19T07:49:12+00:00' → unix 秒（跟 UEX 價格表的 date_modified 一樣）；讀不懂回 None。"""
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp())
    except (TypeError, ValueError):
        return None


def embedded_purchase(raw: dict) -> list:
    """Wiki 物品原始資料（item_master_raw）內嵌的 UEX 購買紀錄（uex_prices.purchase）→ price_buy 大於 0 的那幾筆。
    「UEX 價格表沒有就看 Wiki 內嵌」的地方（prices_for、attach_summaries(fallback)、ItemMaster.prices）都用這個。"""
    purchase = ((raw or {}).get('uex_prices') or {}).get('purchase') or []
    return [r for r in purchase if isinstance(r, dict) and (_num(r.get('price_buy')) or 0) > 0]


def _embedded_buys(raw: dict) -> list:
    return [_num(r.get('price_buy')) for r in embedded_purchase(raw)]


def buy_summary_map(item_ids) -> dict:
    """{物品 id: {buy_min, buy_count}}（只放買得到的）。先看 UEX 價格表；表裡沒有購買價的，
    再看 Wiki 物品內嵌的 UEX 購買價（同 prices_for 的退回規則；雷達、飛彈很多只有內嵌的）。"""
    ids = [str(i) for i in dict.fromkeys(item_ids or []) if i]
    return {r['_id']: {'buy_min': r['uex_price']['buy_min'], 'buy_count': r['uex_price']['buy_count']}
            for r in attach_summaries([{'_id': i} for i in ids], fallback=True)
            if (r.get('uex_price') or {}).get('buy_min')}


def priced_ids(item_ids) -> set:
    """這些 item_master._id 裡，UEX 有買價或賣價的（一次批次查）。"""
    mapping = _uex_ids(item_ids)
    variants = [v for vs in mapping.values() for v in vs]
    if not variants:
        return set()
    priced = {str(v) for v in get_db()[PRICES].distinct(
        'id_item', {'id_item': {'$in': variants}, '$or': [{'price_buy': {'$gt': 0}}, {'price_sell': {'$gt': 0}}]})}
    return {item_id for item_id, vs in mapping.items() if any(str(v) in priced for v in vs)}


def item_ids_with(acquire) -> list:
    """有 UEX 價格（buy＝買得到、sell＝能賣，多個取聯集）的 item_master._id。"""
    fields = [ACQUIRE_FIELDS[a] for a in acquire or [] if a in ACQUIRE_FIELDS]
    if not fields:
        return []
    db = get_db()
    uex_ids = set()
    for field in fields:
        uex_ids |= {str(v) for v in db[PRICES].distinct('id_item', {field: {'$gt': 0}})}
    out = set()
    for row in db[ITEMS].find({'wiki_uuid': {'$ne': None}}, {'id': 1, 'wiki_uuid': 1}):
        if str(row.get('id')) in uex_ids and row.get('wiki_uuid'):
            out.add(row['wiki_uuid'])
    return sorted(out)

