"""遊戲資料「玩家頁面顯示」：自動判斷、手動設定（同步不會蓋掉）、玩家端過濾、後台 API。"""
import pytest

from src.models import visibility as V
from src.mongo import get_db


@pytest.mark.parametrize('name, hidden', [
    ('Laser Cannon S1', False), ('Asteroid (C-Type)', False), ("Grey's Shiv", False),
    ('Tempest Rifle', False), ('Testudo Armor', False), ('Devastator Shotgun', False),
    ('<= PLACEHOLDER =>', True), ('PLACEHOLDER', True), ('[PH] Bounty Hunt', True),
    ('PH - Cargo Run', True), ('WIP\xa0Refinery_0001', True), ('Item TBD', True),
    ('Pyro4 Outpost Col Mcr Test Indy 001', True), ('DO NOT USE Helmet', True),
    ('@item_Name_Foo', True), ('ActorLootbox_Prelude_Vanduul', True), ('', True), (None, True),
])
def test_unfinished_reason(name, hidden):
    assert (V.unfinished_reason(name) is not None) is hidden


def test_auto_reason_uses_codes_and_flags():
    assert V.auto_reason('mining_deposits', {'deposit_name': 'Shale Deposit', 'key': 'MineableRock_test_Gold'})
    assert V.auto_reason('mining_deposits', {'deposit_name': 'Shale Deposit', 'key': 'MineableRock_Shale'}) is None
    assert V.auto_reason('vehicles', {'name': 'RSI Meteor', 'class_name': 'RSI_Meteor_TEMP_LaserRepeater'})
    assert V.auto_reason('missions', {'title': 'Bounty', 'work_in_progress': True}) is None, '開發中照樣顯示（標籤）'
    # 物品：遠景低模、主力艦武器（S7 以上的 WeaponGun）
    low = {'name': 'M9A Cannon', 'class_name': 'BEHR_LaserCannon_S7_LowPoly', 'type': 'WeaponGun', 'size': 7}
    assert V.auto_reason('items', low) == '遠景低模（BEHR_LaserCannon_S7_LowPoly）'
    assert V.auto_reason('items', {**low, 'class_name': 'BEHR_LaserCannon_S7'}) == '主力艦武器（S7）'
    assert V.auto_reason('items', {**low, 'class_name': 'BEHR_LaserCannon_S6', 'size': 6}) is None
    assert V.auto_reason('items', {**low, 'class_name': 'KLWE_Shield_S7', 'type': 'Shield'}) is None
    # 未發佈（released=false／not_for_release）照樣顯示（玩家頁標「未發佈」）；佔位標題照樣擋
    assert V.auto_reason('missions', {'title': 'Bounty', 'released': False, 'not_for_release': True}) is None
    assert V.auto_reason('missions', {'title': '<= UNINITIALIZED =>', 'not_for_release': True}) == '佔位文字'


def _seed_blueprints():
    get_db()['blueprint_master'].insert_many([
        {'_id': 'bp-ok', 'name': 'Laser Cannon S1', 'name_lower': 'laser cannon s1', 'is_current': True},
        {'_id': 'bp-ph', 'name': '<= PLACEHOLDER =>', 'name_lower': '<= placeholder =>', 'is_current': True},
        {'_id': 'bp-test', 'name': 'Medical Pen', 'name_lower': 'medical pen', 'key': 'BP_Test_Pen',
         'is_current': True},
    ])


def test_apply_and_override_survive_resync(app):
    _seed_blueprints()
    assert V.apply('blueprints') == 3
    col = get_db()['blueprint_master']
    assert col.find_one({'_id': 'bp-ph'})['player_visible'] is False
    assert col.find_one({'_id': 'bp-ph'})['player_hidden_reason'] == '佔位文字'
    assert col.find_one({'_id': 'bp-ok'})['player_visible'] is True

    state = V.set_override('blueprints', 'bp-test', True, 'admin')
    assert state['player_visible'] is True and state['player_visible_auto'] is False
    V.set_override('blueprints', 'bp-ok', False, 'admin')
    # 模擬重新同步：mapper 用 $set 寫回整份（沒有顯示欄位），再整理一次
    col.update_one({'_id': 'bp-ok'}, {'$set': {'name': 'Laser Cannon S1', 'is_current': True}})
    assert V.apply('blueprints') == 0
    assert col.find_one({'_id': 'bp-test'})['player_visible'] is True
    assert col.find_one({'_id': 'bp-ok'})['player_visible'] is False
    # 主檔整個重建，手動設定還在
    col.delete_many({})
    _seed_blueprints()
    V.apply('blueprints')
    assert col.find_one({'_id': 'bp-test'})['player_visible'] is True

    assert V.set_override('blueprints', 'bp-test', None)['player_visible'] is False, '回到自動'
    assert V.set_override('blueprints', 'nope', True) is None
    with pytest.raises(ValueError):
        V.set_override('blueprints', 'bp-ok', 'yes')
    with pytest.raises(ValueError):
        V.set_override('nope', 'bp-ok', True)


