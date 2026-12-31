"""對接來源檢查（src/source_watch.py）：每次同步記欄位概況，跟上一次比。"""
from datetime import datetime, timedelta

from src import source_watch as W
from src.mongo import get_db

NOW = datetime(2026, 12, 31)


def _rows(n=100, **kw):
    base = {'uuid': 'u', 'version': '4.10', 'amount': 5, 'kind': 'Hauling', 'old': 'x', 'num': 1,
            'faction': {'name': 'A', 'uuid': 'f'}, 'reps': [{'amount': 10, 'scope': 'Guild'}]}
    return [{**base, 'uuid': f'u{i}', **kw} for i in range(n)]


def _run(rows, stamp=NOW, mapper=None, key='wiki:missions', partial=False):
    p = W.Profile(key, mapper, partial)
    for r in rows:
        p.add(r)
    out = p.finish(stamp)
    return {(c['kind'], c['field']): c['detail'] for c in (out or {}).get('changes', [])}


def test_first_run_is_baseline_and_same_is_quiet(app):
    assert _run(_rows()) == {}
    assert _run(_rows(), NOW + timedelta(days=1)) == {}
    assert _run([]) == {} and get_db()['source_watch'].find_one({'_id': 'wiki:missions'})['count'] == 100, '空的一輪不當基準'


def test_detects_changes(app):
    _run(_rows())
    rows = _rows(70, version='5.0', extra={'a': 1}, num='1', kind='Mining')
    for i, r in enumerate(rows):
        del r['old']
        r['amount'] = 5 if i < 20 else ''
        r['reps'] = [{'amount': None if i % 5 == 0 else 10, 'scope': 'Guild', 'tier': 'T'}]
    got = _run(rows, NOW + timedelta(days=1))
    assert got == {
        ('version', ''): '4.10 → 5.0', ('count', ''): '100 → 70 筆', ('missing', 'old'): '原本 100 筆有值',
        ('new', 'extra'): '70 筆有值', ('new', 'reps[].tier'): '70 筆有值', ('type', 'num'): 'number → text',
        ('emptied', 'amount'): '有值 100% → 29%', ('nulls', 'reps[].amount'): '14 筆是空的', ('value', 'kind'): 'Mining'}
    # 看過的分類值不再算新的；變動留 30 天
    assert _run(_rows(70, version='5.0', extra={'a': 1}, num='1'), NOW + timedelta(days=2)).get(('value', 'kind')) is None
    r = W.report()[0]
    assert r['source'] == 'Star Citizen Wiki API' and r['resource'] == 'missions' and r['urgent'] >= 5 and r['changes'][0]['urgent']
    _run(_rows(70, version='5.0', extra={'a': 1}, num='1'), NOW + timedelta(days=40))
    assert all(c['at'] > NOW + timedelta(days=10) for c in W.report()[0]['changes'])


def test_partial_only_compares_fields(app):
    _run(_rows(100), key='wiki:missions/明細', partial=True)
    got = _run(_rows(30, amount=None), NOW + timedelta(days=1), key='wiki:missions/明細', partial=True)
    assert got == {}, '只抓一部分的不比筆數、比例'


def test_dynamic_map_is_collapsed(app):
    _run([{'tokens': {f'k{i}': 'v'}} for i in range(100)])
    doc = get_db()['source_watch'].find_one({'_id': 'wiki:missions'})
    assert [f['path'] for f in doc['fields']] == ['tokens'], '用 id 當 key 的對照表不逐一記'


def test_unread_fields(app):
    def mapper(doc):
        return {'a': doc.get('amount'), 'f': (doc.get('faction') or {}).get('name'), 'v': doc.get('empty'), 'raw': doc}
    _run(_rows(30, empty=None), mapper=mapper)
    assert {u['field'] for u in W.report()[0]['unread']} == {'uuid', 'kind', 'old', 'num', 'reps', 'faction.uuid'}
    # mapper 出錯：不影響、也不列
    _run(_rows(30), mapper=lambda d: 1 / 0, key='wiki:items')
    assert next(r for r in W.report() if r['resource'] == 'items')['unread'] == []


def test_deprecated_and_never_breaks_sync(app, monkeypatch):
    _run(_rows())
    W.note_deprecated('wiki:missions', {'game_version': 'Use version field instead.'})
    assert _run(_rows(), NOW + timedelta(days=1)) == {('deprecated', 'game_version'): 'Use version field instead.'}
    monkeypatch.setattr(W, 'compare', lambda *a, **k: 1 / 0)
    assert _run(_rows()) == {}


def test_api(client, auth_headers):
    assert client.get('/item/source-watch').status_code == 401
    W.record('uex:items', _rows(20), stamp=NOW)
    data = client.get('/item/source-watch', headers=auth_headers).get_json()['data']
    assert [(d['key'], d['source'], d['count']) for d in data] == [('uex:items', 'UEX API', 20)]


def test_sync_records_profile(monkeypatch, app):
    """UEX 同步跑完有記錄。"""
    import tasks.scdata_sync as T
    monkeypatch.setattr(T, 'uex_rows', lambda client, resource, params=None: [{'id': i, 'name': f'n{i}'} for i in range(30)])
    T._sync_uex_resource(None, 'terminals', 'run', NOW)
    assert get_db()['source_watch'].find_one({'_id': 'uex:terminals'})['count'] == 30
