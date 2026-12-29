"""自己解包的資料（src/scdump.py）：解包助手上傳 zip → 當成解包資料來源 'self'，同步讀伺服器上的檔案。"""
import io
import json
import zipfile

import httpx
import pytest

from src import scdump
from src import scunpacked_source as S
from src.mongo import get_db

SHIPS = [{'ClassName': 'AEGS_Avenger'}]


@pytest.fixture(autouse=True)
def dump_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('SCDUMP_DIR', str(tmp_path / 'scdump'))
    return tmp_path / 'scdump'


def _zip(files: dict) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, body in files.items():
            zf.writestr(name, body if isinstance(body, (str, bytes)) else json.dumps(body))
    buf.seek(0)
    return buf


def _key(client, auth_headers, scopes=('scdump:write',)):
    r = client.post('/data/api-keys', json={'name': '解包助手', 'scopes': list(scopes)}, headers=auth_headers)
    return r.get_json()['data']['key']


def _upload(client, key, files, sync='0'):
    return client.post('/item/scdump/upload', headers={'X-API-Key': key},
                       data={'file': (_zip(files), 'sc-dump.zip'), 'sync': sync}, content_type='multipart/form-data')


def _offline_client():
    return httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(404)))


def test_upload_saves_needed_files_only(client, auth_headers, dump_dir):
    key = _key(client, auth_headers)
    r = _upload(client, key, {
        '_version.json': {'version': '5.0.1', 'branch': 'sc-alpha-5.0.1', 'change': '123'},
        'ships.json': SHIPS,
        'resources\\resources.json': [{'a': 1}],      # Windows 的反斜線路徑
        'items/foo.json': {'x': 1},                    # 用不到的檔案略過
        '../evil.json': [1],                           # 不安全的路徑略過
    })
    body = r.get_json()
    assert r.status_code == 200 and body['success'], body
    data = body['data']
    assert data['version'] == '5.0.1' and data['patch'] == '5.0' and data['branch'] == 'sc-alpha-5.0.1'
    assert [f['path'] for f in data['files']] == ['resources/resources.json', 'ships.json']
    assert data['skipped'] == 2 and 'labels.json' in data['missing'] and 'ships.json' not in data['missing']
    assert data['uploaded_by'] == 'api:解包助手'
    assert json.loads((dump_dir / 'current' / 'ships.json').read_text()) == SHIPS
    assert not (dump_dir / 'evil.json').exists() and not (dump_dir / 'current' / 'items').exists()
    assert sorted(p.name for p in dump_dir.iterdir()) == ['current'], '暫存檔都清掉'
    # 後台看得到
    got = client.get('/item/scdump', headers=auth_headers).get_json()['data']
    assert got['uploaded'] and got['version'] == '5.0.1' and 'ship-items.json' in got['needed']
    assert got['sync_jobs'][0] == 'translations' and 'loadout' in got['sync_jobs']

    # 再上傳一份：整批換掉
    r = _upload(client, key, {'_version.json': {'version': '5.0.2'}, 'labels.json': {'a': 'b'}})
    assert r.status_code == 200
    assert not (dump_dir / 'current' / 'ships.json').exists() and (dump_dir / 'current' / 'labels.json').exists()
    assert [f['path'] for f in scdump.status()['files']] == ['labels.json']


def test_upload_rejects_bad_requests(client, auth_headers, dump_dir):
    assert client.post('/item/scdump/upload').status_code == 401
    news_key = _key(client, auth_headers, scopes=('news:write',))
    assert _upload(client, news_key, {'_version.json': {'version': '5.0'}, 'ships.json': SHIPS}).status_code == 403
    assert client.post('/item/scdump/upload', headers=auth_headers).status_code == 401, '後台 JWT 不能上傳'
    key = _key(client, auth_headers)
    r = _upload(client, key, {'ships.json': SHIPS})
    assert r.status_code == 400 and '_version.json' in r.get_json()['message']
    r = _upload(client, key, {'_version.json': {'version': 'abc'}, 'ships.json': SHIPS})
    assert r.status_code == 400 and '遊戲版本' in r.get_json()['message']
    r = _upload(client, key, {'_version.json': {'version': '5.0'}, 'other.json': [1]})
    assert r.status_code == 400 and '沒有同步會用到的檔案' in r.get_json()['message']
    r = client.post('/item/scdump/upload', headers={'X-API-Key': key},
                    data={'file': (io.BytesIO(b'not a zip'), 'x.zip')}, content_type='multipart/form-data')
    assert r.status_code == 400 and 'zip' in r.get_json()['message']
    assert not scdump.status()['uploaded'], '失敗不留紀錄'
    assert not (dump_dir / 'current').exists()


def test_upload_failure_keeps_previous(client, auth_headers, dump_dir, monkeypatch):
    key = _key(client, auth_headers)
    assert _upload(client, key, {'_version.json': {'version': '5.0'}, 'ships.json': SHIPS}).status_code == 200
    monkeypatch.setattr(scdump, 'MAX_EXTRACT_BYTES', 10)
    r = _upload(client, key, {'_version.json': {'version': '5.1'}, 'ships.json': SHIPS * 10})
    assert r.status_code == 400 and '太大' in r.get_json()['message']
    assert scdump.status()['version'] == '5.0' and (dump_dir / 'current' / 'ships.json').exists()
    assert sorted(p.name for p in dump_dir.iterdir()) == ['current']


