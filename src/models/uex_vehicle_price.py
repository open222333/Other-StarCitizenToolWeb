"""UEX 的載具遊戲內購買價／租船價，對應到載具主檔 vehicle_master。

資料由「資料同步排程」的 UEX 項目同步（需要 UEX token）：
  - uex_vehicles：UEX /vehicles（UEX 自己的載具 id、uuid、名稱）
  - uex_vehicles_purchases：UEX /vehicles_purchases_prices_all，一筆＝「某載具 × 某終端」的
    遊戲內購買價 price_buy（aUEC），_id 是 `id_vehicle:id_terminal`
  - uex_vehicles_rentals：UEX /vehicles_rentals_prices_all，一筆＝「某載具 × 某終端」的租船價 price_rent

價格列只有 UEX 的 id_vehicle，要先對到 vehicle_master._id（遊戲 uuid）：
  1. uex_vehicles.uuid 直接等於 vehicle_master._id
  2. 對不到才用名稱比：UEX 的 name／name_full 跟主檔的 name、game_name、「廠商名 + name」比（不分大小寫）
  UEX 有時把 uuid 填成別艘的（Guardian MX 填成 Guardian QI、Prowler Utility 填成 Prowler）：uuid 那艘的名稱對不上、
  而名稱剛好是主檔另一艘時，以名稱為準。
價格是玩家回報到 UEX 的，新舊不一，畫面上要附 date_modified。

官網現金價（美金）不在這裡，是 vehicle_master.msrp（Wiki API）。
"""

import re
from typing import Optional

from src.mongo import get_db
from src.models import buy_area
from src.sync_version import LatestCache, run_ids
from src.models.uex_commodity_price import TERMINALS, _id_variants, _num, terminal_summary

VEHICLES = 'uex_vehicles'
PURCHASES = 'uex_vehicles_purchases'
RENTALS = 'uex_vehicles_rentals'

#: kind → (collection, 價格欄位)
KINDS = {
    'purchase': (PURCHASES, 'price_buy'),
    'rental': (RENTALS, 'price_rent'),
}
MAX_ADMIN_LIMIT = 200


def _norm(text) -> str:
    return re.sub(r'\s+', ' ', text).strip().lower() if isinstance(text, str) else ''


def vehicle_links() -> dict:
    """{UEX 載具 id（字串）: vehicle_master._id}；對不到的不列。
    只在載具或 UEX 同步後才會變：依 run_id 快取（艦船列表每頁、我的艦隊每次都會用到，原本每次讀兩整張表）。"""
    return _links_cache.get(run_ids('vehicles', 'uex', 'loadout'))


def _vehicle_links() -> dict:
    db = get_db()
    master_names: dict = {}
    by_name: dict = {}
    # 同名的以現行的為主（已下架的舊版資料排後面）
    masters = sorted(db['vehicle_master'].find({}, {'name': 1, 'game_name': 1, 'manufacturer_name': 1, 'is_current': 1}),
                     key=lambda m: m.get('is_current') is False)
    for m in masters:
        names = [m.get('name'), m.get('game_name')]
        if m.get('manufacturer_name') and m.get('name'):
            names.append(f"{m['manufacturer_name']} {m['name']}")
        master_names[m['_id']] = {_norm(n) for n in names} - {''}
        for n in master_names[m['_id']]:
            by_name.setdefault(n, m['_id'])
    out = {}
    for u in db[VEHICLES].find({}, {'id': 1, 'uuid': 1, 'name': 1, 'name_full': 1}):
        uex_id = str(u.get('id', u['_id']))
        names = [n for n in (_norm(u.get('name_full')), _norm(u.get('name'))) if n]
        uuid = u.get('uuid') if u.get('uuid') in master_names else None
        named = next((by_name[n] for n in names if n in by_name), None)
        if uuid and (not named or master_names[uuid] & set(names)):
            out[uex_id] = uuid
        elif named:
            out[uex_id] = named
    return out


_links_cache = LatestCache(_vehicle_links)


def _uex_ids_by_vehicle(links: dict) -> dict:
    inv: dict = {}
    for uex_id, uuid in links.items():
        inv.setdefault(uuid, []).append(uex_id)
    return inv


def summary_map(vehicle_uuids=None) -> dict:
    """{vehicle_uuid: {buy_min, buy_count, buy_at, rent_min, rent_count}}，只列有價格的載具；
    buy_at＝最低購買價在哪裡（buy_area.cheapest）。

    vehicle_uuids 給了就只算這些（列表頁一頁 50 筆用）。
    """
    links = vehicle_links()
    wanted = set(vehicle_uuids) if vehicle_uuids is not None else None
    if wanted is not None:
        links = {k: v for k, v in links.items() if v in wanted}
    if not links:
        return {}
    empty = {'buy_min': None, 'buy_count': 0, 'buy_at': None, 'rent_min': None, 'rent_count': 0}
    index = _buy_index()
    out = {uuid: {**empty, **buy_area.cheapest(index[uuid])} for uuid in set(links.values()) if uuid in index}
    variants = [v for uex_id in links for v in _id_variants(uex_id)]
    for row in get_db()[RENTALS].find({'id_vehicle': {'$in': variants}, 'price_rent': {'$gt': 0}},
                                      {'id_vehicle': 1, 'price_rent': 1}):
        uuid = links.get(str(row.get('id_vehicle')))
        price = _num(row.get('price_rent'))
        if not uuid or not price:
            continue
        s = out.setdefault(uuid, dict(empty))
        s['rent_count'] += 1
        if s['rent_min'] is None or price < s['rent_min']:
            s['rent_min'] = price
    return out


