"""對接來源檢查：每次同步時記下上游每個欄位的概況，跟上一次比，有變動就列在後台「資料同步排程 › 對接來源檢查」。

上游改了欄位時同步不會失敗，只會安靜地少收或收到空值（例：Wiki 5.0 新任務的聲望數字是空的、公會門檻一直有給但沒收）。

同步時（tasks/scdata_sync.py）每筆原始資料丟給 Profile.add()，全部讀完呼叫 finish()，結果存 source_watch（一個來源一筆）：
  - 欄位概況：頂層與往下一層（「faction.name」；陣列是「reputation_gained[].amount」），記出現筆數、有值筆數、null 筆數、型別
  - 分類值：不同的值很少的文字欄位（任務類型…），出現沒看過的值要知道
  - changes：這次跟上次的差異，留 KEEP_DAYS 天
  - unread：有值、但我們的 mapper 沒有讀的欄位（拿 SAMPLE 筆試跑，看它讀了哪些）
這裡出錯不影響同步（呼叫端一律經過 safe）。
"""
import logging
import re
from datetime import datetime, timedelta
from functools import wraps
from typing import Callable, Optional

from src.mongo import get_db

logger = logging.getLogger(__name__)

COLLECTION = 'source_watch'
KEEP_DAYS = 30
SAMPLE = 2000
#: 每個來源最多記幾個欄位、變動、分類值
MAX_FIELDS, MAX_CHANGES, MAX_VALUES = 1500, 200, 40
#: 一個物件底下的欄位名稱超過這麼多種，就是「用 id／名稱當 key」的對照表，不逐一記
MAX_CHILDREN = 60
#: 筆數變少到上次的這個比例以下才列
COUNT_DROP = 0.8

KINDS = {
    'version': '版本變了', 'deprecated': '即將移除', 'missing': '欄位不見了', 'new': '新欄位', 'type': '型別變了',
    'emptied': '值大量變空', 'nulls': '開始出現空值', 'value': '新的分類值', 'count': '筆數變少',
}
#: 要處理的（其餘是有空再看）
URGENT = ('deprecated', 'missing', 'type', 'emptied', 'nulls', 'count')

#: 來源代號（冒號前面）→ 顯示名稱
SOURCES = {'wiki': 'Star Citizen Wiki API', 'uex': 'UEX API', 'scunpacked': '遊戲解包資料', 'rsi': 'RSI 官方商店',
           'openhangar': 'Open Hangar', 'loaners': 'RSI 借用船清單'}
#: mapper 沒讀、但從留著的原始資料（raw）另外用到的欄位
RAW_READ = {
    'wiki:items': {'description_data', 'class', 'clothing', 'suit_armor', 'mass', 'uex_prices'},
    'wiki:vehicle-items': {'description_data', 'class', 'mass', 'uex_prices'},
}
_VERSION_FIELDS = ('version', 'game_version')
#: 每筆都不同、看了沒意義的（連結、時間、編號、長文字）
_NOT_CATEGORY = re.compile(r'(url|link|uuid|guid|slug|name|title|description|version|date|_at$|(^|[_.\]])id$|key$|label$|path)', re.I)

#: 上游在 meta 標示即將移除的欄位（wiki_rows 讀到時記在這裡，finish 時取用）
_deprecated: dict = {}


def safe(fn: Callable) -> Callable:
    """檢查失敗只寫 log，不影響同步。"""
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.exception('source_watch: %s 失敗（不影響同步）', fn.__name__)
            return None
    return run


def note_deprecated(key: str, fields) -> None:
    if isinstance(fields, dict) and fields:
        _deprecated[key] = {str(k): str(v)[:200] for k, v in fields.items()}


def _type(value) -> str:
    if isinstance(value, bool):
        return 'bool'
    if isinstance(value, (int, float)):
        return 'number'
    return {str: 'text', dict: 'object', list: 'list'}.get(type(value), type(value).__name__)


def _filled(value) -> bool:
    return value not in (None, '', [], {})


