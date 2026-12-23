"""軟體下載（src/models/software.py、/links/software*、/player/software*）。"""
import io

import pytest

from src.models import software


@pytest.fixture(autouse=True)
def soft_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('SOFTWARE_DIR', str(tmp_path / 'software'))
    return tmp_path / 'software'


def _create(client, auth_headers, **kw):
    res = client.post('/links/software', headers=auth_headers, json={'name': '公會助手', 'description': '說明', **kw})
    assert res.status_code == 201
    return res.get_json()['id']


def test_upload_list_download(client, auth_headers, soft_dir):
    sid = _create(client, auth_headers)
    res = client.post(f'/links/software/{sid}/releases', headers=auth_headers, content_type='multipart/form-data',
                      data={'platform': 'windows', 'version': '1.2.0', 'notes': '修正',
                            'file': (io.BytesIO(b'MZ' + b'x' * 2048), 'setup v1.2.exe')})
    assert res.status_code == 201, res.get_json()
    rid = res.get_json()['id']
    # iOS：外部網址
    res = client.post(f'/links/software/{sid}/releases', headers=auth_headers, content_type='multipart/form-data',
                      data={'platform': 'ios', 'version': '1.2.0', 'url': 'https://apps.apple.com/app/id1'})
    ios_id = res.get_json()['id']
    rows = client.get('/player/software').get_json()['data']
    assert len(rows) == 1 and {r['platform'] for r in rows[0]['releases']} == {'windows', 'ios'}
    win = next(r for r in rows[0]['releases'] if r['platform'] == 'windows')
    assert win['file']['name'] == 'setup v1.2.exe' and win['file']['size'] == 2050 and 'created_by' not in win
    assert len(list(soft_dir.iterdir())) == 1

    res = client.get(f'/player/software/download/{rid}')
    assert res.status_code == 200 and res.data.startswith(b'MZ')
    assert 'attachment' in res.headers['Content-Disposition'] and res.headers['X-Content-Type-Options'] == 'nosniff'
    res = client.get(f'/player/software/download/{rid}', headers={'X-Software-Accel': '1'})
    assert res.headers['X-Accel-Redirect'].startswith('/_software/') and not res.data
    res = client.get(f'/player/software/download/{ios_id}')
    assert res.status_code == 302 and res.headers['Location'] == 'https://apps.apple.com/app/id1'
    assert client.get('/player/software').get_json()['data'][0]['releases'][1]['downloads'] in (1, 2)

    # 玩家頁不顯示、刪除版本後下載不到
    client.put(f'/links/software/{sid}', headers=auth_headers, json={'player_visible': False})
    assert client.get('/player/software').get_json()['data'] == []
    assert client.get(f'/player/software/download/{rid}').status_code == 404
    client.put(f'/links/software/{sid}', headers=auth_headers, json={'player_visible': True})
    assert client.delete(f'/links/software/{sid}/releases/{rid}', headers=auth_headers).status_code == 200
    assert client.get(f'/player/software/download/{rid}').status_code == 404
    assert len(list(soft_dir.iterdir())) == 1, '軟刪除：檔案留著'


def test_release_validation(client, auth_headers, monkeypatch):
    sid = _create(client, auth_headers)
    url = f'/links/software/{sid}/releases'
    bad = [({'platform': 'mac', 'version': '1', 'url': 'https://x.test'}, '平台'),
           ({'platform': 'android', 'version': '', 'url': 'https://x.test'}, '版本'),
           ({'platform': 'android', 'version': '1'}, '擇一'),
           ({'platform': 'android', 'version': '1', 'url': 'javascript:alert(1)'}, 'http'),
           ({'platform': 'android', 'version': '1', 'file': (io.BytesIO(b'<html>'), 'x.html')}, '不支援')]
    for data, msg in bad:
        res = client.post(url, headers=auth_headers, content_type='multipart/form-data', data=data)
        assert res.status_code == 400 and msg in res.get_json()['message'], (data, res.get_json())
    monkeypatch.setattr(software, 'MAX_BYTES', 1000)
    res = client.post(url, headers=auth_headers, content_type='multipart/form-data',
                      data={'platform': 'android', 'version': '1', 'file': (io.BytesIO(b'x' * 1500), 'a.apk')})
    assert res.status_code in (400, 413)
    assert client.post('/links/software/507f1f77bcf86cd799439011/releases', headers=auth_headers,
                       content_type='multipart/form-data',
                       data={'platform': 'android', 'version': '1', 'url': 'https://x.test'}).status_code == 404


def test_upload_larger_than_global_limit(client, auth_headers, app):
    """全站 16 MB 上限之外，這支可以收到 SOFTWARE_MAX_MB（單一請求放寬）。"""
    sid = _create(client, auth_headers)
    app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024
    big = io.BytesIO(b'0' * (2 * 1024 * 1024))
    assert client.post('/links/', headers=auth_headers, data=b'x' * (2 * 1024 * 1024),
                       content_type='application/json').status_code == 413, '其他端點照全站上限'
    res = client.post(f'/links/software/{sid}/releases', headers=auth_headers, content_type='multipart/form-data',
                      data={'platform': 'android', 'version': '2', 'file': (big, 'big.apk')})
    assert res.status_code == 201, res.status_code
