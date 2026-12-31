"""關注任務、藍圖（src/models/follow.py、app/player/follow_view.py）。"""
from src.mongo import get_db
from tests.test_wishlist import _register


def test_follow_missions_and_blueprints(client, app):
    db = get_db()
    db['mission_master'].insert_many([
        {'_id': 'm1', 'title': 'Bounty', 'title_zh': '懸賞', 'is_current': True, 'reward_min': 100, 'blueprint_uuids': ['b1'],
         'blueprint_pools': [{'items': [{'blueprint_uuid': 'b1'}]}], 'raw': {'x': 1}},
        {'_id': 'm2', 'title': 'Hidden', 'is_current': True, 'player_visible': False}])
    db['blueprint_master'].insert_one({'_id': 'b1', 'name': 'Rifle BP', 'name_zh': '步槍藍圖', 'is_current': True})
    alice, url = _register(client, 'AlicePilot'), '/player/follows'
    assert client.get(url).status_code == 401

    def add(kind, ref, headers=alice):
        return client.post(url, json={'kind': kind, 'ref_id': ref}, headers=headers).status_code
    assert (add('mission', 'm1'), add('blueprint', 'b1')) == (201, 201)
    assert add('mission', 'm1') == 400, '重複'
    assert add('mission', 'm2') == 400, '玩家頁面不顯示的不能關注'
    assert (add('mission', 'nope'), add('item', 'b1')) == (400, 400)

    rows = {r['ref_id']: r for r in client.get(url, headers=alice).get_json()['data']}
    assert rows['m1']['name_zh'] == '懸賞' and rows['m1']['data']['reward_min'] == 100 and 'raw' not in rows['m1']['data']
    assert rows['m1']['data']['blueprint_pools'][0]['items'][0]['name_zh'] == '步槍藍圖'
    assert rows['b1']['name_zh'] == '步槍藍圖' and rows['b1']['data']['mission_count'] == 1
    keys = client.get(f'{url}?keys=1', headers=alice).get_json()['data']
    assert {(k['kind'], k['ref_id']) for k in keys} == {('mission', 'm1'), ('blueprint', 'b1')}

    # 關注後才下架／改成不顯示：只留名稱
    db['mission_master'].update_one({'_id': 'm1'}, {'$set': {'is_current': False}})
    db['blueprint_master'].update_one({'_id': 'b1'}, {'$set': {'player_visible': False}})
    assert [(r['name'], r['missing'], r['data']) for r in client.get(url, headers=alice).get_json()['data']] == [
        ('Rifle BP', True, None), ('Bounty', True, None)]

    bob = _register(client, 'BobHauler')
    eid = rows['m1']['_id']
    assert client.delete(f'{url}/{eid}', headers=bob).status_code == 404 and client.get(url, headers=bob).get_json()['data'] == []
    assert client.delete(f'{url}/{eid}', headers=alice).status_code == 200
