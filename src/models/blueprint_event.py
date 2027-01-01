"""藍圖的解鎖來源：任務獎勵（任務資料庫反查，src/models/mission.py）與**限時活動的進度獎勵**。

活動進度獎勵不在任務合約裡（全服進度達標才發），任務資料庫對不到，只有 scunpacked-data 藍圖的
獎勵池名稱看得出來：`BP_REWARDS_Xenothreat2_85_02` ＝「Return of XenoThreat」進度 85% 的第 2 組。
獎勵池名稱存在 blueprint_quality_master.reward_pools（「藍圖」同步，src/scdata.py map_blueprint_quality）。

遊戲有新活動時在 EVENTS 加一條（獎勵池名稱裡的代號 → 活動名稱），中文放人工條目 item_event。
其他結尾也有數字的獎勵池（例如護甲套裝 BP_REWARD_cds_combat_heavy_core_01_02_02）不是活動。
"""

import re

from src.models.blueprint_quality import COLLECTION
from src.mongo import get_db
from src.sc_zh import item_event_zh

EVENTS = {'xenothreat2': 'Return of XenoThreat'}
_POOL = rf"^BP_REWARDS?_({'|'.join(EVENTS)})_(\d+)_\d+$"
_POOL_RE = re.compile(_POOL, re.I)


def event_of(reward_pools) -> dict | None:
    """獎勵池名稱 → `{name, name_zh, progress}`（progress＝活動進度 %；同一張在好幾組取最早解鎖的）。"""
    hits = [(int(m.group(2)), EVENTS[m.group(1).lower()])
            for m in (_POOL_RE.match(k) for k in reward_pools or [] if isinstance(k, str)) if m]
    if not hits:
        return None
    progress, name = min(hits)
    return {'name': name, 'name_zh': item_event_zh(name), 'progress': progress}


def _query(extra=None) -> dict:
    return {'reward_pools': {'$regex': _POOL, '$options': 'i'}, 'is_current': {'$ne': False}, **(extra or {})}


def events_for(blueprint_uuids) -> dict:
    """`{blueprint_uuid: 活動}`，只回活動獎勵的。"""
    ids = [u for u in set(blueprint_uuids or []) if u]
    if not ids:
        return {}
    rows = get_db()[COLLECTION].find(_query({'_id': {'$in': ids}}), {'reward_pools': 1})
    return {r['_id']: event_of(r['reward_pools']) for r in rows}


def unlockable_uuids(visible_only: bool = False) -> set:
    """要解鎖才拿得到的藍圖：有任務會給的＋活動進度獎勵（「需任務解鎖」篩選用）。"""
    from src.models.mission import Mission
    return set(Mission.blueprint_uuids_with_missions(visible_only=visible_only)) | {
        r['_id'] for r in get_db()[COLLECTION].find(_query(), {'_id': 1})}


def attach_unlocks(rows, key: str = '_id', visible_only: bool = False):
    """每列補上 mission_count（會給這張藍圖的任務數）與 event（活動進度獎勵，不是就沒有這個欄位）。"""
    from src.models.mission import Mission
    rows = list(rows)
    ids = [r[key] for r in rows if r.get(key)]
    counts, events = Mission.counts_for_blueprints(ids, visible_only=visible_only), events_for(ids)
    for r in rows:
        if r.get(key):
            r['mission_count'] = counts.get(r[key], 0)
            if r[key] in events:
                r['event'] = events[r[key]]
    return rows
