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


def _loadout_ship(_id, name, cls, mfr='ANVL', mfr_name='Anvil Aerospace', **kw):
    return {'_id': _id, 'name': name, 'class_name': cls, 'manufacturer': mfr, 'manufacturer_name': mfr_name,
            'is_current': True, 'is_spaceship': True, 'cargo': 12, 'crew': 2, 'mass': 9000, 'size': 3,
            'career': 'Combat', 'role': 'Medical', **kw}


def test_strip_manufacturer():
    assert sm.strip_manufacturer('Anvil HM6 Auxilia', 'ANVL', 'Anvil Aerospace') == 'HM6 Auxilia'
    assert sm.strip_manufacturer('MISC Raptor', 'MISC', 'Musashi Industrial & Starflight Concern') == 'Raptor'
    assert sm.strip_manufacturer('Greycat MFC', 'GRIN', 'Greycat Industrial') == 'MFC'
    assert sm.strip_manufacturer('Pelican', 'MISC', 'Musashi') == 'Pelican', '只有一個字不動'
    assert sm.strip_manufacturer('Valkyrie Liberator', 'ANVL', 'Anvil Aerospace') == 'Valkyrie Liberator', '開頭不是廠商不動'


def test_supplement_vehicles_from_scunpacked():
    """Wiki 還沒收錄的新船先用解包資料補上：去掉廠商的名稱、數值從解包帶入、不重複、Boarded／同名 Wiki 的不補。"""
    db = get_db()
    db['vehicle_master'].insert_many([
        {'_id': 'w1', 'name': 'Cutlass Black', 'class_name': 'DRAK_Cutlass', 'is_current': True, 'game_version': '4.10.3-LIVE.1',
         'raw': {'crew': {}}},
    ])
    db['ship_loadout_master'].insert_many([
        _loadout_ship('n1', 'Anvil HM6 Auxilia', 'ANVL_HM6_Auxilia'),
        _loadout_ship('n1b', 'Anvil HM6 Auxilia', 'ANVL_HM6_Auxilia_Boarded'),          # 登船版：不補
        _loadout_ship('n2', 'MISC Raptor', 'MISC_Raptor_PU_AI', mfr='MISC'),              # NPC 版：不補
        _loadout_ship('n3', 'Drake Cutlass Black', 'DRAK_Cutlass_Test', mfr='DRAK', mfr_name='Drake Interplanetary'),  # 與 Wiki 同名
        _loadout_ship('w1', 'Drake Cutlass Black', 'DRAK_Cutlass', mfr='DRAK'),           # Wiki 已有同 uuid
    ])
    res = sm.merge_vehicles()
    assert res['supplement_added'] == 1
    col = db['vehicle_master']
    v = col.find_one({'_id': 'n1'})
    assert v['name'] == 'HM6 Auxilia' and v['game_name'] == 'Anvil HM6 Auxilia' and v['_source'] == 'scunpacked'
    assert v['cargo_capacity_scu'] == 12 and v['crew_max'] == 2 and v['size_class'] == 3 and v['game_version'] is None
    assert v['manufacturer_code'] == 'ANVL' and v['role'] == 'Medical' and v['is_current'] is True
    assert sm.merge_vehicles()['supplement_added'] == 0 and col.count_documents({'_source': 'scunpacked'}) == 1, '重跑不重複'
    # 解包資料拿掉 → 下架；再出現 → 恢復
    db['ship_loadout_master'].update_one({'_id': 'n1'}, {'$set': {'is_current': False}})
    assert sm.merge_vehicles()['supplement_retired'] == 1 and col.find_one({'_id': 'n1'})['is_current'] is False
    db['ship_loadout_master'].update_one({'_id': 'n1'}, {'$set': {'is_current': True}})
    assert sm.merge_vehicles()['supplement_revived'] == 1 and col.find_one({'_id': 'n1'})['is_current'] is True