def test_apply_items_uses_all_rule_fields(app):
    """走 apply() 實際路徑（只讀 projection 裡的欄位）：物品的每條自動規則都要生效。"""
    col = get_db()['item_master']
    col.delete_many({})
    col.insert_many([
        {'_id': 'ok', 'name': 'M7A Cannon', 'class_name': 'BEHR_LaserCannon_S6', 'type': 'WeaponGun', 'size': 6},
        {'_id': 'cap', 'name': 'M9A Cannon', 'class_name': 'BEHR_LaserCannon_S7', 'type': 'WeaponGun', 'size': 7},
        {'_id': 'low', 'name': 'M9A Cannon', 'class_name': 'BEHR_LaserCannon_S7_LowPoly', 'type': 'Cooler', 'size': 1},
        {'_id': 'tank', 'name': 'Fuel Tank', 'class_name': 'TANK_S1', 'type': 'FuelTank', 'size': 1},
    ])
    assert V.apply('items') == 4
    reasons = {r['_id']: (r['player_visible'], r.get('player_hidden_reason')) for r in col.find()}
    assert reasons == {
        'ok': (True, None),
        'cap': (False, '主力艦武器（S7）'),
        'low': (False, '遠景低模（BEHR_LaserCannon_S7_LowPoly）'),
        'tank': (False, '船體內建零件（FuelTank）'),
    }
    # 手動改回顯示再取消，回到自動判斷（set_override 也只讀 projection 的欄位）
    V.set_override('items', 'cap', True, 'admin')
    assert V.set_override('items', 'cap', None)['player_visible'] is False


@pytest.fixture
def player_headers(client):
    client.post('/player/register', json={'nickname': 'Pilot', 'star_citizen_id': 'Pilot',
                                          'password': 'pw-123456'})
    login = client.post('/player/login', json={'star_citizen_id': 'Pilot', 'password': 'pw-123456'})
    return {'Authorization': f"Bearer {login.get_json()['token']}"}


def test_player_sees_only_visible_blueprints(client, auth_headers, player_headers):
    _seed_blueprints()
    V.apply('blueprints')
    ids = lambda body: sorted(r['_id'] for r in body['data'])
    assert ids(client.get('/blueprint/master', headers=player_headers).get_json()) == ['bp-ok']
    assert ids(client.get('/blueprint/master', headers=auth_headers).get_json()) == ['bp-ok', 'bp-ph', 'bp-test']
    assert ids(client.get('/blueprint/master?player_visible=0', headers=auth_headers).get_json()) == ['bp-ph', 'bp-test']
    assert ids(client.get('/blueprint/master?player_visible=0', headers=player_headers).get_json()) == ['bp-ok'], \
        '玩家不能用篩選參數看到不顯示的'
    assert ids(client.get('/blueprint/master/search?q=medical', headers=player_headers).get_json()) == []
    assert ids(client.get('/blueprint/master/search?q=medical', headers=auth_headers).get_json()) == ['bp-test']
    row = client.get('/blueprint/master?q=placeholder', headers=auth_headers).get_json()['data'][0]
    assert row['player_visible'] is False and row['player_hidden_reason'] == '佔位文字'


def test_missions_hidden_for_players(client, auth_headers, player_headers):
    get_db()['mission_master'].insert_many([
        {'_id': 'm-1', 'title': 'Bounty', 'title_lower': 'bounty', 'is_current': True, 'blueprint_uuids': ['bp-1']},
        {'_id': 'm-2', 'title': '<= PLACEHOLDER =>', 'title_lower': 'cargo', 'is_current': True,
         'blueprint_uuids': ['bp-1']},
    ])
    V.apply('missions')
    assert [m['_id'] for m in client.get('/mission/for-blueprint/bp-1', headers=player_headers)
            .get_json()['data']] == ['m-1']
    assert len(client.get('/mission/for-blueprint/bp-1', headers=auth_headers).get_json()['data']) == 2
    assert client.get('/mission/', headers=player_headers).get_json()['total'] == 1
    from src.models.mission import Mission
    assert Mission.counts_for_blueprints(['bp-1'], visible_only=True) == {'bp-1': 1}


