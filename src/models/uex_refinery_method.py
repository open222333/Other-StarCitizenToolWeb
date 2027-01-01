"""UEX 精煉方式（/refineries_methods）與玩家回報的精煉紀錄（/refineries_audits）。

- `uex_refinery_methods`：方法 ID、名稱（例如 Dinyx Solventation），UEX 有給評等（產率／成本／速度等級）就一併帶出；
  礦物頁就算沒有玩家紀錄也會列出全部方式與等級。
- `uex_refinery_audits`：玩家回報的每一筆精煉工作——原礦量、產出量、成本、時間、方法、站點、遊戲版本。
  礦物頁用它算「這種礦用每種方式精煉，實際的產出率／每 SCU 成本／每 SCU 時間」（樣本數一併顯示）。
- `uex_refinery_capacities`：精煉站估算容量（%），整理在 src/models/uex_refinery_yield.py 的 list_capacities()。

UEX 實際欄位（2027-01-02 對過 API）：quantity／quantity_yield 是遊戲精煉介面的單位（cSCU，100＝1 SCU），
total_cost 是 aUEC、total_time 是分鐘，method 是方式的代號（`dinyx_solventation`，比對名稱時不分大小寫與底線）；
評等 1–3（產率、成本：低／中／高；速度：慢／中／快）。其他 *_FIELDS 是備用的候選名稱，依序取第一個有值的。

只用「最新遊戲版本」的紀錄算平均（舊版本的精煉數值可能不同）；紀錄沒有版本欄位就全部一起算。
"""

import re
from typing import Optional

from src.models.uex_commodity import base_name
from src.mongo import get_db

METHODS = 'uex_refinery_methods'
AUDITS = 'uex_refinery_audits'
CAPACITIES = 'uex_refinery_capacities'

_COMMODITY_FIELDS = ('commodity_name', 'commodity')
_METHOD_FIELDS = ('method_name', 'refinery_method_name', 'method')
_INPUT_FIELDS = ('quantity', 'quantity_raw', 'quantity_input', 'quantity_inert', 'scu_input')
_OUTPUT_FIELDS = ('quantity_yield', 'quantity_refined', 'quantity_output', 'yield', 'scu_output')
_COST_FIELDS = ('total_cost', 'cost', 'price', 'value_cost')
# 時間：分鐘欄位優先，其次秒、時（換算成分鐘）
_TIME_FIELDS = (('total_time', 1), ('time_minutes', 1), ('duration_minutes', 1), ('minutes', 1),
                ('time_seconds', 1 / 60), ('duration_seconds', 1 / 60), ('duration', 1 / 60), ('time', 1 / 60),
                ('time_hours', 60), ('hours', 60))
#: quantity 系列欄位的單位：100 單位（cSCU）＝ 1 SCU
UNITS_PER_SCU = 100
_VERSION_FIELDS = ('game_version', 'version')
# 方法本身的評等（等級數字，不是實際 %／aUEC／分鐘；依序取第一個有值的）
_RATING_FIELDS = {'yield': ('rating_yield', 'yield_rating', 'rating_yields', 'yield'),
                  'cost': ('rating_cost', 'cost_rating', 'cost'),
                  'speed': ('rating_speed', 'speed_rating', 'rating_time', 'time_rating', 'speed')}


def _num(value) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(',', ''))
        except ValueError:
            return None
    return None


def _first(row: dict, fields) -> Optional[float]:
    for f in fields:
        v = _num(row.get(f))
        if v is not None:
            return v
    return None


def _first_text(row: dict, fields) -> str:
    for f in fields:
        v = row.get(f)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ''


def _minutes(row: dict) -> Optional[float]:
    for f, factor in _TIME_FIELDS:
        v = _num(row.get(f))
        if v is not None:
            return v * factor
    return None


def _method_key(name: str) -> str:
    """比對方式名稱用：`dinyx_solventation` 與 `Dinyx Solventation` 視為同一種。"""
    return re.sub(r'[\W_]+', ' ', name or '').strip().lower()