def _build_buy_index() -> dict:
    """{載具 uuid: [(星系, 行星, 地點, 購買價)]}，全部買得到的載具。"""
    links = vehicle_links()
    terminals = {str(t.get('id', t['_id'])): t for t in get_db()[TERMINALS].find({})}
    out: dict = {}
    for r in get_db()[PURCHASES].find({'price_buy': {'$gt': 0}}):
        uuid = links.get(str(r.get('id_vehicle')))
        if uuid:
            term = terminal_summary(terminals.get(str(r.get('id_terminal'))), r)
            out.setdefault(uuid, []).append((term['star_system'], term['planet'], term['place'], _num(r.get('price_buy'))))
    return out


_buy_index_cache = LatestCache(lambda: _build_buy_index())


def _buy_index() -> dict:
    """只在載具或 UEX 同步後才會變，依 run_id 快取（同 vehicle_links）。"""
    return _buy_index_cache.get(run_ids('vehicles', 'uex', 'loadout'))


def buy_areas(visible_only: bool = False) -> list:
    """買得到載具的「星系／行星／地點」（三段篩選的選項）；visible_only＝玩家端，只賣不顯示載具的地點不列。"""
    index = _buy_index()
    return buy_area.options(index, buy_area.unlisted_ids('vehicle_master', index, visible_only))


def bought_in(*area, only: bool = False) -> dict:
    """在所選地點（星系, 行星, 地點）買得到的載具：{uuid: {buy_min, buy_count, buy_at, cheaper}}（規則見 buy_area）。"""
    return buy_area.bought_in(_buy_index(), *area, only=only)


#: 「取得方式」篩選的值 → summary_map 裡要有值的欄位
ACQUIRE_FIELDS = {'buy': 'buy_min', 'rent': 'rent_min'}


def vehicle_ids_with(acquire) -> set:
    """「只看可用遊戲幣購買／可租船」：有對應價格的 vehicle uuid。

    acquire：'buy'／'rent' 的清單，多選取聯集（同站其他多選篩選的規則）；不認得的值忽略。
    """
    fields = [ACQUIRE_FIELDS[a] for a in (acquire or []) if a in ACQUIRE_FIELDS]
    if not fields:
        return set()
    return {uuid for uuid, s in summary_map().items() if any(s.get(f) for f in fields)}


def vehicle_ids_in_buy_range(low=None, high=None, field: str = 'buy_min') -> set:
    """遊戲內最低購買價（field='buy_min'）或最低租船價（'rent_min'）落在範圍內的 vehicle uuid
    （沒有這種價格的不算）。"""
    out = set()
    for uuid, s in summary_map().items():
        price = s.get(field)
        if not price or (low is not None and price < low) or (high is not None and price > high):
            continue
        out.add(uuid)
    return out


def attach_summaries(rows: list, key: str = '_id', target: Optional[str] = None) -> list:
    """把 summary_map 的結果掛到每一列的 `uex_price`（沒有價格就是 None）。

    key：列裡放 vehicle uuid 的欄位；target：要掛在列裡哪個子 dict（例如艦隊列的 'vehicle'）。
    """
    uuids = [r.get(key) for r in rows if r.get(key)]
    summaries = summary_map(uuids) if uuids else {}
    for r in rows:
        holder = r.get(target) if target else r
        if isinstance(holder, dict):
            holder['uex_price'] = summaries.get(r.get(key))
    return rows


def buy_prices_at(choices: dict) -> dict:
    """艦隊「遊戲幣總價用哪個價格」：{vehicle_uuid: 終端 id} → {vehicle_uuid: {price, buy_at}}（那個終端目前的購買價與地點）
    （終端不再賣這艘的不列，呼叫端退回最低價）。一次查完。"""
    choices = {u: str(t) for u, t in (choices or {}).items() if u and t}
    if not choices:
        return {}
    inv = _uex_ids_by_vehicle(vehicle_links())
    by_variant = {v: u for u in choices for i in inv.get(u) or [] for v in _id_variants(i)}
    if not by_variant:
        return {}
    collection, field = KINDS['purchase']
    out: dict = {}
    for r in get_db()[collection].find({'id_vehicle': {'$in': list(by_variant)}, field: {'$gt': 0}},
                                       {'id_vehicle': 1, 'id_terminal': 1, field: 1}):
        uuid = by_variant.get(r.get('id_vehicle'))
        price = _num(r.get(field))
        if uuid and price and str(r.get('id_terminal')) == choices[uuid]:
            out[uuid] = (price, r)
    terminals = {str(t.get('id', t['_id'])): t for t in get_db()[TERMINALS].find({'_id': {'$in': list(choices.values())}})}
    return {uuid: {'price': price, 'buy_at': {'location': terminal_summary(terminals.get(choices[uuid]), r)['location'], 'count': 1}}
            for uuid, (price, r) in out.items()}


