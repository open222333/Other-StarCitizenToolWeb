"""「查詢持有資訊」三種查詢（Inventory.search_filtered、Blueprint.find_holders、Fleet.find_holders）共用的條件組裝。"""


def scid_condition(player_scid):
    """持有者條件（遊戲ID，一個或清單）→ Mongo 條件；None＝不限。空清單是「沒有人符合」，不是不限。"""
    if isinstance(player_scid, (list, tuple, set)):
        return {'$in': list(player_scid)}
    return (player_scid or '').strip() or None


def count_match(ranges: dict) -> list:
    """$group 之後的數量範圍 {欄位: (下限, 上限)} → pipeline 的 $match（都沒給是空的）。"""
    cond = {}
    for field, (low, high) in ranges.items():
        span = {**({'$gte': low} if low is not None else {}), **({'$lte': high} if high is not None else {})}
        if span:
            cond[field] = span
    return [{'$match': cond}] if cond else []
