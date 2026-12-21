"""多來源合併（src/source_merge.py）：依欄位群組的來源優先順序寫回主檔，補上 Wiki 缺少的物品。"""
from src import source_merge as sm
from src.mongo import get_db


def _seed_vehicles():
    db = get_db()
    db['vehicle_master'].insert_many([
        {'_id': 'v1', 'name': 'Avenger', 'is_current': True, 'msrp': 50, 'cargo_capacity_scu': None,
         'raw': {'msrp': 50, 'cargo_capacity': None, 'crew': {'max': 1}, 'mass_hull': 1000, 'size_class': 2}},
        {'_id': 'v2', 'name': 'Concept', 'is_current': True, 'msrp': None,
         'raw': {'msrp': None, 'crew': {}, 'size_class': 3}},
    ])
    db['rsi_ships'].insert_one({'_id': 'r1', 'vehicle_uuid': 'v1', 'msrp': 55, 'is_current': True})
    db['ship_sale_history'].insert_one({'_id': 'h2', 'vehicle_uuid': 'v2', 'msrp': 300})
    db['ship_loadout_master'].insert_one({'_id': 'v1', 'cargo': 8, 'crew': 1, 'mass': 1200, 'size': 2})
    db['uex_vehicles'].insert_one({'_id': 'u2', 'uuid': 'v2', 'scu': 32, 'crew': '1,4', 'mass': 5000})


def test_vehicle_msrp_prefers_rsi_and_fills_from_others(client, auth_headers):
    _seed_vehicles()
    sm.merge_vehicles()
    v1 = get_db()['vehicle_master'].find_one({'_id': 'v1'})
    v2 = get_db()['vehicle_master'].find_one({'_id': 'v2'})
    assert v1['msrp'] == 55 and v1['_merge']['fields']['msrp'] == 'rsi', 'RSI 優先'
    assert v1['_merge']['values']['msrp'] == {'rsi': 55, 'wiki': 50}
    assert v1['cargo_capacity_scu'] == 8 and v1['_merge']['fields']['cargo_capacity_scu'] == 'scunpacked', 'Wiki 空的往下找'
    assert v1['mass_hull'] == 1000, 'Wiki 有值就用 Wiki（預設順序 wiki 優先）'
    assert v2['msrp'] == 300 and v2['crew_max'] == 4 and v2['cargo_capacity_scu'] == 32

    # 後台改順序：wiki 優先 → msrp 變回 Wiki；重跑仍讀 raw，不會讀到上次合併後的值
    res = client.put('/item/source-priority/vehicle_msrp', json={'order': ['wiki', 'rsi', 'openhangar']},
                     headers=auth_headers)
    assert res.status_code == 200
    assert get_db()['vehicle_master'].find_one({'_id': 'v1'})['msrp'] == 50
    assert client.put('/item/source-priority/vehicle_msrp', json={'order': ['wiki']},
                      headers=auth_headers).status_code == 400
    assert client.put('/item/source-priority/nope', json={'order': []}, headers=auth_headers).status_code == 400

    groups = {g['key']: g for g in client.get('/item/source-priority', headers=auth_headers).get_json()['data']}
    assert [o['key'] for o in groups['vehicle_msrp']['order']] == ['wiki', 'rsi', 'openhangar']
    conf = client.get('/item/source-priority/vehicle_msrp/conflicts', headers=auth_headers).get_json()['data']
    assert conf['total'] == 1 and conf['rows'][0]['_id'] == 'v1' and conf['rows'][0]['used'] == 'wiki'