def test_supplement_vehicle_taken_over_by_wiki():
    """Wiki 收錄後：同 uuid → Wiki 同步整筆覆蓋；不同 uuid（class_name 相同）→ 補充船下架、艦隊登記與願望清單轉過去。"""
    from bson import ObjectId
    db = get_db()
    col = db['vehicle_master']
    db['ship_loadout_master'].insert_many([_loadout_ship('n1', 'Anvil HM6 Auxilia', 'ANVL_HM6_Auxilia'),
                                           _loadout_ship('n2', 'MISC Raptor', 'MISC_Raptor', mfr='MISC')])
    sm.merge_vehicles()
    p1, p2 = ObjectId(), ObjectId()
    db['fleet'].insert_many([{'player_id': p1, 'vehicle_uuid': 'n2', 'name': 'Raptor', 'quantity': 1, 'deleted_at': None},
                             {'player_id': p2, 'vehicle_uuid': 'n2', 'name': 'Raptor', 'quantity': 1, 'deleted_at': None},
                             {'player_id': p2, 'vehicle_uuid': 'wiki-raptor', 'name': 'Raptor', 'quantity': 1, 'deleted_at': None}])
    db['wishlist'].insert_one({'player_id': p1, 'kind': 'vehicle', 'ref_id': 'n2', 'quantity': 1})
    # 同 uuid：模擬 Wiki 同步寫入（_source 變 vehicles）→ 不再算補充
    col.update_one({'_id': 'n1'}, {'$set': {'_source': 'vehicles', 'name': 'HM6 Auxilia', 'game_version': '5.0.0'}})
    # 不同 uuid、class_name 相同
    col.insert_one({'_id': 'wiki-raptor', 'name': 'Raptor', 'class_name': 'MISC_Raptor', 'is_current': True,
                    '_source': 'vehicles', 'raw': {'crew': {}}})
    res = sm.merge_vehicles()
    assert res['supplement_retired'] == 1 and col.find_one({'_id': 'n2'})['is_current'] is False
    assert col.find_one({'_id': 'n1'})['_source'] == 'vehicles' and col.count_documents({'_source': 'scunpacked', 'is_current': True}) == 0
    assert db['fleet'].find_one({'player_id': p1})['vehicle_uuid'] == 'wiki-raptor', '登記轉到 Wiki 那筆'
    assert db['fleet'].count_documents({'player_id': p2, 'vehicle_uuid': 'n2'}) == 1, '已經有 Wiki 那筆的玩家不動'
    assert db['wishlist'].find_one({'player_id': p1})['ref_id'] == 'wiki-raptor'
    assert res['refs_moved'] == 2
    # 兩筆都有的玩家：補充那筆記 superseded_by，艦隊列表標「舊版資料」；只有一筆的不標
    from src.models.fleet import Fleet
    assert col.find_one({'_id': 'n2'})['superseded_by'] == 'wiki-raptor'
    rows = {r['vehicle_uuid']: r for r in Fleet.find_for_player(str(p2))}
    assert rows['n2']['superseded_by'] == 'wiki-raptor' and rows['wiki-raptor']['superseded_by'] is None
    assert all(r['superseded_by'] is None for r in Fleet.find_for_player(str(p1)))


def test_supplement_vehicle_taken_over_by_name():
    """Wiki 用不同 uuid、不同 class_name 收錄，但名稱只對得到一艘 → 也算同一艘（登記轉過去）；同名多艘不猜。"""
    from bson import ObjectId
    db = get_db()
    col = db['vehicle_master']
    db['ship_loadout_master'].insert_many([_loadout_ship('n2', 'MISC Raptor', 'MISC_Raptor_Pre', mfr='MISC'),
                                           _loadout_ship('n3', 'MISC Hull X', 'MISC_HullX_Pre', mfr='MISC')])
    sm.merge_vehicles()
    p1 = ObjectId()
    db['fleet'].insert_many([{'player_id': p1, 'vehicle_uuid': 'n2', 'name': 'Raptor', 'quantity': 1, 'deleted_at': None},
                             {'player_id': p1, 'vehicle_uuid': 'n3', 'name': 'Hull X', 'quantity': 1, 'deleted_at': None}])
    col.insert_many([
        {'_id': 'wiki-raptor', 'name': 'Raptor', 'class_name': 'MISC_Raptor', 'is_current': True, '_source': 'vehicles',
         'raw': {'crew': {}}},
        {'_id': 'wx1', 'name': 'Hull X', 'class_name': 'MISC_HullX_A', 'is_current': True, '_source': 'vehicles', 'raw': {'crew': {}}},
        {'_id': 'wx2', 'name': 'Hull X', 'class_name': 'MISC_HullX_B', 'is_current': True, '_source': 'vehicles', 'raw': {'crew': {}}},
    ])
    sm.merge_vehicles()
    assert col.find_one({'_id': 'n2'})['superseded_by'] == 'wiki-raptor'
    assert db['fleet'].find_one({'vehicle_uuid': 'wiki-raptor'}) is not None, '名稱唯一 → 登記轉過去'
    assert col.find_one({'_id': 'n3'}).get('superseded_by') is None, '同名兩艘不猜'
    assert db['fleet'].find_one({'vehicle_uuid': 'n3'}) is not None


