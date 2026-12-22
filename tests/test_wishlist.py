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
