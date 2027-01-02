"""載具的篩選條件（資料庫 › 艦船 `/item/vehicles`、查詢持有資訊 `/player/fleet/holders` 共用）：
取得方式、其他資料、價格（美金／遊戲幣／租用）與貨艙範圍 → 查詢參數解析、換成符合的 vehicle uuid。"""
from flask import request

from app._shared import num_arg
from src.models import uex_vehicle_price

#: 取得方式（acquire，多選取聯集）：buy／rent 看 UEX 價格，wikelo／store 看 src/models/vehicle_features.py
VEHICLE_ACQUIRE = ('buy', 'rent', 'wikelo', 'store')
#: 其他資料（feature，多選取聯集）：src/models/vehicle_features.py
VEHICLE_DATA_FEATURES = ('loaner', 'cargo_grid', 'loadout')


def vehicle_filter_args() -> dict:
    """{acquire, features, auec, rent, ranges}；ranges＝載具主檔欄位的範圍（官網售價 msrp、貨艙 SCU），給 VehicleMaster。"""
    def span(key):
        return num_arg(f'{key}_min'), num_arg(f'{key}_max')
    return {
        'acquire': [a for a in request.args.getlist('acquire') if a in VEHICLE_ACQUIRE],
        'features': [f for f in request.args.getlist('feature') if f in VEHICLE_DATA_FEATURES],
        'auec': span('auec'), 'rent': span('rent'),
        'ranges': {'msrp': span('usd'), 'cargo_capacity_scu': span('scu')},
    }


def vehicle_id_limits(acquire, auec_range, rent_range=(None, None), features=(), owned=None, bought=None, only=None):
    """「取得方式」「其他資料」「我已擁有／未擁有」與「遊戲幣購買價／租船價範圍」先算出符合的 vehicle uuid
    （欄位之間取交集，同一欄位多選取聯集）；都沒有回 None。
    owned＝(True／False, 我的艦隊 uuid)：False 是「未擁有」，用「全部載具 − 我的艦隊」算。
    bought＝所選購買地點買得到的 {uuid: {buy_min}}（None＝沒選地點）；有選時購買價範圍比那裡的價格。
    only＝只在這些 uuid 裡找（願望清單；None＝不限）。"""
    from src.models import vehicle_features
    ids = None if only is None else set(only)
    if acquire:
        got = uex_vehicle_price.vehicle_ids_with([a for a in acquire if a in ('buy', 'rent')])
        got |= vehicle_features.ids_with_any([a for a in acquire if a in ('wikelo', 'store')])
        ids = got if ids is None else ids & got
    if features:
        got = vehicle_features.ids_with_any(features)
        ids = got if ids is None else ids & got
    if owned is not None:
        want, mine = owned
        if want:
            ids = set(mine) if ids is None else ids & set(mine)
        else:
            from src.mongo import get_db
            rest = {v['_id'] for v in get_db()['vehicle_master'].find({}, {'_id': 1})} - set(mine)
            ids = rest if ids is None else ids & rest
    if bought is not None:
        low, high = auec_range
        got = {u for u, s in bought.items() if (low is None or s['buy_min'] >= low) and (high is None or s['buy_min'] <= high)}
        ids = got if ids is None else ids & got
        auec_range = (None, None)
    for field, (low, high) in (('buy_min', auec_range), ('rent_min', rent_range)):
        if low is None and high is None:
            continue
        in_range = uex_vehicle_price.vehicle_ids_in_buy_range(low, high, field=field)
        ids = in_range if ids is None else ids & in_range
    return ids