def prices_for(vehicle_uuid: str) -> dict:
    """某載具的遊戲內購買／租船地點：{purchase: [...], rental: [...]}，各自依價格由低到高。"""
    inv = _uex_ids_by_vehicle(vehicle_links())
    uex_ids = inv.get(vehicle_uuid) or []
    out = {'purchase': [], 'rental': []}
    if not uex_ids:
        return out
    variants = [v for i in uex_ids for v in _id_variants(i)]
    for kind, (collection, field) in KINDS.items():
        rows = [r for r in get_db()[collection].find({'id_vehicle': {'$in': variants}, field: {'$gt': 0}})
                if r.get('id_terminal') not in (None, '')]
        terminals = {str(t.get('id', t['_id'])): t for t in get_db()[TERMINALS].find(
            {'_id': {'$in': list({str(r['id_terminal']) for r in rows})}})}
        items = [{
            'terminal': terminal_summary(terminals.get(str(r['id_terminal'])), r),
            'price': _num(r.get(field)),
            'date_modified': r.get('date_modified'),
        } for r in rows]
        out[kind] = sorted(items, key=lambda x: (x['price'] or 0, x['terminal']['name'] or ''))
    return out


def admin_list(kind: str, *, q: str = '', star_system: str = '', limit: int = 50, offset: int = 0,
               sort_by: str = '', sort_dir: str = 'asc') -> tuple:
    """後台「艦船 › 購買價格／租船價格」：價格表原始內容（分頁），附對應到的載具主檔。"""
    if kind not in KINDS:
        raise ValueError('kind 只能是 purchase 或 rental')
    collection, field = KINDS[kind]
    db = get_db()
    limit = max(1, min(int(limit or 50), MAX_ADMIN_LIMIT))
    offset = max(0, int(offset or 0))
    conds = []
    if star_system:
        tids = [v for t in db[TERMINALS].find({'star_system_name': star_system}, {'id': 1})
                for v in _id_variants(str(t.get('id', t['_id'])))]
        conds.append({'$or': [{'star_system_name': star_system}, {'id_terminal': {'$in': tids}}]})
    q = (q or '').strip()
    if q:
        rx = re.compile(re.escape(q), re.IGNORECASE)
        vids = [v for u in db[VEHICLES].find({'$or': [{'name': rx}, {'name_full': rx}]}, {'id': 1})
                for v in _id_variants(str(u.get('id', u['_id'])))]
        tids = [v for t in db[TERMINALS].find(
            {'$or': [{'name': rx}, {'nickname': rx}, {'displayname': rx}, {'code': rx}]}, {'id': 1})
            for v in _id_variants(str(t.get('id', t['_id'])))]
        conds.append({'$or': [{'vehicle_name': rx}, {'terminal_name': rx},
                              {'id_vehicle': {'$in': vids}}, {'id_terminal': {'$in': tids}}]})
    filt = {'$and': conds} if conds else {}
    total = db[collection].count_documents(filt)
    from src.models.sorting import sort_spec
    spec = sort_spec(sort_by, sort_dir, {
        'vehicle': 'vehicle_name', 'price': field, 'terminal': 'terminal_name',
        'location': ['star_system_name', 'planet_name', 'terminal_name'], 'date_modified': 'date_modified',
    }, [('vehicle_name', 1), (field, 1), ('_id', 1)])
    docs = list(db[collection].find(filt).sort(spec).skip(offset).limit(limit))

    links = vehicle_links()
    uex = {str(u.get('id', u['_id'])): u for u in db[VEHICLES].find(
        {'_id': {'$in': list({str(d.get('id_vehicle')) for d in docs})}}, {'id': 1, 'name': 1, 'name_full': 1})}
    masters = {m['_id']: m for m in db['vehicle_master'].find(
        {'_id': {'$in': list({links[str(d.get('id_vehicle'))] for d in docs if str(d.get('id_vehicle')) in links})}},
        {'name': 1})}
    terminals = {str(t.get('id', t['_id'])): t for t in db[TERMINALS].find(
        {'_id': {'$in': list({str(d.get('id_terminal')) for d in docs})}})}
    rows = []
    for d in docs:
        vid = str(d.get('id_vehicle'))
        u = uex.get(vid) or {}
        uuid = links.get(vid)
        rows.append({
            'id': str(d['_id']),
            'uex_vehicle': {'id': vid, 'name': u.get('name_full') or u.get('name') or d.get('vehicle_name') or ''},
            'vehicle': {'uuid': uuid, 'name': (masters.get(uuid) or {}).get('name')} if uuid else None,
            'terminal': terminal_summary(terminals.get(str(d.get('id_terminal'))), d),
            'price': _num(d.get(field)),
            'date_added': d.get('date_added'),
            'date_modified': d.get('date_modified'),
        })
    return rows, total