def test_wiki_vehicle_sync_keeps_supplements():
    from src.scdata import WIKI_SCOPES
    db = get_db()
    db['vehicle_master'].insert_many([{'_id': 's', '_source': 'scunpacked', 'is_current': True},
                                      {'_id': 'w', 'is_current': True}, {'_id': 'w2', '_source': 'vehicles', 'is_current': True}])
    assert {d['_id'] for d in db['vehicle_master'].find(WIKI_SCOPES['vehicles'])} == {'w', 'w2'}, 'Wiki 下架只看自己的'


def test_supplement_fps_items():
    """個人裝備（fps-items.json）也當解包來源：Wiki 沒有的補進物品主檔、有的只當欄位來源。"""
    db = get_db()
    db['item_master'].insert_one({'_id': 'i1', 'name': 'Arclight', 'is_current': True, '_source': 'items',
                                  'raw': {'name': 'Arclight', 'size': 1}})
    db['fps_item_master'].insert_many([
        {'_id': 'i1', 'name': 'Arclight', 'type': 'WeaponPersonal', 'size': 1, 'grade': 'A', 'is_current': True},
        {'_id': 'n1', 'name': 'Prism Rifle', 'class_name': 'NEW_Prism', 'type': 'WeaponPersonal', 'size': 3,
         'grade': 'B', 'manufacturer': 'NEW', 'manufacturer_name': 'New Corp', 'is_current': True},
        {'_id': 'n2', 'name': 'Gone', 'is_current': False},
    ])
    res = sm.merge_items()
    assert res['supplement_added'] == 1
    n1 = db['item_master'].find_one({'_id': 'n1'})
    assert n1['_source'] == 'scunpacked' and n1['class_name'] == 'NEW_Prism' and n1['type'] == 'WeaponPersonal'
    assert n1['grade'] == 'B' and n1['manufacturer_name'] == 'New Corp'
    assert db['item_master'].find_one({'_id': 'n2'}) is None, '已下架的不補'
    assert db['item_master'].find_one({'_id': 'i1'})['type'] == 'WeaponPersonal', 'Wiki 沒有的欄位由解包補'


def test_supplement_blueprints():
    """Wiki 還沒收錄的藍圖先用解包（blueprint_quality_master）補：產出物品、材料、製作時間；Wiki 收錄後不再算補充；不見了下架。"""
    db = get_db()
    db['blueprint_master'].insert_one({'_id': 'bp-w', 'name': 'Old', 'is_current': True, '_source': 'blueprints'})
    db['blueprint_quality_master'].insert_many([
        {'_id': 'bp-w', 'output_name': 'Old', 'is_current': True, 'slots': []},
        {'_id': 'bp-n', 'key': 'BP_CRAFT_NEW', 'output_name': 'Prism Rifle', 'output_uuid': 'n1', 'output_class': 'NEW_Prism',
         'output_type': 'WeaponPersonal', 'output_sub_type': 'Rifle', 'output_grade': 2, 'available_by_default': False,
         'craft_time_seconds': 3725, 'is_current': True,
         'slots': [{'name': 'Barrel', 'options': [{'kind': 'resource', 'uuid': 'r-iron', 'name': 'Iron', 'quantity_scu': 0.5}]},
                   {'name': 'Stock', 'options': [{'kind': 'item', 'uuid': 'i-part', 'name': 'Part', 'quantity': 2}]}]},
        {'_id': 'bp-p', 'output_name': '<= PLACEHOLDER =>', 'is_current': True, 'slots': []},
    ])
    res = sm.run(['blueprints'])['blueprints']
    assert res['supplement_added'] == 1
    bp = db['blueprint_master'].find_one({'_id': 'bp-n'})
    assert bp['_source'] == 'scunpacked' and bp['name'] == 'Prism Rifle' and bp['output_item_uuid'] == 'n1'
    assert bp['craft_time_label'] == '1 小時 2 分' and bp['ingredient_count'] == 2 and bp['is_available_by_default'] is False
    assert bp['ingredients'][0] == {'name': 'Iron', 'kind': 'resource', 'item_uuid': None, 'resource_type_uuid': 'r-iron',
                                    'quantity': None, 'quantity_scu': 0.5, 'slot': 'Barrel'}
    assert bp['ingredients'][1]['item_uuid'] == 'i-part' and bp['game_version'] is None
    assert 'player_visible' in bp, '補完套用玩家可見'
    assert sm.run(['blueprints'])['blueprints']['supplement_added'] == 0, '重跑不重複'
    # Wiki 收錄同一個 uuid → 不再算補充；解包拿掉 → 補充的下架
    db['blueprint_master'].update_one({'_id': 'bp-n'}, {'$set': {'_source': 'blueprints'}})
    db['blueprint_quality_master'].update_one({'_id': 'bp-n'}, {'$set': {'is_current': False}})
    assert sm.run(['blueprints'])['blueprints']['supplement_retired'] == 0
    assert db['blueprint_master'].find_one({'_id': 'bp-n'})['is_current'] is True, 'Wiki 的不動'
    from src.scdata import WIKI_SCOPES
    db['blueprint_master'].insert_one({'_id': 'bp-s', '_source': 'scunpacked', 'is_current': True})
    assert 'bp-s' not in {d['_id'] for d in db['blueprint_master'].find(WIKI_SCOPES['blueprints'])}
    assert sm.run(['blueprints'])['blueprints']['supplement_retired'] == 1