def test_mining_hides_deposits_and_minerals(client, auth_headers, player_headers):
    get_db()['mining_deposit_master'].insert_many([
        {'_id': 'd-1', 'deposit_name': 'Shale Deposit', 'deposit_name_lower': 'shale deposit', 'key': 'Rock_Shale',
         'is_current': True, 'parts': [{'resource_key': 'gold', 'resource_name': 'Gold'},
                                       {'resource_key': 'ph', 'resource_name': '<= PLACEHOLDER =>'}]},
        {'_id': 'd-2', 'deposit_name': 'Shale Deposit', 'deposit_name_lower': 'shale deposit',
         'key': 'MineableRock_test_Gold', 'is_current': True, 'parts': [{'resource_key': 'gold'}]},
    ])
    get_db()['mining_location_master'].insert_one(
        {'_id': 'l-1', 'location_name': 'Aberdeen', 'location_name_lower': 'aberdeen', 'is_current': True,
         'groups': [{'group_name': 'A', 'deposits': [{'resource_uuid': 'd-1'}, {'resource_uuid': 'd-2'}]},
                    {'group_name': 'B', 'deposits': [{'resource_uuid': 'd-2'}]}]})
    V.apply_for_job('mining')
    deps = client.get('/mining/deposits', headers=player_headers).get_json()['data']
    assert [d['_id'] for d in deps] == ['d-1'] and [p['resource_key'] for p in deps[0]['parts']] == ['gold']
    assert len(client.get('/mining/deposits', headers=auth_headers).get_json()['data']) == 2
    loc = client.get('/mining/locations', headers=player_headers).get_json()['data'][0]
    assert [g['group_name'] for g in loc['groups']] == ['A'] and len(loc['groups'][0]['deposits']) == 1

    # 礦物手動設定
    res = client.put('/item/visibility/minerals/gold', json={'player_visible': False}, headers=auth_headers)
    assert res.status_code == 200 and res.get_json()['data']['player_visible'] is False
    assert client.get('/mining/deposits', headers=player_headers).get_json()['data'][0]['parts'] == []
    states = client.get('/item/visibility/minerals', headers=auth_headers).get_json()['data']
    assert states['gold']['player_visible_override'] is False and states['ph']['player_visible'] is False


def test_visibility_api(client, auth_headers, player_headers):
    _seed_blueprints()
    V.apply('blueprints')
    url = '/item/visibility/blueprints/bp-ph'
    assert client.put(url, json={'player_visible': True}, headers=player_headers).status_code in (401, 403)
    res = client.put(url, json={'player_visible': True}, headers=auth_headers)
    assert res.status_code == 200 and res.get_json()['data']['player_visible_override'] is True
    assert 'bp-ph' in [r['_id'] for r in client.get('/blueprint/master', headers=player_headers).get_json()['data']]
    assert client.put(url, json={'player_visible': None}, headers=auth_headers).get_json()['data']['player_visible'] is False
    assert client.put(url, json={}, headers=auth_headers).status_code == 400
    assert client.put('/item/visibility/nope/x', json={'player_visible': True}, headers=auth_headers).status_code == 400
    assert client.put('/item/visibility/blueprints/nope', json={'player_visible': True},
                      headers=auth_headers).status_code == 404


def test_sync_job_applies_visibility(app, monkeypatch):
    import tasks.scdata_sync as sync_mod
    rows = [{'UUID': 's-1', 'Name': 'Lorville', 'Type': {'Name': 'City'}, 'Amenities': []},
            {'UUID': 's-2', 'Name': 'WIP Refinery_0001', 'Type': {'Name': 'Outpost'}, 'Amenities': []}]
    positions = {'entities': [{'uuid': 's-1', 'system': 'stanton', 'qt_valid': True, 'x': 1, 'y': 2, 'z': 3}],
                 'connections': []}
    monkeypatch.setattr(sync_mod, 'fetch_scunpacked_rows',
                        lambda client, path, expect=list: positions if path == 'starmap_positions.json' else rows)
    assert sync_mod._do_sync(jobs=['locations'])['ok'] is True
    col = get_db()['starmap_master']
    assert col.find_one({'_id': 's-1'})['player_visible'] is True
    assert col.find_one({'_id': 's-2'})['player_visible'] is False


