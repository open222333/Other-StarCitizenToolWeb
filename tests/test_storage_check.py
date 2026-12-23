"""src/storage_check.py：要寫檔的資料夾寫不寫得進去。"""
import os

import pytest

from src import storage_check


def test_check_ok_and_creates_dir(tmp_path):
    d = tmp_path / 'software'
    assert storage_check.check(d) == '' and d.is_dir()
    assert list(d.iterdir()) == [], '暫存檔要刪掉'


@pytest.mark.skipif(os.name != 'posix' or os.geteuid() == 0, reason='root 不受權限限制')
def test_check_not_writable(tmp_path):
    d = tmp_path / 'software'
    d.mkdir()
    d.chmod(0o555)
    try:
        err = storage_check.check(d)
        assert '無法寫入' in err and 'chown -R 1001:1001 data/software' in err
    finally:
        d.chmod(0o755)


def test_admin_shows_problems(client, auth_headers, monkeypatch):
    monkeypatch.setattr(storage_check, 'check', lambda p: f'資料夾 {p} 無法寫入')
    body = client.get('/links/software', headers=auth_headers).get_json()
    assert '無法寫入' in body['storage_error']
    jobs = {j['key']: j for j in client.get('/item/sync-jobs', headers=auth_headers).get_json()['data']['jobs']}
    assert jobs['ship_images']['setup_missing']['label'] == '無法寫入'
    assert jobs['cloud_backup']['setup_missing']['label'] == '未連結'
    assert jobs['items']['setup_missing'] is None


def test_check_is_cached(tmp_path, monkeypatch):
    """結果留 CACHE_SECONDS 秒：排程頁輪詢不用每次都寫檔。"""
    calls = []
    real = storage_check._check
    monkeypatch.setattr(storage_check, '_check', lambda p: calls.append(p) or real(p))
    d = tmp_path / 'x'
    assert storage_check.check(d) == '' and storage_check.check(d) == ''
    assert len(calls) == 1
