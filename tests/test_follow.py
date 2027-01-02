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


def test_mission_list_followed_only(client, app):
    """任務列表「只看關注」：只列自己關注的，可以跟其他條件一起用；沒登入時忽略。"""
    get_db()['mission_master'].insert_many([
        {'_id': f'm{i}', 'title': f'M{i}', 'title_lower': f'm{i}', 'is_current': True, 'reward_scope': s}
        for i, s in enumerate(('Hauling', 'Bounty', 'Bounty'))])
    alice, bob = _register(client, 'AlicePilot'), _register(client, 'BobHauler')
    for ref in ('m0', 'm1'):
        client.post('/player/follows', json={'kind': 'mission', 'ref_id': ref}, headers=alice)

    def ids(headers=None, **params):
        return [r['_id'] for r in client.get('/mission/', query_string=params, headers=headers).get_json()['data']]
    assert ids(alice, followed=1) == ['m0', 'm1'] and ids(alice) == ['m0', 'm1', 'm2']
    assert ids(alice, followed=1, reward_scope='Bounty') == ['m1']
    assert ids(bob, followed=1) == [], '還沒關注任何任務'
    assert ids(followed=1) == ['m0', 'm1', 'm2']


def test_blueprint_list_followed_only(client, app):
    get_db()['blueprint_master'].insert_many([{'_id': f'b{i}', 'name': f'B{i}', 'name_lower': f'b{i}', 'is_current': True} for i in range(3)])
    alice = _register(client, 'AlicePilot')
    client.post('/player/follows', json={'kind': 'blueprint', 'ref_id': 'b1'}, headers=alice)

    def ids(headers=None, **params):
        return {r['_id'] for r in client.get('/blueprint/master', query_string=params, headers=headers).get_json()['data']}
    assert ids(alice, followed=1) == {'b1'} and len(ids(followed=1)) == 3
    assert ids(alice, followed=1, has_missions=1) == set(), '兩個條件取交集'


def test_follow_other_kinds(client, app):
    """勢力、維克洛、礦物、商品都能關注；清單帶各自的列表欄位。"""
    db = get_db()
    db['faction_master'].insert_one({'_id': 'f1', 'name': 'Red Wind', 'name_lower': 'red wind', 'is_current': True, 'lawful': True})
    db['wikelo_trades'].insert_one({'_id': 'w1', 'title': 'Trade A', 'title_lower': 'trade a', 'is_current': True,
                                    'rewards': [{'name': 'Helmet'}], 'requirements': [{'name': 'Gold', 'min_scu': 1}]})
    db['mining_deposit_master'].insert_one({'_id': 'd1', 'deposit_name': 'Gold', 'deposit_name_lower': 'gold', 'is_current': True,
                                            'parts': [{'resource_key': 'Ore_Gold', 'resource_name': 'Gold (Ore)'}]})
    db['uex_commodities'].insert_many([
        {'_id': '5', 'id': 5, 'name': 'Gold', 'code': 'GOLD', 'kind': 'Metal'},
        {'_id': '6', 'id': 6, 'name': 'Gold (Ore)', 'code': 'GOLO', 'kind': 'Metal', 'is_raw': 1}])
    db['uex_commodities_prices'].insert_many([
        {'_id': 'a', 'id_commodity': 5, 'id_terminal': 1, 'price_buy': 0, 'price_sell': 700},
        {'_id': 'b', 'id_commodity': 5, 'id_terminal': 2, 'price_buy': 600, 'price_sell': 0}])
    db['uex_commodities_raw_prices'].insert_one({'_id': 'r', 'id_commodity': 6, 'id_terminal': 1, 'price_sell': 300})   # 原礦收購價
    alice, url = _register(client, 'AlicePilot'), '/player/follows'
    refs = {'faction': 'f1', 'wikelo': 'w1', 'mineral': 'Ore_Gold', 'commodity': '5'}
    for kind, ref in refs.items():
        assert client.post(url, json={'kind': kind, 'ref_id': ref}, headers=alice).status_code == 201, kind
        assert client.post(url, json={'kind': kind, 'ref_id': 'nope'}, headers=alice).status_code == 400, kind
    rows = {r['kind']: r for r in client.get(url, headers=alice).get_json()['data']}
    assert {k: r['name'] for k, r in rows.items()} == {
        'faction': 'Red Wind', 'wikelo': 'Trade A', 'mineral': 'Gold (Ore)', 'commodity': 'Gold'}
    assert not any(r['missing'] for r in rows.values())
    assert rows['faction']['data']['lawful'] is True and rows['wikelo']['data']['rewards'][0]['name'] == 'Helmet'
    assert rows['commodity']['data']['price'] == {'buy_min': 600, 'buy_count': 1, 'sell_max': 700, 'sell_count': 1}
    assert rows['mineral']['data']['price'] == {'buy_min': None, 'sell_max': 300} and rows['mineral']['data']['kind'] == 'Metal'
