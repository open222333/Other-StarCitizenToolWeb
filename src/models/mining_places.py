"""採礦區（mining_location_master 一筆＝一個「Provider」）實際涵蓋哪些地點、在星圖的哪裡。

上游一個採礦區常常掛好幾個地點（例如 HPP_Lagrange_A 是 HUR L1 與 HUR L4，小行星團低產量區有 20 個拉格朗日點），
同步時只把第一個存成 location_name；完整清單在 raw.Locations。這裡展開成 places，名稱直接對地點資料
（starmap_master，名稱跟 Locations 的 Name 相同）取座標，給礦物的產地清單與星圖標記用：
    {name, name_zh, type, system, system_key, points: [[x, y, z]…]}（公尺；對不到座標的 points 是空的）
小行星帶這種沒有單一座標的，用名稱開頭相同的地點（Keeger Belt Cluster、Glaciem Ring Mission Location…）當代表點。
"""
from src.models.item import escape_regex
from src.mongo import get_db
from src.sc_zh import location_name_zh

#: 一整片小行星帶拆成幾十個「Mining Base #…」的採礦區：合成一個地點，底下的座標都當代表點
REGIONS = {'HPP_AaronHalo': 'Aaron Halo'}
#: 一個地點最多帶幾個代表點（小行星帶）
MAX_POINTS = 60
#: 上游的類型寫法不一致（lagrange／lagrangepoint、asteroidvalidqt）
_TYPES = {'lagrangepoint': 'lagrange', 'asteroidvalidqt': 'cluster', 'unknown': None, '': None}


def _points(row: dict) -> list:
    spots = row.get('positions') or [row.get('pos')]
    return [[round(float(p[k]), 1) for k in 'xyz'] for p in spots if p and all(k in p for k in 'xyz')]


class _Starmap:
    """名稱（小寫）→ 有座標的地點；只查這次用得到的名稱。"""

    def __init__(self, names):
        names = sorted({n for n in names if n})
        self.rows: list = []
        if names:
            pattern = '^(' + '|'.join(escape_regex(n) for n in names) + r')(\s|$)'
            self.rows = list(get_db()['starmap_master'].find(
                {'is_current': True, 'pos': {'$ne': None}, 'name': {'$regex': pattern, '$options': 'i'}},
                {'name': 1, 'pos': 1, 'positions': 1, 'pos_system': 1, 'system_name': 1}))

    def find(self, name: str, system: str, belt: bool) -> tuple:
        """(星系代號, [座標…])。同名的有好幾個（例如 Derelict Outpost）又不是小行星帶時不猜，當作對不到。"""
        low = (name or '').lower()
        exact = [r for r in self.rows if (r.get('name') or '').lower() == low]
        hits = exact or ([r for r in self.rows if (r.get('name') or '').lower().startswith(low + ' ')] if belt else [])

        def key(r):
            return (r.get('pos_system') or r.get('system_name') or '').lower()
        hits = [r for r in hits if key(r) == (system or '').lower()] or hits
        points = [p for r in hits for p in _points(r)]
        if not points or (not belt and len(points) > 1):
            return (system or '').lower(), []
        return key(hits[0]), points[:MAX_POINTS]


def attach_places(rows: list, raw_by_id: dict) -> list:
    """每筆採礦區補上 places；raw_by_id＝{_id: 上游 Locations}，沒有的用 location_name 當唯一的地點。"""
    specs = {}
    for row in rows:
        region = REGIONS.get(row.get('provider_name') or '')
        found = [x for x in raw_by_id.get(row['_id']) or [] if isinstance(x, dict) and x.get('Name')]
        if region:
            specs[row['_id']] = [(region, 'belt', row.get('system'), [x['Name'] for x in found if x.get('Type') != 'star'])]
        else:
            specs[row['_id']] = [(x['Name'], _TYPES.get(x.get('Type') or '', x.get('Type')), x.get('System'), None) for x in found] \
                or [(row.get('location_name'), row.get('location_type'), row.get('system'), None)]
    starmap = _Starmap(n for spec in specs.values() for name, _, _, members in spec for n in members or [name])
    for row in rows:
        out, seen = [], set()
        for name, kind, system, members in specs[row['_id']]:
            if not name or (system, name) in seen:
                continue
            seen.add((system, name))
            if members:
                points = [p for m in members for p in starmap.find(m, system, True)[1][:1]]
                key = (system or '').lower()
            else:
                key, points = starmap.find(name, system, kind in ('belt', 'lagrange', 'cluster'))
            out.append({'name': name, 'name_zh': location_name_zh(name), 'type': kind, 'system': system,
                        'system_key': key, 'points': points[:MAX_POINTS]})
        row['places'] = out
    return rows
