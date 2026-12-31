"""關注（玩家想留意的任務、藍圖）：collection `follows`，每位玩家各自一份；共用的部分見 src/models/saved_list.py。

kind：mission 任務（mission_master）、blueprint 藍圖（blueprint_master）。
玩家頁面不顯示的不能加入；加入後才不顯示或下架的，清單只留名稱並標「已下架」。
"""
from src.models.saved_list import SavedList

KINDS = ('mission', 'blueprint')
KIND_LABELS = {'mission': '任務', 'blueprint': '藍圖'}


class FollowError(ValueError):
    """使用者錯誤（訊息直接給玩家看）。"""


FOLLOWS = SavedList('follows', '關注', KINDS, 300, FollowError)


def _masters(kind: str, ids: list) -> dict:
    """{id: 主檔的列表欄位}，只有現行而且玩家頁面顯示的。"""
    from src.models.item import BlueprintMaster
    from src.models.mission import Mission
    from src.models.visibility import is_visible
    if not ids:
        return {}
    docs = Mission.briefs_by_ids(ids) if kind == 'mission' else BlueprintMaster.by_ids(ids)
    return {i: d for i, d in docs.items() if d.get('is_current') is not False and is_visible(d)}


def _lookup_name(kind: str, ref_id: str):
    doc = _masters(kind, [ref_id]).get(ref_id) or {}
    return doc.get('title' if kind == 'mission' else 'name') or None


def add(player_id, kind: str, ref_id) -> dict:
    return FOLLOWS.add(player_id, kind, ref_id, _lookup_name)


def list_for_player(player_id) -> list:
    """新加入的在前。每列：_id, kind, kind_label, ref_id, name, name_zh, created_at, missing（已下架或不顯示）,
    data（主檔的列表欄位；藍圖另有 mission_count＝會給它的任務數；missing 時是 None）。"""
    from src.models.mission import Mission
    docs = FOLLOWS.docs(player_id)
    masters = {k: _masters(k, [d['ref_id'] for d in docs if d['kind'] == k]) for k in KINDS}
    counts = Mission.counts_for_blueprints(list(masters['blueprint']), visible_only=True)
    for i, bp in masters['blueprint'].items():
        bp['mission_count'] = counts.get(i, 0)
    rows = []
    for d in docs:
        kind = d['kind']
        master = masters[kind].get(d['ref_id'])
        title = 'title' if kind == 'mission' else 'name'
        name = (master or {}).get(title) or d.get('name')
        name_zh = (master or {}).get(f'{title}_zh')
        rows.append({**FOLLOWS.key(d), 'kind_label': KIND_LABELS[kind], 'name': name,
                     'name_zh': name_zh if name_zh and name_zh != name else None,
                     'created_at': d.get('created_at'), 'missing': master is None, 'data': master})
    return rows
