"""遊戲版本（src/game_version.py）：SC CargoDeck MCP 的 LIVE／PTU 版本號＋本站資料版本。"""
import json

import httpx
import pytest

from src import game_version as gv
from src.mongo import get_db


def _mcp_body(live='5.0.0', ptu=None):
    payload = {'service': 'SC CargoDeck', 'livePatch': live, 'ptuPatch': ptu, 'lastRefreshUtc': '2026-12-20T03:16:13Z'}
    return {'jsonrpc': '2.0', 'id': 1, 'result': {'content': [{'type': 'text', 'text': json.dumps(payload)}]}}


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_json_and_sse():
    seen = {}

    def handler(request):
        seen['body'] = json.loads(request.content)
        return httpx.Response(200, json=_mcp_body(ptu='5.1.0'))
    assert gv.fetch(_client(handler)) == {'live': '5.0.0', 'ptu': '5.1.0', 'live_full': '5.0.0', 'ptu_full': '5.1.0',
                                          'source_refreshed_at': '2026-12-20T03:16:13Z'}
    assert seen['body']['method'] == 'tools/call' and seen['body']['params']['name'] == 'get_cargodeck_status'

    def sse(request):
        return httpx.Response(200, headers={'content-type': 'text/event-stream'},
                              text='event: message\ndata: ' + json.dumps(_mcp_body()) + '\n\n')
    assert gv.fetch(_client(sse))['live'] == '5.0.0'


@pytest.mark.parametrize('response', [
    httpx.Response(500),
    httpx.Response(200, text='<html>'),
    httpx.Response(200, json={'jsonrpc': '2.0', 'id': 1, 'error': {'message': 'nope'}}),
    httpx.Response(200, json=_mcp_body(live=None)),
])
def test_fetch_errors(response):
    with pytest.raises(gv.GameVersionError):
        gv.fetch(_client(lambda request: response))


def test_save_and_status(client):
    db = get_db()
    db['vehicle_master'].insert_many([
        {'_id': 'a', 'is_current': True, 'game_version': '4.10.3-LIVE.13165946'},
        {'_id': 'b', 'is_current': True, 'game_version': '4.9.0-LIVE.12232306'},
        {'_id': 'c', 'is_current': False, 'game_version': '5.0.0-LIVE.1'},
    ])
    assert gv.save({'live': '5.0.0', 'ptu': None})['changed'] == ['live']
    first = db[gv.COLLECTION].find_one()['live_since']
    assert gv.save({'live': '5.0.0', 'ptu': '5.1.0'})['changed'] == ['ptu']
    assert db[gv.COLLECTION].find_one()['live_since'] == first, '版本沒變 since 不動'

    data = client.get('/item/game-version').get_json()['data']
    assert data['data'] == '4.10.3' and data['data_full'] == '4.10.3-LIVE.13165946'
    assert data['live'] == '5.0.0' and data['ptu'] == '5.1.0'
    assert data['data_outdated'] is True, '4.10.3 < 5.0.0'
    gv.save({'live': '4.10.3', 'ptu': None})
    data = client.get('/item/game-version').get_json()['data']
    assert data['data_outdated'] is False and data['ptu'] is None and data['ptu_since'] is None


def test_full_version_numbers(client):
    """上游給完整版號（含 -LIVE.<build>）時另外存一份，左上方膠囊顯示完整的；沒給 build 就跟短版號一樣。"""
    info = gv.parse_status(_mcp_body(live='5.0.0-LIVE.13480123', ptu='5.1.0-PTU.13500001'))
    assert (info['live'], info['live_full'], info['ptu'], info['ptu_full']) == (
        '5.0.0', '5.0.0-LIVE.13480123', '5.1.0', '5.1.0-PTU.13500001')
    gv.save(info)
    data = client.get('/item/game-version').get_json()['data']
    assert data['live'] == '5.0.0' and data['live_full'] == '5.0.0-LIVE.13480123' and data['ptu_full'] == '5.1.0-PTU.13500001'
    gv.save({'live': '5.0.1', 'ptu': None})
    data = client.get('/item/game-version').get_json()['data']
    assert data['live_full'] == '5.0.1' and data['ptu_full'] is None


def test_version_tuple():
    assert gv.version_tuple('4.10.3-LIVE.1') > gv.version_tuple('4.9.0') and gv.version_tuple('x') == ()


def test_data_version_cached_until_sync(client):
    """資料版本以物品／載具同步的 run_id 快取：主檔變了但沒有新同步就回舊值，同步後才重查。"""
    db = get_db()
    db['sync_jobs'].insert_many([{'_id': 'items', 'last_run_id': 'r1'}, {'_id': 'vehicles', 'last_run_id': 'r1'}])
    db['vehicle_master'].insert_one({'_id': 'a', 'is_current': True, 'game_version': '4.10.3-LIVE.1'})
    assert gv.data_version() == '4.10.3-LIVE.1'
    db['vehicle_master'].insert_one({'_id': 'b', 'is_current': True, 'game_version': '5.0.0-LIVE.2'})
    assert gv.data_version() == '4.10.3-LIVE.1', '同一輪同步內用快取'
    db['sync_jobs'].update_one({'_id': 'vehicles'}, {'$set': {'last_run_id': 'r2'}})
    assert gv.data_version() == '5.0.0-LIVE.2'