def test_upload_with_sync_dispatches_jobs(client, auth_headers, monkeypatch):
    calls = []
    import tasks.scdata_sync as T
    monkeypatch.setattr(T, 'dispatch_jobs', lambda keys, by=None: (calls.append((keys, by)) or (keys[:2], keys[2:])))
    key = _key(client, auth_headers)
    body = _upload(client, key, {'_version.json': {'version': '5.0'}, 'ships.json': SHIPS}, sync='1').get_json()
    assert calls == [(scdump.sync_jobs(), 'api:解包助手')]
    assert body['dispatched'] == ['translations', 'items']


def test_self_mirror_chosen_and_read_from_disk(client, auth_headers, monkeypatch):
    from src import scdata, scdata_cache
    get_db().item_master.insert_one({'_id': 'i1', 'name': 'X', 'is_current': True, 'game_version': '4.10.3-LIVE.1'})
    offline = _offline_client()
    assert S.choose(offline, force=True)['key'] == 'official', '還沒上傳：不會選到'
    me = next(m for m in S.last_choice()['mirrors'] if m['key'] == 'self')
    assert me['error'] == '還沒上傳'

    key = _key(client, auth_headers)
    _upload(client, key, {'_version.json': {'version': '5.0.1', 'generated_at': '2026-12-26T01:00:00Z'},
                          'ships.json': SHIPS, 'labels.json': {'k': 'v'}})
    # 上傳後不用等快取過期就換成自己的
    choice = S.choose(offline)
    assert choice['key'] == 'self' and choice['patch'] == '5.0' and choice['base'] == S.LOCAL_BASE
    assert S.scunpacked_newer_than_wiki()

    stores = []
    real_store = scdata_cache.store
    monkeypatch.setattr(scdata_cache, 'store', lambda *a, **k: stores.append(a[0]) or real_store(*a, **k))
    assert list(scdata.fetch_scunpacked_rows(offline, 'ships.json')) == SHIPS
    assert scdata.fetch_scunpacked_rows(offline, 'labels.json', expect=dict) == {'k': 'v'}
    assert list(scdata.fetch_scunpacked_rows(offline, 'ships.json')) == SHIPS
    assert stores == ['local://scdump/ships.json', 'local://scdump/labels.json'], '檔案沒變就用資料庫快取'


def test_self_missing_file_falls_back_to_official(client, auth_headers):
    from src import scdata
    key = _key(client, auth_headers)
    _upload(client, key, {'_version.json': {'version': '5.0'}, 'ships.json': SHIPS})
    asked = []

    def handler(req):
        asked.append(str(req.url))
        if str(req.url).endswith('/starmap.json'):
            return httpx.Response(200, json=[{'official': True}])
        return httpx.Response(404)
    c = httpx.Client(transport=httpx.MockTransport(handler))
    assert S.choose(c, force=True)['key'] == 'self'
    assert list(scdata.fetch_scunpacked_rows(c, 'starmap.json')) == [{'official': True}]
    assert asked[-1] == f"{S.MIRRORS['official']['base']}/starmap.json"


def test_same_patch_prefers_self(client, auth_headers):
    get_db().item_master.insert_one({'_id': 'i1', 'name': 'X', 'is_current': True, 'game_version': '5.0.0-LIVE.1'})
    key = _key(client, auth_headers)
    _upload(client, key, {'_version.json': {'version': '5.0.1'}, 'ships.json': SHIPS})
    assert S.choose(_offline_client(), force=True)['key'] == 'self', '一樣新時用自己解包的'


def test_delete_and_helper(client, auth_headers, dump_dir):
    assert client.delete('/item/scdump', headers=auth_headers).status_code == 404
    key = _key(client, auth_headers)
    _upload(client, key, {'_version.json': {'version': '5.0'}, 'ships.json': SHIPS})
    r = client.delete('/item/scdump', headers=auth_headers)
    assert r.status_code == 200 and not r.get_json()['data']['uploaded'] and not (dump_dir / 'current').exists()

    r = client.get('/item/scdump/helper?server=https://sc.example.com', headers=auth_headers)
    assert r.status_code == 200 and 'sc-dump.ps1' in r.headers['Content-Disposition']
    raw = r.get_data()
    assert raw.startswith(b'\xef\xbb\xbf'), 'Windows PowerShell 5.1 要 BOM 才讀得懂中文'
    text = raw.decode('utf-8-sig')
    assert "$ServerUrl = 'https://sc.example.com'" in text and '__' not in text.split('param(')[1].split('\n')[0]
    assert "'ship-items.json'" in text and "'resources/resources.json'" in text and '\r\n' in text
    assert client.get("/item/scdump/helper?server=https://x.com/';calc", headers=auth_headers).status_code == 400
    assert client.get('/item/scdump/helper').status_code == 401


def test_upload_rejects_huge_version_file(client, auth_headers):
    """_version.json 只有幾行：太大的當格式不對，不整份解壓進記憶體。"""
    key = _key(client, auth_headers)
    huge = {'version': '5.0.1', 'pad': 'x' * (scdump.VERSION_MAX_BYTES + 10)}
    r = _upload(client, key, {'_version.json': huge, 'ships.json': SHIPS})
    assert r.status_code == 400 and '太大' in r.get_json()['message']