def test_supplement_blueprint_usable_in_api(client):
    """補上的藍圖（沒有 raw、web_url、解鎖任務、拆解回收）：列表、搜尋、依材料找、明細都不出錯。"""
    db = get_db()
    db['blueprint_quality_master'].insert_one({
        '_id': 'bp-n', 'key': 'BP_CRAFT_NEW', 'output_name': 'Prism Rifle', 'output_uuid': 'n1', 'craft_time_seconds': 60,
        'is_current': True, 'slots': [{'name': 'Barrel', 'options': [{'kind': 'resource', 'uuid': 'r-iron', 'name': 'Iron',
                                                                       'quantity_scu': 0.5}]}]})
    sm.run(['blueprints'])
    rows = client.get('/blueprint/master?q=Prism').get_json()['data']
    assert [r['_id'] for r in rows] == ['bp-n']
    assert client.get('/blueprint/master/search?q=Prism').status_code == 200
    assert client.get('/blueprint/master/by-material?material=Iron').status_code == 200
    assert client.get('/blueprint/master/dismantle-materials').status_code == 200
    assert client.get('/blueprint/master/bp-n').get_json()['data']['ingredients'][0]['name'] == 'Iron'
    assert [b['_id'] for b in client.get('/blueprint/master/for-item/n1').get_json()['data']] == ['bp-n']
    assert client.get('/blueprint/master/bp-n/quality').status_code == 200


def test_supplement_blueprint_dismantle_returns(client):
    """補充藍圖的拆解回收用解包的實際數量（原料 SCU、物品個數）；已經補過的下次合併也會補上。"""
    from src.scdata import map_blueprint_quality
    db = get_db()
    q = map_blueprint_quality({
        'UUID': 'bp-n', 'Key': 'BP_NEW', 'Output': {'UUID': 'n1', 'Name': 'Prism Rifle'}, 'Tiers': [{'CraftTimeSeconds': 60}],
        'Dismantle': {'Efficiency': 0.5, 'Returns': [
            {'Kind': 'resource', 'UUID': 'r-ag', 'Name': 'Agricium', 'QuantityScu': 0.18},
            {'Kind': 'item', 'UUID': 'i-ha', 'Name': 'Hadanite', 'Quantity': 3}]}})
    db['blueprint_quality_master'].insert_one({**q, 'is_current': True})
    db['blueprint_master'].insert_one({'_id': 'bp-n', '_source': 'scunpacked', 'is_current': True, 'dismantle_returns': []})
    sm.run(['blueprints'])
    rets = client.get('/blueprint/master/bp-n').get_json()['data']['dismantle_returns']
    assert [(r['name'], r['quantity_scu'], r['quantity']) for r in rets] == [('Agricium', 0.18, None), ('Hadanite', None, 3)]
    assert rets[0]['resource_type_uuid'] == 'r-ag' and rets[1]['item_uuid'] == 'i-ha'
    assert {'Agricium', 'Hadanite'} <= set(client.get('/blueprint/master/dismantle-materials').get_json()['data'])
    assert map_blueprint_quality({'UUID': 'x', 'Dismantle': []})['dismantle_returns'] == []