def test_items_fill_and_supplement():
    db = get_db()
    db['item_master'].insert_many([
        {'_id': 'i1', '_source': 'items', 'is_current': True, 'name': 'Wiki Gun', 'size': None,
         'raw': {'name': 'Wiki Gun', 'type': 'WeaponGun', 'size': None, 'manufacturer': {'code': 'KLWE'}}},
    ])
    db['ship_item_master'].insert_many([
        {'_id': 'i1', 'name': 'SC Gun', 'type': 'WeaponGun', 'size': 3, 'grade': 'B'},
        {'_id': 'i2', 'name': 'Missing Shield', 'class_name': 'SHLD_X', 'type': 'Shield', 'size': 2},
    ])
    db['uex_items'].insert_many([
        {'_id': 'x1', 'wiki_uuid': 'i3', 'name': 'UEX Only Helmet', 'size': 1, 'company_name': 'RSI'},
        {'_id': 'x2', 'wiki_uuid': 'i2', 'name': 'UEX Shield Name'},
    ])
    out = sm.merge_items()
    assert out['supplement_added'] == 2
    i1 = db['item_master'].find_one({'_id': 'i1'})
    assert i1['name'] == 'Wiki Gun' and i1['size'] == 3 and i1['grade'] == 'B', 'Wiki 的名稱優先，空欄位用 scunpacked 補'
    i2 = db['item_master'].find_one({'_id': 'i2'})
    assert i2['_source'] == 'scunpacked' and i2['is_current'] and i2['name'] == 'Missing Shield' and i2['type'] == 'Shield'
    assert i2['class_name'] == 'SHLD_X' and i2['name_lower'] == 'missing shield'
    i3 = db['item_master'].find_one({'_id': 'i3'})
    assert i3['_source'] == 'uex' and i3['name'] == 'UEX Only Helmet' and i3['manufacturer_name'] == 'RSI'

    # 來源不見了 → 補充物品下架；Wiki 物品不受影響
    db['ship_item_master'].delete_one({'_id': 'i2'})
    db['uex_items'].delete_one({'_id': 'x2'})
    assert sm.merge_items()['supplement_retired'] == 1
    assert db['item_master'].find_one({'_id': 'i2'})['is_current'] is False
    assert db['item_master'].find_one({'_id': 'i1'})['is_current'] is True


def test_wiki_scope_excludes_supplements():
    from src.scdata import WIKI_SCOPES
    db = get_db()
    db['item_master'].insert_many([{'_id': 'a', '_source': 'items', 'is_current': True},
                                   {'_id': 'b', '_source': 'scunpacked', 'is_current': True},
                                   {'_id': 'c', 'is_current': True}])
    assert {d['_id'] for d in db['item_master'].find(WIKI_SCOPES['items'])} == {'a', 'c'}


def test_supplement_items_get_name_zh_and_visibility(seed_translations):
    """補上的物品要寫 name_zh（中文搜尋比對這個欄位），也要套「玩家可見」的判斷（run() 統一處理）。"""
    db = get_db()
    seed_translations({'item_NameSHLD_X': ('Missing Shield', '補上的護盾')})
    db['ship_item_master'].insert_one({'_id': 'i2', 'name': 'Missing Shield', 'class_name': 'SHLD_X', 'type': 'Shield'})
    out = sm.run(['items'])
    doc = db['item_master'].find_one({'_id': 'i2'})
    assert doc['name_zh'] == '補上的護盾'
    assert 'visibility_updated' in out['items'] and doc.get('player_visible') is not None

    # 翻譯後來才有：下一次合併補上
    db['ship_item_master'].insert_one({'_id': 'i3', 'name': 'Later Cooler', 'class_name': 'COOL_Y', 'type': 'Cooler'})
    sm.run(['items'])
    assert db['item_master'].find_one({'_id': 'i3'}).get('name_zh') is None
    seed_translations({'item_NameCOOL_Y': ('Later Cooler', '之後才有的冷卻器')})
    sm.run(['items'])
    assert db['item_master'].find_one({'_id': 'i3'})['name_zh'] == '之後才有的冷卻器'


def test_conflicts_have_name_zh(client, auth_headers, seed_translations):
    _seed_vehicles()
    seed_translations({'vehicle_NameAvenger': ('Avenger', '復仇者')})
    get_db()['vehicle_master'].update_one({'_id': 'v1'}, {'$set': {'class_name': 'Avenger'}})
    sm.merge_vehicles()
    row = client.get('/item/source-priority/vehicle_msrp/conflicts', headers=auth_headers).get_json()['data']['rows'][0]
    assert row['name'] == 'Avenger' and row['name_zh']