def _version_key(v: str):
    """版本號排序用：數字段比數字、其他比文字（每段是 (0, 數字) 或 (1, 文字)，不會拿 int 跟 str 比而出錯）。"""
    return [(0, int(p), '') if p.isdigit() else (1, 0, p.lower()) for p in re.split(r'[.\-\s]+', v or '') if p]


def list_methods() -> list:
    """精煉方式清單 [{id, name, code, ratings: {yield, cost, speed}}]。"""
    out = []
    for row in get_db()[METHODS].find({}, {'_sync': 0}):
        name = _first_text(row, ('name', 'method_name'))
        if not name:
            continue
        ratings = {k: _first(row, fields) for k, fields in _RATING_FIELDS.items()}
        out.append({'id': row.get('id'), 'name': name, 'code': row.get('code') or '',
                    'ratings': {k: v for k, v in ratings.items() if v is not None}})
    return sorted(out, key=lambda r: r['name'].lower())


def method_stats() -> dict:
    """依礦物×方式彙整玩家回報的精煉紀錄（只取最新遊戲版本）。

    回傳 {'version': '4.x', 'rows': [{base, commodity, method, samples, yield_pct, cost_per_scu, minutes_per_scu}]}：
      yield_pct      ＝ 產出量合計 ÷ 原礦量合計 × 100
      cost_per_scu   ＝ 成本合計 ÷ 原礦量合計 × 100（cSCU → SCU）（aUEC／每 SCU 原礦）
      minutes_per_scu＝ 時間合計 ÷ 原礦量合計 × 100（分鐘／每 SCU 原礦）
    """
    methods = list_methods()
    names = {str(m.get('id')): m['name'] for m in methods}
    by_key = {_method_key(m['name']): m['name'] for m in methods}
    records = []
    for row in get_db()[AUDITS].find({}, {'_sync': 0}):
        commodity = _first_text(row, _COMMODITY_FIELDS)
        method = _first_text(row, _METHOD_FIELDS) or names.get(str(row.get('id_method') or row.get('id_refinery_method')), '')
        method = by_key.get(_method_key(method), method)
        qty_in = _first(row, _INPUT_FIELDS)
        if not commodity or not method or not qty_in or qty_in <= 0:
            continue
        records.append({'commodity': commodity, 'method': method, 'in': qty_in,
                        'out': _first(row, _OUTPUT_FIELDS), 'cost': _first(row, _COST_FIELDS),
                        'minutes': _minutes(row), 'version': _first_text(row, _VERSION_FIELDS)})

    versions = sorted({r['version'] for r in records if r['version']}, key=_version_key)
    latest = versions[-1] if versions else ''
    if latest:
        records = [r for r in records if r['version'] == latest]

    groups: dict = {}
    for r in records:
        g = groups.setdefault((base_name(r['commodity']), r['method']), {
            'commodity': r['commodity'], 'samples': 0,
            'in': 0.0, 'out': 0.0, 'out_in': 0.0, 'cost': 0.0, 'cost_in': 0.0, 'min': 0.0, 'min_in': 0.0})
        g['samples'] += 1
        g['in'] += r['in']
        # 各項只用「有這個欄位」的紀錄算，分母也只算那些紀錄的原礦量
        if r['out'] is not None:
            g['out'] += r['out']; g['out_in'] += r['in']
        if r['cost'] is not None:
            g['cost'] += r['cost']; g['cost_in'] += r['in']
        if r['minutes'] is not None:
            g['min'] += r['minutes']; g['min_in'] += r['in']

    rows = []
    for (base, method), g in groups.items():
        rows.append({
            'base': base, 'commodity': g['commodity'], 'method': method, 'samples': g['samples'],
            'yield_pct': round(g['out'] / g['out_in'] * 100, 1) if g['out_in'] else None,
            'cost_per_scu': round(g['cost'] / g['cost_in'] * UNITS_PER_SCU, 1) if g['cost_in'] else None,
            'minutes_per_scu': round(g['min'] / g['min_in'] * UNITS_PER_SCU, 2) if g['min_in'] else None,
        })
    rows.sort(key=lambda r: (r['base'], -(r['yield_pct'] or 0), r['method']))
    return {'version': latest, 'rows': rows}