class _Track(dict):
    """記下被讀過哪些欄位的 dict（餵給 mapper 用）；整份走訪（items／values／複製）不算讀過。"""

    def __init__(self, data: dict, seen: set, prefix: str = '', depth: int = 0):
        super().__init__()
        self._seen, self._prefix = seen, prefix
        for k, v in data.items():
            if depth == 0 and isinstance(v, dict):
                v = _Track(v, seen, f'{k}.', 1)
            elif depth == 0 and isinstance(v, list):
                v = [_Track(x, seen, f'{k}[].', 1) if isinstance(x, dict) else x for x in v]
            super().__setitem__(k, v)

    def _mark(self, key):
        self._seen.add(f'{self._prefix}{key}')

    def get(self, key, default=None):
        self._mark(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self._mark(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self._mark(key)
        return super().__contains__(key)


class Profile:
    """一個來源的欄位概況。mapper 有給就順便找出沒有讀的欄位。partial＝只抓了一部分（每次抓的筆數不同），
    只比欄位有沒有增減，不比筆數與比例。"""

    def __init__(self, key: str, mapper: Optional[Callable] = None, partial: bool = False):
        self.key, self.mapper, self.partial = key, mapper, partial
        self.count = 0
        self.fields: dict = {}
        self.children: dict = {}
        self.versions: dict = {}
        self.read: set = set()
        self.sampled = 0

    def _put(self, path: str, value) -> None:
        f = self.fields.get(path)
        if f is None:
            if len(self.fields) >= MAX_FIELDS:
                return
            f = self.fields[path] = {'n': 0, 'filled': 0, 'null': 0, 'types': set(), 'values': set()}
        f['n'] += 1
        if value is None:
            f['null'] += 1
            return
        f['types'].add(_type(value))
        if _filled(value):
            f['filled'] += 1
            if f['values'] is not None and isinstance(value, str):
                f['values'].add(value[:60])
                if len(f['values']) > MAX_VALUES or len(value) > 60:
                    f['values'] = None

    def _put_children(self, parent: str, value: dict) -> None:
        names = self.children.setdefault(parent, set())
        if names is None:
            return
        names.update(value)
        if len(names) > MAX_CHILDREN:   # 對照表：不逐一記，已經記的拿掉
            self.children[parent] = None
            for path in [p for p in self.fields if p.startswith(parent)]:
                del self.fields[path]
            return
        for k, v in value.items():
            self._put(f'{parent}{k}', v)

    @safe
    def add(self, row) -> None:
        if not isinstance(row, dict):
            return
        self.count += 1
        for k, v in row.items():
            self._put(str(k), v)
            if isinstance(v, dict):
                self._put_children(f'{k}.', v)
            elif isinstance(v, list):
                for x in v[:20]:
                    if isinstance(x, dict):
                        self._put_children(f'{k}[].', x)
        for name in _VERSION_FIELDS:
            v = row.get(name)
            if isinstance(v, str) and v:
                self.versions[v] = self.versions.get(v, 0) + 1
                break
        # 只算 mapper 有收的（回 None 的種類讀到一半就跳出，會把有讀的欄位誤判成沒讀）
        if self.mapper and self.sampled < SAMPLE and self.count <= SAMPLE * 5:
            try:
                self.sampled += self.mapper(_Track(row, self.read)) is not None
            except Exception:
                logger.exception('source_watch: %s 試跑 mapper 失敗，這輪不列沒讀的欄位', self.key)
                self.mapper = None

    def _unread(self) -> list:
        if not self.mapper or not self.sampled:
            return []
        known = self.read | RAW_READ.get(self.key, set())
        out = []
        for path, f in self.fields.items():
            parent = re.split(r'\[\]\.|\.', path, maxsplit=1)[0]
            # 父層沒讀就只列父層；父層整個搬走（沒有逐欄讀）的不列子欄位
            if not f['filled'] or path in known or path in _VERSION_FIELDS:
                continue
            if parent != path and (parent not in known or not any(r != parent and r.startswith((f'{parent}.', f'{parent}[].')) for r in known)):
                continue
            out.append({'field': path, 'filled': f['filled']})
        return sorted(out, key=lambda r: (-r['filled'], r['field']))[:300]

    @safe
    def finish(self, stamp: Optional[datetime] = None) -> Optional[dict]:
        """跟上次比、存起來；回傳這次的變動。沒有資料不存（不要讓空的一輪變成基準）。"""
        deprecated = _deprecated.pop(self.key, {})
        if not self.count:
            return None
        stamp = stamp or datetime.utcnow()
        col = get_db()[COLLECTION]
        prev = col.find_one({'_id': self.key}) or {}
        now = {'count': self.count, 'version': max(self.versions, key=self.versions.get) if self.versions else None,
               'deprecated': deprecated, 'fields': [self._field(p, f) for p, f in sorted(self.fields.items())]}
        found = compare(prev, now, partial=self.partial) if prev else [
            {'kind': 'deprecated', 'field': k, 'detail': v} for k, v in deprecated.items()]
        _keep_values(prev, now)
        fresh = [{**c, 'at': stamp} for c in found]
        same = {(c['kind'], c['field'], c['detail']) for c in found}
        kept = [c for c in prev.get('changes') or [] if c['at'] > stamp - timedelta(days=KEEP_DAYS)
                and (c['kind'], c['field'], c['detail']) not in same]
        col.replace_one({'_id': self.key}, {**now, 'at': stamp, 'partial': self.partial, 'unread': self._unread(),
                                            'changes': (fresh + kept)[:MAX_CHANGES]}, upsert=True)
        if fresh:
            logger.info('source_watch: %s 有 %d 項變動：%s', self.key, len(fresh),
                        '；'.join(f"{KINDS[c['kind']]} {c['field']}" for c in fresh[:20]))
        return {'changes': fresh}

    def _field(self, path: str, f: dict) -> dict:
        values = f['values']
        # 分類欄位：值夠少、而且平均重複十次以上
        category = values and not _NOT_CATEGORY.search(path) and f['filled'] >= 10 * len(values)
        return {'path': path, 'n': f['n'], 'filled': f['filled'], 'null': f['null'], 'types': sorted(f['types']),
                'values': sorted(values) if category else None}


def _keep_values(prev: dict, now: dict) -> None:
    """看過的分類值一直記著：暫時消失再出現不算新的。"""
    old = {f['path']: f.get('values') for f in prev.get('fields') or []}
    for f in now['fields']:
        if f['values'] is not None and old.get(f['path']):
            f['values'] = sorted(set(f['values']) | set(old[f['path']]))[:MAX_VALUES * 3]


def compare(prev: dict, now: dict, partial: bool = False) -> list:
    """兩次概況的差異：[{kind, field, detail}]。"""
    out = []

    def add(kind, field, detail=''):
        out.append({'kind': kind, 'field': field, 'detail': detail})
    if prev.get('version') and now.get('version') and prev['version'] != now['version']:
        add('version', '', f"{prev['version']} → {now['version']}")
    for k, v in (now.get('deprecated') or {}).items():
        if k not in (prev.get('deprecated') or {}):
            add('deprecated', k, v)
    if not partial and now['count'] < prev.get('count', 0) * COUNT_DROP:
        add('count', '', f"{prev['count']} → {now['count']} 筆")
    enough = min(prev.get('count', 0), now['count']) >= 20
    old = {f['path']: f for f in prev.get('fields') or []}
    new = {f['path']: f for f in now['fields']}
    parent_of = lambda p: re.split(r'\[\]\.|\.', p, maxsplit=1)[0]   # noqa: E731
    for path, f in new.items():
        o = old.get(path)
        if o is None:
            # 新的物件只列父層；太少見的（個別幾筆才有）不列
            if parent_of(path) in old or parent_of(path) == path:
                if f['filled'] >= max(1, now['count'] * 0.01):
                    add('new', path, f"{f['filled']} 筆有值")
            continue
        gone = [t for t in o['types'] if t not in f['types']]
        come = [t for t in f['types'] if t not in o['types']]
        if gone and come:
            add('type', path, f"{'／'.join(o['types'])} → {'／'.join(f['types'])}")
        if f['values'] is not None and o.get('values'):
            fresh = [v for v in f['values'] if v not in o['values']]
            if fresh:
                add('value', path, '、'.join(fresh[:10]) + (f' 等 {len(fresh)} 個' if len(fresh) > 10 else ''))
        if partial or not enough:
            continue
        was, is_ = o['filled'] / max(1, o['n']), f['filled'] / max(1, f['n'])
        if o['filled'] >= 20 and was >= 0.2 and is_ < was * 0.5:
            add('emptied', path, f'有值 {was:.0%} → {is_:.0%}')
        elif f['null'] >= 10 and o['null'] / max(1, o['n']) < 0.01 and f['null'] / max(1, f['n']) >= 0.03:
            add('nulls', path, f"{f['null']} 筆是空的")
    for path, o in old.items():
        if path in new or (parent_of(path) != path and parent_of(path) not in new):
            continue
        # 本來就少見的欄位消失不算
        if enough and o['n'] >= max(20, prev['count'] * 0.2):
            add('missing', path, f"原本 {o['filled']} 筆有值")
    return out


@safe
def record(key: str, rows, mapper: Optional[Callable] = None, stamp: Optional[datetime] = None) -> None:
    """整批資料已經在手上時用。"""
    prof = Profile(key, mapper)
    for row in rows or []:
        prof.add(row)
    prof.finish(stamp)


def report() -> list:
    """後台用：每個來源 [{key, source, resource, at, count, version, urgent, changes: [{kind, label, field, detail, at, urgent}], unread}]，
    有要處理的排前面。"""
    out = []
    for d in get_db()[COLLECTION].find({}, {'fields': 0}):
        source, _, resource = d['_id'].partition(':')
        changes = [{**c, 'label': KINDS.get(c['kind'], c['kind']), 'urgent': c['kind'] in URGENT} for c in d.get('changes') or []]
        changes.sort(key=lambda c: (not c['urgent'], -c['at'].timestamp(), c['field']))
        out.append({'key': d['_id'], 'source': SOURCES.get(source, source), 'resource': resource, 'at': d.get('at'),
                    'count': d.get('count'), 'partial': bool(d.get('partial')), 'version': d.get('version'),
                    'urgent': sum(c['urgent'] for c in changes), 'changes': changes, 'unread': d.get('unread') or []})
    return sorted(out, key=lambda r: (-r['urgent'], -len(r['changes']), r['key']))
