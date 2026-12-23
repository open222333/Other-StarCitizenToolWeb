"""資料庫 › 艦船的「取得方式／資料」篩選：每種條件算出符合的載具主檔 uuid（GET /item/vehicles 的 feature 參數）。

遊戲幣可買、可租在 src/models/uex_vehicle_price.py（acquire=buy|rent）；這裡是其他來源：
- wikelo      維克洛換得到（wikelo_trades 目前的交易，獎勵裡有這艘船）
- store       RSI 官網商店現在買得到（src/models/ccu.py 的船價列表 on_sale：單買或 Warbond 正在上架）
- loaner      RSI 借用船清單有這艘（買這艘會附借用船，src/models/ship_loaner.py）
- cargo_grid  有貨物網格（cargo_grid_master，sc-cargo.space）
- loadout     有配裝資料（ship_loadout_master，scunpacked-data；_id 跟載具主檔同一套 uuid，對不到再比 class_name）

每種各留一份快取（LatestCache），key＝相關同步項目最後的 run_id，同步過才重算。
"""
from src.mongo import get_db
from src.sync_version import LatestCache, run_ids

#: feature → (顯示名稱, 相關的同步項目)
FEATURES = {
    'wikelo': ('維克洛可換', ('wikelo',)),
    'store': ('官網商店販售中', ('ccu', 'openhangar', 'vehicles')),
    'loaner': ('有借用船', ('loaners', 'vehicles')),
    'cargo_grid': ('有貨物網格', ('cargo_grids',)),
    'loadout': ('有配裝資料', ('loadout', 'vehicles')),
}


def _wikelo() -> set:
    out = set()
    for r in get_db()['wikelo_trades'].find({'is_current': True}, {'reward_uuids': 1}):
        out.update(u for u in r.get('reward_uuids') or [] if u)
    return out


def _store() -> set:
    from src.models import ccu
    return {r['vehicle_uuid'] for r in ccu.ship_price_list() if r.get('on_sale') and r.get('vehicle_uuid')}


def _loaner() -> set:
    from src.models import ship_loaner
    ships = [(v['_id'], v.get('name') or '', v.get('manufacturer_name') or '')
             for v in get_db()['vehicle_master'].find({'is_current': {'$ne': False}}, {'name': 1, 'manufacturer_name': 1})]
    return {k for k, row in ship_loaner.for_ships(ships).items() if row.get('loaners')}


def _cargo_grid() -> set:
    out = set()
    for r in get_db()['cargo_grid_master'].find({'is_current': {'$ne': False}}, {'vehicle_uuids': 1, 'vehicle_uuid': 1}):
        out.update(u for u in (r.get('vehicle_uuids') or [r.get('vehicle_uuid')]) if u)
    return out


def _loadout() -> set:
    db = get_db()
    ids, classes = set(), set()
    for r in db['ship_loadout_master'].find({'is_current': {'$ne': False}}, {'class_name': 1}):
        ids.add(r['_id'])
        if r.get('class_name'):
            classes.add(r['class_name'].lower())
    return {v['_id'] for v in db['vehicle_master'].find({}, {'class_name': 1})
            if v['_id'] in ids or (v.get('class_name') or '').lower() in classes}


_LOADERS = {'wikelo': _wikelo, 'store': _store, 'loaner': _loaner, 'cargo_grid': _cargo_grid, 'loadout': _loadout}
_caches = {k: LatestCache(fn) for k, fn in _LOADERS.items()}


_ALL_JOBS = tuple(dict.fromkeys(j for _, jobs in FEATURES.values() for j in jobs))


def _versions() -> dict:
    """各同步項目最後的 run_id（一次查完；每個條件的快取 key 從這裡挑自己要的）。"""
    return dict(zip(_ALL_JOBS, run_ids(*_ALL_JOBS).split('|')))


def ids_with(feature: str, versions: dict = None) -> set:
    """符合某個條件的載具 uuid。不認得的 feature 丟 KeyError。versions：_versions() 的結果（好幾個條件一起查時共用）。"""
    _, jobs = FEATURES[feature]
    versions = versions if versions is not None else _versions()
    return set(_caches[feature].get('|'.join(versions.get(j, '') for j in jobs)))


def ids_with_any(features) -> set:
    """好幾個條件取聯集（跟 acquire 一樣：同一欄位多選＝符合任一個）。"""
    out, versions = set(), _versions()
    for f in features:
        out |= ids_with(f, versions)
    return out


def attach(rows: list, key: str = 'vehicle_uuid', target: str = 'vehicle') -> None:
    """我的艦隊每筆的 vehicle 補 features（符合的條件 key 清單），前端在自己的艦隊裡篩「維克洛可換」這些用。"""
    versions = _versions()
    sets = {f: ids_with(f, versions) for f in FEATURES}
    for row in rows:
        dest = row.get(target)
        if isinstance(dest, dict):
            dest['features'] = [f for f, ids in sets.items() if row.get(key) in ids]


def clear_caches() -> None:
    for c in _caches.values():
        c.clear()
