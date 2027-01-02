"""願望清單（src/models/wishlist.py、app/player/wishlist_view.py）。"""
import pytest

from src.mongo import get_db


def _register(client, scid):
    client.post('/player/register', json={'nickname': scid, 'star_citizen_id': scid, 'password': 'pw-123456'})
    token = client.post('/player/login', json={'star_citizen_id': scid, 'password': 'pw-123456'}).get_json()['token']
    return {'Authorization': f'Bearer {token}'}


@pytest.fixture
def seeded(app):
    db = get_db()
    db['item_master'].insert_one({'_id': 'it-1', 'name': 'Laser Repeater', 'name_zh': '雷射連發砲', 'is_current': True})
    db['ship_item_master'].insert_one({'_id': 'sc-1', 'name': 'FR-66 Shield'})
    db['vehicle_master'].insert_one({'_id': 'v-1', 'name': 'Avenger Titan', 'class_name': 'AEGS_Avenger_Titan',
                                     'msrp': 55, 'is_current': True})
    db['uex_commodities'].insert_one({'_id': 7, 'id': 7, 'name': 'Quantainium'})
    db['uex_commodities_prices'].insert_many([{'_id': 'p1', 'id_commodity': 7, 'id_terminal': 1, 'price_buy': 100},
                                              {'_id': 'p2', 'id_commodity': 7, 'id_terminal': 2, 'price_buy': 80}])
    db['uex_items'].insert_one({'_id': 'u1', 'id': 501, 'wiki_uuid': 'it-1'})
    db['uex_items_prices'].insert_one({'_id': 'ip1', 'id_item': 501, 'id_terminal': 1, 'price_buy': 2000})


def test_wishlist_add_list_update_delete(client, seeded):
    alice = _register(client, 'AlicePilot')
    url = '/player/wishlist'
    assert client.get(url).status_code == 401
    assert client.post(url, json={'kind': 'item', 'ref_id': 'it-1', 'quantity': 3}, headers=alice).status_code == 201
    assert client.post(url, json={'kind': 'item', 'ref_id': 'sc-1'}, headers=alice).status_code == 201, '只在組件主檔的也收'
    assert client.post(url, json={'kind': 'vehicle', 'ref_id': 'v-1', 'quantity': 2}, headers=alice).status_code == 201
    assert client.post(url, json={'kind': 'commodity', 'ref_id': '7', 'quantity': 10}, headers=alice).status_code == 201
    # 重複、找不到、種類不對
    assert client.post(url, json={'kind': 'item', 'ref_id': 'it-1'}, headers=alice).status_code == 400
    assert client.post(url, json={'kind': 'item', 'ref_id': 'nope'}, headers=alice).status_code == 400
    assert client.post(url, json={'kind': 'bad', 'ref_id': 'it-1'}, headers=alice).status_code == 400

    body = client.get(url, headers=alice).get_json()
    rows = {r['ref_id']: r for r in body['data']}
    assert rows['it-1']['name_zh'] == '雷射連發砲' and rows['it-1']['price'] == {'buy_min': 2000, 'buy_count': 1}
    assert rows['it-1']['subtotal_auec'] == 6000
    assert rows['v-1']['usd'] == 55 and rows['v-1']['subtotal_usd'] == 110
    assert rows['7']['price'] == {'buy_min': 80, 'buy_count': 2} and rows['7']['subtotal_auec'] == 800
    assert rows['sc-1']['price'] is None
    assert body['totals'] == {'auec': 6800, 'auec_missing': 2, 'usd': 110, 'usd_missing': 0}

    keys = client.get(url, query_string={'keys': 1}, headers=alice).get_json()['data']
    assert {(k['kind'], k['ref_id']) for k in keys} == {('item', 'it-1'), ('item', 'sc-1'), ('vehicle', 'v-1'), ('commodity', '7')}

    eid = rows['it-1']['_id']
    res = client.put(f'{url}/{eid}', json={'quantity': 99999, 'note': '  給新船用  '}, headers=alice)
    assert res.get_json()['data'] == {'quantity': 9999, 'note': '給新船用'}
    assert client.put(f'{url}/{eid}', json={'note': 'x' * 201}, headers=alice).status_code == 400

    # 別人動不到
    bob = _register(client, 'BobHauler')
    assert client.put(f'{url}/{eid}', json={'quantity': 1}, headers=bob).status_code == 404
    assert client.delete(f'{url}/{eid}', headers=bob).status_code == 404
    assert client.get(url, headers=bob).get_json()['data'] == []

    assert client.delete(f'{url}/{eid}', headers=alice).status_code == 200
    assert len(client.get(url, headers=alice).get_json()['data']) == 3


