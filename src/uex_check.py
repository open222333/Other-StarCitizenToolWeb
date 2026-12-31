"""UEX 對應檢查：「UEX 價格」同步後找出 UEX 資料對到主檔時的異常，後台「資料同步排程 › UEX 對應檢查」看。

UEX 是玩家維護的資料，uuid 可能沒填或填成別的（例：Guardian MX 填成 Guardian QI），價格就會不見或算到別艘。
同步後（tasks/scdata_sync.py）依序：
  1. fill_item_uuids()：有價格但沒填 uuid 的物品，名稱剛好只對到一個現行物品時補上對應（uex_items.wiki_uuid）
  2. run()：整理報告存 uex_check（_id 'latest'）

報告的種類（KINDS）：
  lost      上次有價格、這次沒有。reason 'link'＝UEX 還有價格、只是對不到或對到別的（要處理）；
            'gone'＝UEX 不再列出價格（多半是遊戲裡不賣了）。價格回來或超過 LOST_KEEP_DAYS 就不再列
  shared    好幾筆 UEX 資料填同一個 uuid（只看有價格的）
  mismatch  uuid 那筆的名稱對不上，而名稱剛好是主檔另一筆。艦船會自動以名稱為準（fixed）；物品只列出來，仍照 uuid
  unlinked  有價格，但對不到主檔（畫面上不會顯示這個價格）
"""
import logging
from datetime import datetime, timedelta
from typing import Optional

from pymongo import UpdateOne

from src.models import uex_item_price, uex_vehicle_price
from src.models.uex_commodity_price import _num
from src.mongo import get_db
from src.name_norm import norm_name

logger = logging.getLogger(__name__)

COLLECTION = 'uex_check'
KINDS = {'lost': '價格不見了', 'shared': '共用同一個 UUID', 'mismatch': '名稱與 UUID 不一致', 'unlinked': '有價格但對不到'}
#: 每一種最多存幾筆（total 是全部）
MAX_ROWS = 200
LOST_KEEP_DAYS = 30


def _priced(collections, id_field: str) -> dict:
    """{UEX id（字串）: 最低價}；collections＝[(集合, 價格欄位)]，前面的優先。"""
    out: dict = {}
    for collection, field in collections:
        found: dict = {}
        for r in get_db()[collection].find({field: {'$gt': 0}}, {id_field: 1, field: 1}):
            key, price = str(r.get(id_field)), _num(r.get(field))
            if price and (key not in found or price < found[key]):
                found[key] = price
        for key, price in found.items():
            out.setdefault(key, price)
    return out


def _priced_vehicles() -> dict:
    return _priced([(uex_vehicle_price.PURCHASES, 'price_buy'), (uex_vehicle_price.RENTALS, 'price_rent')], 'id_vehicle')


def _priced_items() -> dict:
    return _priced([(uex_item_price.PRICES, 'price_buy')], 'id_item')


def _item_names() -> tuple:
    """({_id: 名稱}, {小寫名稱: [_id…]})，現行物品。"""
    names, by_name = {}, {}
    for d in get_db()['item_master'].find({'is_current': {'$ne': False}}, {'name': 1}):
        names[d['_id']] = d.get('name') or ''
        if norm_name(d.get('name')):
            by_name.setdefault(norm_name(d['name']), []).append(d['_id'])
    return names, by_name


def fill_item_uuids() -> int:
    """有購買價、UEX 沒填 uuid 的物品：名稱剛好只對到一個現行物品就補上 wiki_uuid（標 wiki_uuid_by='name'）。
    已經有別筆 UEX 資料對到那個物品的不補（價格會混在一起）。每次同步 wiki_uuid 都會先寫回 UEX 給的值，所以每次重做。"""
    db = get_db()
    col = db[uex_item_price.ITEMS]
    priced = _priced_items()
    _, by_name = _item_names()
    taken = {d['wiki_uuid'] for d in col.find({'uuid': {'$nin': [None, '']}}, {'wiki_uuid': 1}) if d.get('wiki_uuid')}
    ops, filled = [], 0
    for d in list(col.find({'uuid': {'$in': [None, '']}}, {'id': 1, 'name': 1, 'wiki_uuid': 1})):
        hits = by_name.get(norm_name(d.get('name'))) or [] if str(d.get('id', d['_id'])) in priced else []
        target = hits[0] if len(hits) == 1 and hits[0] not in taken else None
        if target:
            taken.add(target)
            filled += 1
            ops.append(UpdateOne({'_id': d['_id']}, {'$set': {'wiki_uuid': target, 'wiki_uuid_by': 'name'}}))
        elif d.get('wiki_uuid'):
            ops.append(UpdateOne({'_id': d['_id']}, {'$set': {'wiki_uuid': None}, '$unset': {'wiki_uuid_by': ''}}))
    if ops:
        col.bulk_write(ops, ordered=False)
    return filled


