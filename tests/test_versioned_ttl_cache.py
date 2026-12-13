"""src/sync_version.py 的 VersionedTtlCache（物品、任務篩選選項與勢力列表的快取）。"""
from src import sync_version
from src.sync_version import VersionedTtlCache


def _counter():
    calls = []

    def loader():
        calls.append(1)
        return {'n': len(calls)}
    return calls, loader


def test_same_version_reuses_result():
    cache = VersionedTtlCache(60)
    calls, loader = _counter()
    assert cache.get(True, ('run1', 't1'), loader) == {'n': 1}
    assert cache.get(True, ('run1', 't1'), loader) == {'n': 1}
    assert len(calls) == 1


def test_version_change_recomputes():
    cache = VersionedTtlCache(60)
    calls, loader = _counter()
    cache.get(True, ('run1', 't1'), loader)
    assert cache.get(True, ('run2', 't1'), loader) == {'n': 2}
    assert cache.get(True, ('run2', 't2'), loader) == {'n': 3}


def test_params_are_cached_separately():
    cache = VersionedTtlCache(60)
    calls, loader = _counter()
    cache.get(True, ('run1', 't1'), loader)
    cache.get(False, ('run1', 't1'), loader)
    cache.get(True, ('run1', 't1'), loader)
    assert len(calls) == 2


def test_expires_after_ttl(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(sync_version.time, 'monotonic', lambda: now[0])
    cache = VersionedTtlCache(60)
    calls, loader = _counter()
    cache.get(True, ('run1', 't1'), loader)
    now[0] += 59
    cache.get(True, ('run1', 't1'), loader)
    assert len(calls) == 1
    now[0] += 2
    cache.get(True, ('run1', 't1'), loader)
    assert len(calls) == 2


def test_blank_version_is_not_cached():
    cache = VersionedTtlCache(60)
    calls, loader = _counter()
    cache.get(True, ('', ''), loader)
    cache.get(True, ('', ''), loader)
    assert len(calls) == 2


def test_returns_copy():
    cache = VersionedTtlCache(60)
    first = cache.get(True, ('run1', 't1'), lambda: {'a': 1})
    first['a'] = 99
    assert cache.get(True, ('run1', 't1'), lambda: {'a': 2}) == {'a': 1}