def test_items_pdc_ship_only_and_interior(app):
    """同名重複：點防禦版、船專用版（有一般版才藏）、船上內裝。"""
    db = get_db()
    db['vehicle_master'].insert_many([{'_id': 'v-idris', 'name': 'Idris-M', 'class_name': 'AEGS_Idris_M'},
                                      {'_id': 'v-pol', 'name': 'Polaris', 'class_name': 'RSI_Polaris'}])
    col = db['item_master']
    col.delete_many({})
    col.insert_many([
        {'_id': 'cf227', 'name': 'CF-227 Badger Repeater', 'class_name': 'KLWE_LaserRepeater_S2', 'type': 'WeaponGun', 'size': 2},
        {'_id': 'cf227pdc', 'name': 'CF-227 Badger Repeater', 'class_name': 'KLWE_LaserRepeater_PDC_S2', 'type': 'WeaponGun', 'size': 2},
        {'_id': 'cf557', 'name': 'CF-557 Galdereen Repeater', 'class_name': 'KLWE_LaserRepeater_S5', 'type': 'WeaponGun', 'size': 5,
         'tags': []},
        {'_id': 'cf557i', 'name': 'CF-557 Galdereen Repeater', 'class_name': 'KLWE_LaserRepeater_S5_Idris_M', 'type': 'WeaponGun',
         'size': 5, 'tags': ['AEGS_Idris_M_PU']},
        # 只有船專用版、沒有一般版 → 不藏
        {'_id': 'only', 'name': 'Polaris Special Cannon', 'class_name': 'XXXX_Cannon_S4_Polaris', 'type': 'WeaponGun', 'size': 4},
        {'_id': 'seat', 'name': 'Seat', 'class_name': 'Seat_Pilot_AEGS', 'type': 'Seat'},
        {'_id': 'scr', 'name': 'TRGT. STATUS', 'class_name': 'Display_Target', 'type': 'Display'},
        {'_id': 'ps', 'name': 'Personal Storage', 'class_name': 'Storage_Box', 'type': 'Misc'},
        {'_id': 'misc', 'name': 'Gold Pen', 'class_name': 'Misc_Pen', 'type': 'Misc'},
    ])
    V.apply('items')
    r = {d['_id']: (d['player_visible'], d.get('player_hidden_reason')) for d in col.find()}
    assert r['cf227'] == (True, None) and r['cf557'] == (True, None)
    assert r['cf227pdc'] == (False, '點防禦砲塔（KLWE_LaserRepeater_PDC_S2）')
    assert r['cf557i'] == (False, 'Idris-M 專用（KLWE_LaserRepeater_S5_Idris_M）')
    assert r['only'] == (True, None), '同名沒有一般版就不藏'
    assert r['seat'] == (False, '船上內裝（Seat）') and r['scr'] == (False, '船上內裝（Display）')
    assert r['ps'] == (False, '船上內裝（Personal Storage）') and r['misc'] == (True, None)
    # 手動改回顯示優先；取消後回到自動判斷（set_override 也要看得到同名的一般版）
    assert V.set_override('items', 'cf557i', True, 'admin')['player_visible'] is True
    assert V.set_override('items', 'cf557i', None)['player_hidden_reason'] == 'Idris-M 專用（KLWE_LaserRepeater_S5_Idris_M）'


def test_item_list_same_name_and_report(app):
    from src.models.item import ItemMaster
    from src import item_same_name_report as rep
    col = get_db()['item_master']
    col.delete_many({})
    col.insert_many([
        {'_id': 'a', 'name': 'CF-227 Badger Repeater', 'name_lower': 'cf-227 badger repeater', 'class_name': 'KLWE_LaserRepeater_S2',
         'type': 'WeaponGun', 'size': 2, 'is_current': True},
        {'_id': 'b', 'name': 'CF-227 Badger Repeater', 'name_lower': 'cf-227 badger repeater', 'class_name': 'KLWE_LaserRepeater_S2_Danger',
         'type': 'WeaponGun', 'size': 2, 'is_current': True},
        {'_id': 'c', 'name': 'Other', 'name_lower': 'other', 'class_name': 'X_Other', 'type': 'Misc', 'is_current': True,
         'player_visible': False},
        {'_id': 'd', 'name': 'Other', 'name_lower': 'other', 'class_name': 'X_Other2', 'type': 'Misc', 'is_current': True},
    ])
    rows, _ = ItemMaster.list_all(visible_only=True)
    same = {r['_id']: r['same_name'] for r in rows}
    assert same == {'a': 2, 'b': 2, 'd': 1}, '玩家端只算看得到的'
    rows, _ = ItemMaster.list_all()
    assert {r['_id']: r['same_name'] for r in rows}['d'] == 2, '後台不篩時算全部'
    r = rep.report()
    assert r['groups'] == 1 and r['extra'] == 1 and r['top'][0] == ('CF-227 Badger Repeater', 2)