def _scan(kind: str, docs: list, links: dict, names: dict, by_name: dict, priced: dict) -> dict:
    """一種資料（vehicle／item）的 shared／mismatch／unlinked。docs＝UEX 那邊的資料；links＝{UEX id: 主檔 _id}。"""
    out = {'shared': [], 'mismatch': [], 'unlinked': []}
    by_uuid: dict = {}
    for d in docs:
        uid = str(d.get('id', d['_id']))
        price = priced.get(uid)
        if not price:
            continue
        uuid = d.get('uuid') or None
        row = {'kind': kind, 'uex_id': uid, 'uex_name': d.get('name_full') or d.get('name') or '', 'uuid': uuid, 'price': price}
        target = links.get(uid)
        if uuid:
            by_uuid.setdefault(uuid, []).append(row)
        if target not in names:
            out['unlinked'].append(row)
            continue
        if uuid in names:
            mine = {norm_name(d.get('name')), norm_name(d.get('name_full'))} - {''}
            hits = {h for n in mine for h in by_name.get(n) or []}
            if hits and uuid not in hits:
                named = target if target in hits else sorted(hits)[0]
                out['mismatch'].append({**row, 'uuid_name': names[uuid], 'named': named, 'named_name': names.get(named),
                                        'fixed': target in hits})
    for uuid, rows in by_uuid.items():
        if len(rows) > 1:
            out['shared'].append({'kind': kind, 'uuid': uuid, 'uuid_name': names.get(uuid),
                                  'rows': [{'uex_id': r['uex_id'], 'uex_name': r['uex_name'], 'price': r['price'],
                                            'linked_name': names.get(links.get(r['uex_id']))} for r in rows]})
    return out


def _lost(kind: str, prev: dict, now: dict, priced: dict, names: dict, old: dict, stamp: datetime) -> list:
    """prev／now＝{主檔 _id: [UEX id…]}（上次／這次有價格的）；old＝還在列的 {主檔 _id: 列}。"""
    rows = {k: r for k, r in old.items() if k not in now and r['since'] > stamp - timedelta(days=LOST_KEEP_DAYS)}
    for key, uex_ids in prev.items():
        if key not in now and key not in rows:
            rows[key] = {'kind': kind, 'id': key, 'name': names.get(key) or '', 'uex_ids': uex_ids, 'since': stamp}
    out = []
    for r in rows.values():
        # UEX 那筆現在還有價格＝對應變了；沒有＝UEX 不再列出
        out.append({**r, 'reason': 'link' if any(i in priced for i in r['uex_ids']) else 'gone'})
    return out


def run(stamp: Optional[datetime] = None) -> dict:
    """整理報告並存起來；回傳各種類的筆數。"""
    db = get_db()
    stamp = stamp or datetime.utcnow()
    prev = db[COLLECTION].find_one({'_id': 'latest'}) or {}
    report: dict = {k: [] for k in KINDS}
    linked: dict = {}

    v_names, v_by_name = {}, {}
    for d in db['vehicle_master'].find({'is_current': {'$ne': False}}, {'name': 1, 'game_name': 1}):
        v_names[d['_id']] = d.get('name') or d.get('game_name') or ''
        for n in {norm_name(d.get('name')), norm_name(d.get('game_name'))} - {''}:
            v_by_name.setdefault(n, []).append(d['_id'])
    i_names, i_by_name = _item_names()
    items = list(db[uex_item_price.ITEMS].find({}, {'id': 1, 'uuid': 1, 'wiki_uuid': 1, 'name': 1}))
    parts = {
        'vehicle': (list(db[uex_vehicle_price.VEHICLES].find({}, {'id': 1, 'uuid': 1, 'name': 1, 'name_full': 1})),
                    uex_vehicle_price._vehicle_links(), v_names, v_by_name, _priced_vehicles()),
        'item': (items, {str(d.get('id', d['_id'])): d['wiki_uuid'] for d in items if d.get('wiki_uuid') in i_names},
                 i_names, i_by_name, _priced_items()),
    }
    for kind, (docs, links, names, by_name, priced) in parts.items():
        for k, rows in _scan(kind, docs, links, names, by_name, priced).items():
            report[k] += rows
        now: dict = {}
        for uid in priced:
            if links.get(uid) in names:
                now.setdefault(links[uid], []).append(uid)
        linked[kind] = now
        # 整張價格表是空的（還沒同步、上游異常）時不比，不然全部都算不見
        before = (prev.get('linked') or {}).get(kind) or {}
        old = {r['id']: r for r in prev.get('lost_all') or [] if r['kind'] == kind}
        report['lost'] += _lost(kind, before, now, priced, names, old, stamp) if priced else list(old.values())
        if not priced:
            linked[kind] = before
    lost_all = sorted(report['lost'], key=lambda r: (r['reason'] != 'link', r['kind'] != 'vehicle', r['name'].lower()))
    report['lost'] = lost_all
    counts = {k: len(v) for k, v in report.items()}
    db[COLLECTION].replace_one({'_id': 'latest'}, {
        'at': stamp, 'counts': counts, 'report': {k: v[:MAX_ROWS] for k, v in report.items()},
        'linked': linked, 'lost_all': lost_all}, upsert=True)
    return counts


def latest() -> dict:
    """後台用：{at, total（要看的筆數）, groups: [{key, label, total, rows}]}；還沒檢查過 at 是 None。"""
    doc = get_db()[COLLECTION].find_one({'_id': 'latest'}, {'linked': 0, 'lost_all': 0}) or {}
    counts, report = doc.get('counts') or {}, doc.get('report') or {}
    return {'at': doc.get('at'), 'groups': [{'key': k, 'label': label, 'total': counts.get(k, 0), 'rows': report.get(k) or []}
                                            for k, label in KINDS.items()]}