def test_wishlist_purchase_registers_fleet_and_inventory(client, seeded):
    alice = _register(client, 'AlicePilot')
    url = '/player/wishlist'
    for body in ({'kind': 'vehicle', 'ref_id': 'v-1', 'quantity': 3, 'note': '生日禮物'},
                 {'kind': 'item', 'ref_id': 'it-1', 'quantity': 5}, {'kind': 'item', 'ref_id': 'sc-1'},
                 {'kind': 'commodity', 'ref_id': '7', 'quantity': 10}):
        assert client.post(url, json=body, headers=alice).status_code == 201
    rows = {r['ref_id']: r for r in client.get(url, headers=alice).get_json()['data']}
    assert rows['v-1']['register'] == 'fleet' and rows['it-1']['register'] == 'inventory'
    assert rows['sc-1']['register'] is None and rows['7']['register'] is None, '只在組件主檔的、商品沒有對應的登記'

    # 艦船：先買 2 艘（加標籤，備註沿用清單的）→ 新的一筆艦隊；清單剩 1
    vid = rows['v-1']['_id']
    assert client.post(f'{url}/{vid}/purchase', json={'quantity': 4}, headers=alice).status_code == 400
    r = client.post(f'{url}/{vid}/purchase', json={'quantity': 2, 'tags': ['遊戲幣']}, headers=alice).get_json()['data']
    assert r['registered'] == 'fleet' and r['fleet']['created'] and r['remaining'] == 1 and not r['removed']
    fleet = client.get('/player/fleet', headers=alice).get_json()['data']
    assert fleet[0]['quantity'] == 2 and fleet[0]['unit_tags'] == [['遊戲幣'], ['遊戲幣']] and fleet[0]['notes'] == '生日禮物'
    # 再買剩下的 1 艘（換標籤、自己寫備註）→ 加到同一筆；清單移出
    r = client.post(f'{url}/{vid}/purchase', json={'tags': ['現金', '戰鬥'], 'note': '第三艘'}, headers=alice).get_json()['data']
    assert r['fleet']['quantity'] == 3 and not r['fleet']['created'] and r['removed']
    fleet = client.get('/player/fleet', headers=alice).get_json()['data']
    assert fleet[0]['unit_tags'] == [['遊戲幣'], ['遊戲幣'], ['現金', '戰鬥']] and fleet[0]['notes'] == '生日禮物\n第三艘'

    # 物品：要地點；登記進個人倉庫
    iid = rows['it-1']['_id']
    res = client.post(f'{url}/{iid}/purchase', json={'quantity': 3}, headers=alice)
    assert res.status_code == 400 and '地點' in res.get_json()['message']
    r = client.post(f'{url}/{iid}/purchase', json={'quantity': 3, 'location': 'Area18'}, headers=alice).get_json()['data']
    assert r['registered'] == 'inventory' and r['inventory']['quantity'] == 3 and r['remaining'] == 2
    stock = client.get('/player/inventory', headers=alice).get_json()['data']
    assert [(s['item_id'], s['location'], s['quantity']) for s in stock] == [('it-1', 'Area18', 3)]
    # 不登記：只扣清單
    r = client.post(f'{url}/{iid}/purchase', json={'register': False}, headers=alice).get_json()['data']
    assert r['registered'] is None and r['removed']

    # 組件主檔才有的、商品：直接移出
    r = client.post(f"{url}/{rows['sc-1']['_id']}/purchase", json={'location': 'Area18'}, headers=alice).get_json()['data']
    assert r['registered'] is None and r['removed']
    r = client.post(f"{url}/{rows['7']['_id']}/purchase", json={'quantity': 4}, headers=alice).get_json()['data']
    assert r['registered'] is None and r['remaining'] == 6
    left = client.get(url, headers=alice).get_json()['data']
    assert [(x['ref_id'], x['quantity']) for x in left] == [('7', 6)]

    # 別人動不到
    bob = _register(client, 'BobHauler')
    assert client.post(f"{url}/{rows['7']['_id']}/purchase", json={}, headers=bob).status_code == 404