def test_factions_and_commodities_visibility(client, auth_headers, player_headers):
    """勢力、商品也可以設「玩家頁面不顯示」：玩家的勢力列表／明細／聲望、貨物選單、可購買商品都不列。"""
    db = get_db()
    db['faction_master'].insert_many([
        {'_id': 'f1', 'name': 'Crusader Security', 'name_lower': 'crusader security', 'is_current': True},
        {'_id': 'f2', 'name': 'Test Faction', 'name_lower': 'test faction', 'is_current': True},
    ])
    db['uex_commodities'].insert_many([{'_id': '1', 'id': 1, 'code': 'AGRI', 'name': 'Agricium'},
                                       {'_id': '2', 'id': 2, 'code': 'GOLD', 'name': 'Gold'}])
    db['uex_commodities_prices'].insert_many([
        {'_id': 'p1', 'id_commodity': 1, 'id_terminal': 9, 'price_buy': 10, 'commodity_name': 'Agricium'},
        {'_id': 'p2', 'id_commodity': 2, 'id_terminal': 9, 'price_buy': 20, 'commodity_name': 'Gold'}])
    assert V.ensure_applied('factions', 'commodities') == {'factions': 2, 'commodities': 2}
    assert V.ensure_applied('factions', 'commodities') == {}, '已經有欄位的不重算'

    ids = lambda path, h: {r.get('_id') or r.get('id') for r in client.get(path, headers=h).get_json()['data']}  # noqa: E731
    assert ids('/mission/factions', player_headers) == {'f1'}, '測試用名稱自動不顯示'
    assert ids('/mission/factions', auth_headers) == {'f1', 'f2'}, '後台全部看得到'
    # 手動關掉 f1、商品 Gold
    assert client.put('/item/visibility/factions/f1', json={'player_visible': False}, headers=auth_headers).status_code == 200
    assert client.get('/mission/factions/f1', headers=player_headers).status_code == 404
    assert client.get('/mission/factions/f1', headers=auth_headers).status_code == 200
    assert client.get('/mission/factions/f1/reputation', headers=player_headers).status_code == 404
    assert client.put('/item/visibility/commodities/2', json={'player_visible': False}, headers=auth_headers).status_code == 200
    assert {r['name'] for r in client.get('/starmap/nav/commodities', headers=player_headers).get_json()['data']} == {'Agricium'}
    assert {r['id'] for r in client.get('/player/commodities/buyable', headers=player_headers).get_json()['data']} == {'1'}
    # 舊的分享連結帶著隱藏商品的 id：不回它的購買地點
    locs = client.get('/player/commodities/buy-locations?id=2', headers=player_headers).get_json()['data']
    assert locs['locations'] == [] and locs['commodities'] == []
    locs = client.get('/player/commodities/buy-locations?id=1&id=2', headers=player_headers).get_json()['data']
    assert [c['id'] for c in locs['commodities']] == ['1']
    detail = client.get('/mining/uex-commodities/detail', headers=auth_headers).get_json()['data']
    assert {r['_id']: r['player_visible'] for r in detail} == {'1': True, '2': False}


def _uex_price(db, item_id, uex_id, buy=100):
    db['uex_items'].insert_one({'_id': f'u{uex_id}', 'id': uex_id, 'wiki_uuid': item_id, 'name': 'x'})
    db['uex_items_prices'].insert_one({'_id': f'p{uex_id}', 'id_item': uex_id, 'price_buy': buy})


