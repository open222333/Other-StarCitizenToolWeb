"""雲端備份（src/cloud_backup.py、/data/cloud-backup*）：Google 的 HTTP 全部用假的。"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

from src import cloud_backup


class FakeRes:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.headers = headers or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class FakeGoogle:
    """記下每次呼叫；Drive 上的檔案存在 self.files。"""

    def __init__(self):
        self.calls = []
        self.files = [{'id': f'old{i}', 'name': f'sc-tool-members-2026010{i}-000000.json.gz',
                       'createdTime': f'2026-01-0{i}T00:00:00Z'} for i in range(1, 4)]
        self.uploaded = None
        self.trashed = []
        self.token_error = None

    def __call__(self, method, url, **kw):
        self.calls.append((method, url))
        if url == cloud_backup.TOKEN_URL:
            if self.token_error:
                return FakeRes(400, {'error': self.token_error})
            if kw['data']['grant_type'] == 'authorization_code':
                return FakeRes(200, {'access_token': 'at1', 'refresh_token': 'rt-secret-1234'})
            return FakeRes(200, {'access_token': 'at2'})
        if url == cloud_backup.USERINFO_URL:
            return FakeRes(200, {'email': 'me@example.com'})
        if url == cloud_backup.REVOKE_URL:
            return FakeRes(200)
        if method == 'POST' and url == f'{cloud_backup.DRIVE}/files':
            return FakeRes(200, {'id': 'folder1'})
        if method == 'GET' and url.startswith(f'{cloud_backup.DRIVE}/files/'):
            return FakeRes(200, {'id': 'folder1', 'trashed': False})
        if method == 'POST' and url == cloud_backup.UPLOAD:
            assert kw['json']['parents'] == ['folder1']
            return FakeRes(200, headers={'Location': 'https://upload.example/session'})
        if method == 'PUT' and url == 'https://upload.example/session':
            self.uploaded = kw['content']
            self.files.append({'id': 'new', 'name': 'sc-tool-members-new.json.gz', 'createdTime': '2026-12-31T00:00:00Z'})
            return FakeRes(200, {'id': 'new'})
        if method == 'GET' and url == f'{cloud_backup.DRIVE}/files':
            files = sorted(self.files, key=lambda f: f['createdTime'], reverse=True)
            return FakeRes(200, {'files': files})
        if method == 'PATCH':
            self.trashed.append(url.rsplit('/', 1)[-1])
            return FakeRes(200)
        raise AssertionError(f'沒預期的呼叫 {method} {url}')


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(cloud_backup, '_http', fake)
    return fake


def _connect(client, auth_headers):
    res = client.put('/data/cloud-backup', headers=auth_headers,
                     json={'client_id': 'abc.apps.googleusercontent.com', 'client_secret': 'GOCSPX-secret9876', 'keep': 2})
    assert res.status_code == 200, res.get_json()
    data = res.get_json()['data']
    assert data['masked_client_secret'] == '••••9876' and 'GOCSPX' not in json.dumps(data)
    assert data['redirect_uri'].endswith('/data/cloud-backup/google/callback')
    url = client.post('/data/cloud-backup/google/auth-url', headers=auth_headers).get_json()['data']['url']
    q = parse_qs(urlparse(url).query)
    assert q['scope'][0].startswith('https://www.googleapis.com/auth/drive.file') and q['access_type'] == ['offline']
    return q['state'][0]


def test_connect_run_prune_disconnect(client, auth_headers, google):
    state = _connect(client, auth_headers)
    # state 不對 → 導回後台、顯示錯誤，不存 token
    res = client.get('/data/cloud-backup/google/callback?code=c&state=wrong')
    assert res.status_code == 302 and 'cloud=error' in res.headers['Location']
    assert not cloud_backup.configured()
    # state 用過就作廢，要重新產生
    state = client.post('/data/cloud-backup/google/auth-url', headers=auth_headers).get_json()['data']['url']
    state = parse_qs(urlparse(state).query)['state'][0]
    res = client.get(f'/data/cloud-backup/google/callback?code=c&state={state}')
    assert res.status_code == 302 and res.headers['Location'].endswith('/admin/settings?tab=backup&cloud=ok')
    data = client.get('/data/cloud-backup', headers=auth_headers).get_json()['data']
    assert data['connected'] and data['email'] == 'me@example.com' and 'rt-secret' not in json.dumps(data)

    res = client.post('/data/cloud-backup/run', headers=auth_headers)
    assert res.status_code == 200, res.get_json()
    result = res.get_json()['data']['result']
    # 檔案是後台備份同格式（players＋player_data），可以直接還原
    from src import backup
    backup.load_file(google.uploaded)
    assert result['size'] == len(google.uploaded)
    # 保留 2 份：新的＋最新的舊檔，另外 2 份丟垃圾桶
    assert result['removed'] == 2 and set(google.trashed) == {'old1', 'old2'}
    hist = res.get_json()['data']['status']['history']
    assert hist[0]['ok'] and hist[0]['removed'] == 2

    res = client.delete('/data/cloud-backup/google', headers=auth_headers)
    assert res.get_json()['data']['connected'] is False
    assert (('POST', cloud_backup.REVOKE_URL) in google.calls)


def test_run_records_failure_and_schedule_skip(app, client, auth_headers, google):
    from tasks.scdata_sync import _run_job
    # 沒連結：排程略過（不算失敗）
    stats, errors, ok = _run_job('cloud_backup', 'r', None, {})
    assert ok is None and errors and '略過' in errors[0]

    state = _connect(client, auth_headers)
    client.get(f'/data/cloud-backup/google/callback?code=c&state={state}')
    google.token_error = 'invalid_grant'
    res = client.post('/data/cloud-backup/run', headers=auth_headers)
    assert res.status_code == 400 and '重新' in res.get_json()['message']
    assert res.get_json()['data']['history'][0]['ok'] is False
    stats, errors, ok = _run_job('cloud_backup', 'r', None, {})
    assert errors and errors[0].startswith('cloud_backup:')


def test_validation(client, auth_headers, google):
    res = client.put('/data/cloud-backup', headers=auth_headers, json={'keep': 0})
    assert res.status_code == 400
    res = client.put('/data/cloud-backup', headers=auth_headers, json={'client_id': 'not-a-client'})
    assert res.status_code == 400
    # 沒填用戶端就要授權網址 → 400
    assert client.post('/data/cloud-backup/google/auth-url', headers=auth_headers).status_code == 400
    # 使用者在 Google 按取消
    res = client.get('/data/cloud-backup/google/callback?error=access_denied&state=x')
    assert 'cloud=cancel' in res.headers['Location']
    with pytest.raises(cloud_backup.CloudBackupError):
        cloud_backup._check_redirect('http://evil.example/data/cloud-backup/google/callback')