def test_wishlist_purchase_reserves_and_restores(client, seeded, monkeypatch):
    """「已購買」先扣清單再登記：連按兩次（數量已被扣）第二次擋下；登記失敗把數量還回去。"""
    from src.models import wishlist as W
    from src.models.fleet import Fleet
    alice = _register(client, 'AlicePilot')
    url = '/player/wishlist'
    assert client.post(url, json={'kind': 'vehicle', 'ref_id': 'v-1', 'quantity': 3}, headers=alice).status_code == 201
    row = client.get(url, headers=alice).get_json()['data'][0]
    # 模擬兩個請求同時讀到 quantity 3：第一個扣完後，第二個用舊的數量預留 → 對不上，擋下
    col = W._col()
    stale = dict(col.find_one({'kind': 'vehicle'}))
    assert client.post(f"{url}/{row['_id']}/purchase", json={'quantity': 1}, headers=alice).status_code == 200

    class StaleRead:
        def __getattr__(self, name):
            return getattr(col, name)

        def find_one(self, *a, **k):
            return dict(stale)
    monkeypatch.setattr(W, '_col', lambda: StaleRead())
    res = client.post(f"{url}/{row['_id']}/purchase", json={'quantity': 1}, headers=alice)
    monkeypatch.undo()
    assert res.status_code == 400 and '剛被改過' in res.get_json()['message']
    assert col.find_one({'kind': 'vehicle'})['quantity'] == 2, '擋下的那次不扣'

    # 登記失敗（例如艦隊數量上限）→ 數量還回去，不會憑空少掉
    def boom(*a, **k):
        raise ValueError('艦隊已經滿了')
    monkeypatch.setattr(Fleet, 'add_units_for_player', boom)
    res = client.post(f"{url}/{row['_id']}/purchase", json={'quantity': 2}, headers=alice)
    assert res.status_code == 400 and '滿了' in res.get_json()['message']
    assert col.find_one({'kind': 'vehicle'})['quantity'] == 2


def test_fleet_add_units_limits(app):
    from bson import ObjectId
    from src.models.fleet import MAX_QUANTITY, Fleet
    pid = str(ObjectId())
    Fleet.add_units_for_player(pid, 'v-1', 'Avenger', MAX_QUANTITY - 1)
    with pytest.raises(ValueError, match='已經有'):
        Fleet.add_units_for_player(pid, 'v-1', 'Avenger', 2)
    with pytest.raises(ValueError, match='標籤最多'):
        Fleet.add_units_for_player(pid, 'v-1', 'Avenger', 1, tags=['x' * 30])
    assert Fleet.add_units_for_player(pid, 'v-1', 'Avenger', 1)['quantity'] == MAX_QUANTITY


def test_lists_wishlisted_only(client, app):
    """物品、艦船列表「只看願望清單」（?wishlisted=1）；沒登入時忽略。只有收購價的商品，願望清單算沒有買價。"""
    db = get_db()
    db['item_master'].insert_many([{'_id': f'i{n}', 'name': f'Item {n}', 'name_lower': f'item {n}', 'is_current': True} for n in range(2)])
    db['vehicle_master'].insert_many([{'_id': f'v{n}', 'name': f'Ship {n}', 'name_lower': f'ship {n}', 'is_current': True} for n in range(2)])
    db['uex_commodities'].insert_one({'_id': '9', 'id': 9, 'name': 'Scrap'})
    db['uex_commodities_prices'].insert_one({'_id': 'p', 'id_commodity': 9, 'id_terminal': 1, 'price_buy': 0, 'price_sell': 50})
    alice = _register(client, 'AlicePilot')
    for kind, ref in (('item', 'i1'), ('vehicle', 'v0'), ('commodity', '9')):
        assert client.post('/player/wishlist', json={'kind': kind, 'ref_id': ref}, headers=alice).status_code == 201

    def ids(path, headers=None, **params):
        return {r['_id'] for r in client.get(path, query_string={'wishlisted': 1, **params}, headers=headers).get_json()['data']}
    assert ids('/item/', alice) == {'i1'} and ids('/item/') == {'i0', 'i1'}
    assert ids('/item/vehicles', alice) == {'v0'} and ids('/item/vehicles') >= {'v0', 'v1'}
    assert ids('/item/vehicles', alice, acquire='buy') == set(), '跟其他條件取交集'
    rows = {r['ref_id']: r for r in client.get('/player/wishlist', headers=alice).get_json()['data']}
    assert rows['9']['price'] is None