def test_supplement_same_name_as_wiki_hidden(app):
    """補充物品（scunpacked／uex）跟玩家看得到的 Wiki 物品同名（不分大小寫、去頭尾空白）→ 以 Wiki 為主。"""
    db = get_db()
    col = db['item_master']
    col.delete_many({})
    col.insert_many([
        {'_id': 'w1', 'name': 'Deadbolt Cannon', 'class_name': 'DB_S3', 'type': 'WeaponGun', 'size': 3},
        {'_id': 's1', 'name': ' deadbolt cannon ', 'class_name': 'DB_S3_Turret', 'type': 'WeaponGun', 'size': 3,
         '_source': 'scunpacked'},
        # Wiki 那筆被手動隱藏 → 補充的留著
        {'_id': 'w2', 'name': 'Harkin', 'class_name': 'HK'},
        {'_id': 's2', 'name': 'Harkin', 'class_name': 'HK_2', '_source': 'scunpacked'},
        # Wiki 那筆下架 → 補充的留著
        {'_id': 'w3', 'name': 'Norfield', 'is_current': False},
        {'_id': 's3', 'name': 'Norfield', '_source': 'uex'},
        # 只有補充這筆有售價 → 留著
        {'_id': 'w4', 'name': 'Deadhead Helmet'},
        {'_id': 's4', 'name': 'Deadhead Helmet', '_source': 'uex'},
        # 兩筆都有售價 → 補充的藏起來
        {'_id': 'w5', 'name': 'Arclight'},
        {'_id': 's5', 'name': 'Arclight', '_source': 'uex'},
        # 兩筆都是 Wiki → 都照常顯示
        {'_id': 'w6', 'name': 'Tempest II'},
        {'_id': 'w7', 'name': 'Tempest II'},
    ])
    _uex_price(db, 's4', 4)
    _uex_price(db, 's5', 5)
    _uex_price(db, 'w5', 6)
    V.set_override('items', 'w2', False)
    V.apply('items')
    state = {r['_id']: (r['player_visible'], r.get('player_hidden_reason')) for r in col.find()}
    assert state['s1'] == (False, '與 Wiki 同名（DB_S3_Turret）')
    assert state['w1'][0] and state['s2'][0] and state['s3'][0] and state['s4'][0]
    assert state['w2'][0] is False, '前提：Wiki 那筆是隱藏的'
    assert state['s5'] == (False, '與 Wiki 同名（uex）')
    assert state['w6'][0] and state['w7'][0]
    # 手動設成顯示蓋過規則；手動把 Wiki 那筆設成不顯示 → 補充的自動變回顯示
    assert V.set_override('items', 's1', True)['player_visible'] is True
    V.set_override('items', 's1', None)
    assert col.find_one({'_id': 's1'})['player_visible'] is False
    V.set_override('items', 'w1', False)
    assert col.find_one({'_id': 's1'})['player_visible'] is True, '同名的補充物品一起重算'
    V.apply('items')
    assert col.find_one({'_id': 's1'})['player_visible'] is True, 'apply() 跟 set_override() 結果一致'
    V.set_override('items', 'w1', None)
    assert col.find_one({'_id': 's1'})['player_visible'] is False


def test_rules_version_reapplies_once():
    """規則改版：啟動時整批重算一次（例如上一版把未發佈的任務藏起來，這版改回顯示），同一版本不重算。"""
    col = get_db()['mission_master']
    get_db()['app_settings'].insert_one({'_id': V._RULES_SETTING_ID, 'version': V.RULES_VERSION - 1})
    col.insert_many([{'_id': 'm1', 'title': 'Old Event', 'released': False, 'not_for_release': True,
                      'player_visible': False, 'player_visible_auto': False, 'player_hidden_reason': 'Wiki 標記未發佈'},
                     {'_id': 'm2', 'title': '<= PLACEHOLDER =>', 'player_visible': True, 'player_visible_auto': True}])
    out = V.ensure_rules_current()
    assert out['missions'] == 2
    assert col.find_one({'_id': 'm1'})['player_visible'] is True and col.find_one({'_id': 'm1'})['player_hidden_reason'] is None
    assert col.find_one({'_id': 'm2'})['player_visible'] is False
    assert V.ensure_rules_current() == {}, '同一版本不重算'


def test_rules_version_only_changed_datasets_and_claim():
    """沒記過版本：只重算各版動到的資料庫（任務），物品不動；已經是最新版就不重算。"""
    col = get_db()['item_master']
    col.insert_one({'_id': 'i1', 'name': '<= PLACEHOLDER =>', 'player_visible': True, 'player_visible_auto': True})
    out = V.ensure_rules_current()
    assert set(out) == {'missions'} and col.find_one({'_id': 'i1'})['player_visible'] is True
    assert get_db()['app_settings'].find_one({'_id': V._RULES_SETTING_ID})['version'] == V.RULES_VERSION
    assert V.ensure_rules_current() == {}
