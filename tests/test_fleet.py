"""艦隊（玩家擁有的船／載具）與載具篩選。

涵蓋：
  - VehicleMaster 的尺寸／類型／廠商／角色篩選與 facets（/item/vehicles、/item/vehicles/facets）
  - 玩家自助艦隊：批量登記、數量、改／刪只能動自己的（/player/fleet*）
  - 「查詢 › 持有船艦」：誰有哪款船（/player/fleet/holders）
"""
from datetime import datetime

import pytest

from src.models.fleet import MAX_QUANTITY, Fleet
from src.models.item import VehicleMaster, vehicle_type_of
from src.models.player import Player
from src.mongo import get_db


def _vehicle(uuid, name, *, size, mfr_code, mfr_name, role, career='Combat',
             spaceship=True, gravlev=False, current=True):
    return {
        '_id': uuid, 'name': name, 'name_lower': name.lower(), 'class_name': name.replace(' ', '_'),
        'size_class': size, 'manufacturer_code': mfr_code, 'manufacturer_name': mfr_name,
        'role': role, 'career': career, 'is_spaceship': spaceship, 'is_gravlev': gravlev,
        'cargo_capacity_scu': 0, 'crew_max': 1, 'is_current': current,
    }


VEHICLES = [
    _vehicle('v-avenger', 'Avenger Stalker', size=2, mfr_code='AEGS', mfr_name='Aegis Dynamics',
             role='Interceptor'),
    _vehicle('v-hammerhead', 'Hammerhead', size=5, mfr_code='AEGS', mfr_name='Aegis Dynamics',
             role='Heavy Gun Ship'),
    _vehicle('v-cutlass', 'Cutlass Black', size=3, mfr_code='DRAK', mfr_name='Drake Interplanetary',
             role='Medium Freight', career='Transporter'),
    _vehicle('v-cyclone', 'Cyclone', size=1, mfr_code='TMBL', mfr_name='Tumbril',
             role='Passenger', spaceship=False),
    _vehicle('v-nox', 'Nox', size=1, mfr_code='AOPO', mfr_name='Aopoa',
             role='Racing', career='Competition', spaceship=False, gravlev=True),
    _vehicle('v-retired', 'Old Ship', size=2, mfr_code='AEGS', mfr_name='Aegis Dynamics',
             role='Interceptor', current=False),
]


@pytest.fixture
def seed_vehicles():
    get_db()['vehicle_master'].insert_many([dict(v) for v in VEHICLES])


def _register_player(client, scid, nickname, **extra):
    client.post('/player/register', json={
        'nickname': nickname, 'star_citizen_id': scid, 'password': 'pw-123456',
    })
    if extra:
        get_db()['players'].update_one({'star_citizen_id': scid}, {'$set': extra})
    login = client.post('/player/login', json={'star_citizen_id': scid, 'password': 'pw-123456'})
    return {'Authorization': f"Bearer {login.get_json()['token']}"}


@pytest.fixture
def alice(client):
    return _register_player(client, 'AlicePilot', '愛麗絲',
                            discord_name='alice#1', discord_public=True)


@pytest.fixture
def bob(client):
    return _register_player(client, 'BobHauler', '鮑伯', discord_name='bob#2')


def _bulk(client, headers, uuids, **extra):
    return client.post('/player/fleet/bulk', headers=headers,
                       json={'vehicle_uuids': uuids, **extra})


# ═══════════════════════════════════════════════════════
#  VehicleMaster：類型推導與篩選
# ═══════════════════════════════════════════════════════

def test_vehicle_type_of():
    assert vehicle_type_of({'is_spaceship': True, 'is_gravlev': False}) == 'ship'
    assert vehicle_type_of({'is_spaceship': False, 'is_gravlev': False}) == 'ground'
    # 懸浮載具在資料裡 is_spaceship 是 false，要先看 is_gravlev
    assert vehicle_type_of({'is_spaceship': False, 'is_gravlev': True}) == 'gravlev'
    assert vehicle_type_of({}) == 'ground'


def test_list_all_filters_by_type(client, seed_vehicles):
    rows, total = VehicleMaster.list_all(types=['ground'])
    assert [r['_id'] for r in rows] == ['v-cyclone'] and total == 1
    rows, _ = VehicleMaster.list_all(types=['ship'])
    assert {r['_id'] for r in rows} == {'v-avenger', 'v-hammerhead', 'v-cutlass'}
    rows, _ = VehicleMaster.list_all(types=['ground', 'gravlev'])
    assert {r['_id'] for r in rows} == {'v-cyclone', 'v-nox'}
    assert all(r['vehicle_type'] in ('ground', 'gravlev') for r in rows)


def test_list_all_filters_are_anded(client, seed_vehicles):
    rows, total = VehicleMaster.list_all(manufacturer_codes=['AEGS'], size_classes=['5'])
    assert [r['_id'] for r in rows] == ['v-hammerhead'] and total == 1
    rows, _ = VehicleMaster.list_all(manufacturer_codes=['AEGS'], roles=['Medium Freight'])
    assert rows == []


def test_list_all_excludes_retired_and_supports_keyword(client, seed_vehicles):
    rows, total = VehicleMaster.list_all()
    assert 'v-retired' not in {r['_id'] for r in rows} and total == 5
    rows, _ = VehicleMaster.list_all(query='cut')
    assert [r['_id'] for r in rows] == ['v-cutlass']


def test_list_all_ignores_garbage_filter_values(client, seed_vehicles):
    rows, total = VehicleMaster.list_all(types=['nope'], size_classes=['abc'])
    assert total == 5, '不認得的類型／非數字尺寸應該被忽略，而不是讓查詢炸掉或變空'


def test_facets(client, seed_vehicles):
    f = VehicleMaster.facets()
    assert f['size_classes'] == [1, 2, 3, 5]
    assert [t['value'] for t in f['types']] == ['ship', 'ground', 'gravlev']
    assert {m['value'] for m in f['manufacturers']} == {'AEGS', 'DRAK', 'TMBL', 'AOPO'}
    assert 'Competition' in f['careers']
    assert {'Racing', 'Interceptor'} <= {r['value'] for r in f['roles']}



def test_facets_cached_by_sync_version(client, seed_vehicles):
    """有同步紀錄時 facets 以載具同步的 run_id 快取；run_id 變了才重算（優化檢查 E4）。"""
    db = get_db()
    db.sync_jobs.insert_one({'_id': 'vehicles', 'last_run_id': 'v1'})
    assert 'RSIX' not in {m['value'] for m in VehicleMaster.facets()['manufacturers']}
    db.vehicle_master.insert_one(_vehicle('v-new', 'New Ship', size=4, mfr_code='RSIX',
                                          mfr_name='Roberts Space Industries', role='Explorer'))
    assert 'RSIX' not in {m['value'] for m in VehicleMaster.facets()['manufacturers']}, '版本沒變用快取'
    db.sync_jobs.update_one({'_id': 'vehicles'}, {'$set': {'last_run_id': 'v2'}})
    assert 'RSIX' in {m['value'] for m in VehicleMaster.facets()['manufacturers']}


def test_ids_matching_filter_none_vs_empty(client, seed_vehicles):
    assert VehicleMaster.ids_matching_filter() is None
    assert VehicleMaster.ids_matching_filter(manufacturer_codes=['NOPE']) == []
    assert set(VehicleMaster.ids_matching_filter(types=['ship'], size_classes=[2, 3])) == {
        'v-avenger', 'v-cutlass'}


def test_item_vehicles_keyword_only_still_carries_type(client, auth_headers, seed_vehicles):
    """只帶 q 時走 search()（前綴比對、total 未知），回傳也要帶 vehicle_type。"""
    body = client.get('/item/vehicles?q=cyc', headers=auth_headers).get_json()
    assert [r['_id'] for r in body['data']] == ['v-cyclone']
    assert body['data'][0]['vehicle_type'] == 'ground'


def test_item_vehicles_endpoint_filters_and_types(client, auth_headers, seed_vehicles):
    body = client.get('/item/vehicles?type=ground&type=gravlev', headers=auth_headers).get_json()
    assert body['success'] and body['total'] == 2
    assert {r['vehicle_type'] for r in body['data']} == {'ground', 'gravlev'}
    body = client.get('/item/vehicles?manufacturer_code=AEGS&sort_by=size_class&sort_dir=desc',
                      headers=auth_headers).get_json()
    assert [r['_id'] for r in body['data']] == ['v-hammerhead', 'v-avenger']


def test_vehicle_facets_open_to_player_token(client, alice, seed_vehicles):
    resp = client.get('/item/vehicles/facets', headers=alice)
    assert resp.status_code == 200
    assert resp.get_json()['data']['size_classes'] == [1, 2, 3, 5]


# ═══════════════════════════════════════════════════════
#  玩家自助艦隊
# ═══════════════════════════════════════════════════════

def test_bulk_register_and_list(client, alice, seed_vehicles):
    body = _bulk(client, alice, ['v-avenger', 'v-cyclone', 'nope', 'v-avenger']).get_json()
    assert body['success'] and body['added'] == 2 and body['not_found'] == 1

    mine = client.get('/player/fleet', headers=alice).get_json()
    assert mine['max_quantity'] == MAX_QUANTITY
    by_uuid = {r['vehicle_uuid']: r for r in mine['data']}
    assert set(by_uuid) == {'v-avenger', 'v-cyclone'}
    assert by_uuid['v-cyclone']['quantity'] == 1
    assert by_uuid['v-cyclone']['vehicle']['vehicle_type'] == 'ground'
    assert by_uuid['v-avenger']['vehicle']['manufacturer_name'] == 'Aegis Dynamics'


def test_bulk_register_skips_already_registered(client, alice, seed_vehicles):
    _bulk(client, alice, ['v-avenger'])
    body = _bulk(client, alice, ['v-avenger', 'v-cutlass']).get_json()
    assert body['added'] == 1 and body['skipped'] == 1
    assert len(client.get('/player/fleet', headers=alice).get_json()['data']) == 2


def test_bulk_register_quantity_is_clamped(client, alice, seed_vehicles):
    _bulk(client, alice, ['v-cyclone'], quantity=500)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['quantity'] == MAX_QUANTITY


def test_bulk_register_name_comes_from_master(client, alice, seed_vehicles):
    client.post('/player/fleet/bulk', headers=alice,
                json={'vehicle_uuids': ['v-avenger'], 'name': 'HACKED'})
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['name'] == 'Avenger Stalker'


def test_bulk_register_rejects_empty_and_oversized(client, alice, seed_vehicles):
    assert _bulk(client, alice, []).status_code == 400
    assert _bulk(client, alice, [f'x{i}' for i in range(201)]).status_code == 400


def test_bulk_register_requires_player_token(client, auth_headers, seed_vehicles):
    assert _bulk(client, auth_headers, ['v-avenger']).status_code == 403
    assert client.post('/player/fleet/bulk', json={'vehicle_uuids': ['v-avenger']}).status_code == 401


def test_update_quantity_and_delete_own(client, alice, seed_vehicles):
    _bulk(client, alice, ['v-cutlass'])
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]

    resp = client.put(f"/player/fleet/{row['_id']}", headers=alice, json={'quantity': 3})
    assert resp.status_code == 200
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['quantity'] == 3

    # 0 或負數夾到 1，不會變成「有 0 艘」的怪登記
    client.put(f"/player/fleet/{row['_id']}", headers=alice, json={'quantity': 0})
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['quantity'] == 1

    assert client.delete(f"/player/fleet/{row['_id']}", headers=alice).status_code == 200
    assert client.get('/player/fleet', headers=alice).get_json()['data'] == []
    # 刪掉之後可以重新登記
    assert _bulk(client, alice, ['v-cutlass']).get_json()['added'] == 1


def test_cannot_touch_someone_elses_fleet(client, alice, bob, seed_vehicles):
    _bulk(client, alice, ['v-cutlass'])
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]

    assert client.put(f"/player/fleet/{row['_id']}", headers=bob,
                      json={'quantity': 9}).status_code == 404
    assert client.delete(f"/player/fleet/{row['_id']}", headers=bob).status_code == 404
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['quantity'] == 1


def test_update_with_bad_id_or_no_fields(client, alice, seed_vehicles):
    assert client.put('/player/fleet/not-an-id', headers=alice,
                      json={'quantity': 2}).status_code == 404
    assert client.put('/player/fleet/not-an-id', headers=alice, json={}).status_code == 400


# ═══════════════════════════════════════════════════════
#  查詢 › 持有船艦
# ═══════════════════════════════════════════════════════

@pytest.fixture
def seeded_fleets(client, alice, bob, seed_vehicles):
    _bulk(client, alice, ['v-avenger', 'v-cyclone'], quantity=2)
    _bulk(client, bob, ['v-avenger', 'v-cutlass'])
    return alice


def _holders(client, headers, **params):
    from urllib.parse import urlencode
    resp = client.get(f'/player/fleet/holders?{urlencode(params, doseq=True)}', headers=headers)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()['data']


def test_holders_without_filters_lists_everything(client, seeded_fleets):
    groups = _holders(client, seeded_fleets)
    assert [g['vehicle_uuid'] for g in groups][0] == 'v-avenger', '持有人數多的排前面'
    avenger = groups[0]
    assert avenger['holder_count'] == 2 and avenger['total_quantity'] == 3
    assert avenger['vehicle']['size_class'] == 2


def test_holders_filter_by_type_and_manufacturer(client, seeded_fleets):
    assert [g['vehicle_uuid'] for g in _holders(client, seeded_fleets, type='ground')] == ['v-cyclone']
    assert [g['vehicle_uuid'] for g in _holders(client, seeded_fleets, manufacturer_code='DRAK')] == ['v-cutlass']
    assert _holders(client, seeded_fleets, manufacturer_code='NOPE') == []


def test_holders_filter_by_player(client, seeded_fleets):
    groups = _holders(client, seeded_fleets, player_id='BobHauler')
    assert {g['vehicle_uuid'] for g in groups} == {'v-avenger', 'v-cutlass'}
    assert all(h['star_citizen_id'] == 'BobHauler' for g in groups for h in g['holders'])


def test_holders_filters_are_anded(client, seeded_fleets):
    groups = _holders(client, seeded_fleets, size_class='3', player_id='AlicePilot')
    assert groups == [], 'Alice 沒有尺寸 3 的船'


def test_holders_redacts_private_discord_and_hides_notes(client, seeded_fleets):
    Fleet._col().update_many({}, {'$set': {'notes': 'secret'}})
    avenger = _holders(client, seeded_fleets, q='avenger')[0]
    by_scid = {h['star_citizen_id']: h for h in avenger['holders']}
    assert by_scid['AlicePilot']['discord_name'] == 'alice#1'   # 勾了公開
    assert by_scid['BobHauler']['discord_name'] == ''           # 沒勾公開
    assert 'notes' not in avenger and all('notes' not in h for h in avenger['holders'])
    assert all('discord_public' not in h for h in avenger['holders'])


def test_holders_excludes_deleted_players(client, seeded_fleets):
    bob_doc = Player.find_by_star_citizen_id('BobHauler')
    Player.soft_delete(bob_doc['_id'])
    groups = _holders(client, seeded_fleets)
    assert 'v-cutlass' not in {g['vehicle_uuid'] for g in groups}


def test_holders_rejects_admin_token(client, auth_headers, seed_vehicles):
    assert client.get('/player/fleet/holders', headers=auth_headers).status_code == 403


def test_holders_filter_by_exact_vehicle_id(client, seeded_fleets):
    groups = _holders(client, seeded_fleets, vehicle_id='v-cutlass')
    assert [g['vehicle_uuid'] for g in groups] == ['v-cutlass']
    # 跟其他條件 AND：Cutlass 不是地面載具
    assert _holders(client, seeded_fleets, vehicle_id='v-cutlass', type='ground') == []


# ═══════════════════════════════════════════════════════
#  載具名稱／角色中文（查 sc_translations，見 src/sc_zh.py）
# ═══════════════════════════════════════════════════════

# 真實的遊戲 key／英文／翻譯包中文（翻譯已拿掉中英並列的英文部分）
VEHICLE_TRANSLATIONS = {
    'vehicle_NameAEGS_Avenger_Stalker_short': ('Avenger Stalker', '復仇者 追獵'),
    'vehicle_NameAEGS_Avenger_Stalker': ('Aegis Avenger Stalker', '聖盾 復仇者 追獵'),
    'vehicle_class_interceptor': ('Interceptor', '截擊'),
    'vehicle_focus_exploration': ('Exploration', '探索'),
    'vehicle_focus_multirole': ('Multi-role', '多功能'),
    'vehicle_focus_resources': ('Resources', '工業'),
    'vehicle_class_heavyfighter': ('Heavy Fighter', '重型戰鬥'),
    'vehicle_class_starterlightfreight': ('Starter / Light Freight', '新手 / 輕型貨運'),
    'vehicle_class_heavyrefuelling': ('Heavy Refueling', '重型加油'),
    'vehicle_class_mediumfreightgunshio': ('Medium Freight / Gun Shio', '中型貨運船 / 火砲船'),
    'vehicle_focus_combat': ('Combat', '戰鬥'),
    # 遊戲 key 跟 Wiki class_name 不同（Centaurus 在遊戲裡沿用 Andromeda 的 key）
    'vehicle_NameRSI_Constellation_Mk5_Andromeda': ('RSI Constellation Mk V Centaurus', '羅伯茲太空工業 星座 Mk V 半人馬座'),
}


@pytest.fixture
def vehicle_zh(seed_translations):
    seed_translations(VEHICLE_TRANSLATIONS)


def test_vehicle_zh_lookup(vehicle_zh):
    from src.sc_zh import vehicle_name_zh, vehicle_role_zh
    assert vehicle_name_zh('AEGS_Avenger_Stalker') == '復仇者 追獵', '優先取 _short（不含廠商名）'
    assert vehicle_name_zh('aegs_avenger_stalker') == '復仇者 追獵', 'class_name 不分大小寫'
    assert vehicle_name_zh('NOPE_Class', 'Avenger Stalker') == '復仇者 追獵', 'class_name 對不上時用英文名稱備援'
    assert vehicle_name_zh('NOPE_Class', 'No Such Ship') is None
    assert vehicle_name_zh('RSI_Constellation_Mk5_Centaurus', 'Constellation Mk V Centaurus',
                           game_name='RSI Constellation Mk V Centaurus') == '羅伯茲太空工業 星座 Mk V 半人馬座', \
        'class_name 對不上、name 少廠商前綴時用 game_name（遊戲英文全名）'
    assert vehicle_role_zh('Heavy Fighter') == '重型戰鬥'
    assert vehicle_role_zh('Starter / Light Freight') == '新手 / 輕型貨運'
    assert vehicle_role_zh('Heavy Refueling') == '重型加油'
    assert vehicle_role_zh('Combat') == '戰鬥'
    # 上游 role 跟翻譯包 key 拼法不同（翻譯包拼錯成 gunshio），靠別名對到
    assert vehicle_role_zh('Medium Freight / Gun Ship') == '中型貨運船 / 火砲船'
    # 翻譯包沒有的不自己翻
    # 職業（career：配裝模擬標題）在 vehicle_focus_*；Industrial 對到「資源」類
    assert vehicle_role_zh('Multi-Role') == '多功能' and vehicle_role_zh('Industrial') == '工業'
    assert vehicle_role_zh('Exploration') == '探索'
    assert vehicle_role_zh('Luxury Touring') is None
    assert vehicle_role_zh('') is None


def test_vehicle_zh_is_none_before_translations_are_synced(client):
    from src.sc_zh import vehicle_name_zh
    assert vehicle_name_zh('AEGS_Avenger_Stalker') is None


def test_list_carries_name_and_role_zh(client, auth_headers, seed_vehicles, vehicle_zh):
    body = client.get('/item/vehicles?type=ship&manufacturer_code=AEGS', headers=auth_headers).get_json()
    avenger = next(r for r in body['data'] if r['_id'] == 'v-avenger')
    assert avenger['name_zh'] == '復仇者 追獵'
    assert avenger['role_zh'] == '截擊'


def test_search_by_chinese_name(client, auth_headers, seed_vehicles, vehicle_zh):
    # 只帶 q（走 search()）跟帶其他篩選（走 list_all()）兩條路徑都要能用中文找
    body = client.get('/item/vehicles?q=復仇者', headers=auth_headers).get_json()
    assert [r['_id'] for r in body['data']] == ['v-avenger']
    body = client.get('/item/vehicles?q=復仇者&type=ship', headers=auth_headers).get_json()
    assert [r['_id'] for r in body['data']] == ['v-avenger']
    assert client.get('/item/vehicles?q=不存在的船', headers=auth_headers).get_json()['data'] == []


def test_facets_roles_have_chinese_labels(client, seed_vehicles, vehicle_zh):
    roles = {r['value']: r['label'] for r in VehicleMaster.facets()['roles']}
    assert roles['Interceptor'] == '截擊（Interceptor）'
    assert roles['Heavy Gun Ship'] == 'Heavy Gun Ship', '沒有翻譯的角色只顯示英文'


def test_fleet_and_holders_carry_zh(client, alice, seed_vehicles, vehicle_zh):
    _bulk(client, alice, ['v-avenger'])
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['vehicle']['name_zh'] == '復仇者 追獵' and row['vehicle']['role_zh'] == '截擊'
    group = _holders(client, alice)[0]
    assert group['vehicle']['name_zh'] == '復仇者 追獵'


def test_item_vehicles_multi_select_filters(client, auth_headers, seed_vehicles):
    """批量登記的類型／尺寸／廠商／角色可多選：同一欄位取聯集、欄位之間 AND。"""
    from urllib.parse import urlencode
    qs = urlencode([('manufacturer_code', 'AEGS'), ('manufacturer_code', 'DRAK'),
                    ('size_class', '2'), ('size_class', '3')])
    body = client.get(f'/item/vehicles?{qs}', headers=auth_headers).get_json()
    assert {r['_id'] for r in body['data']} == {'v-avenger', 'v-cutlass'}
    qs = urlencode([('role', 'Racing'), ('role', 'Passenger'), ('type', 'ground')])
    body = client.get(f'/item/vehicles?{qs}', headers=auth_headers).get_json()
    assert [r['_id'] for r in body['data']] == ['v-cyclone']


# ═══════════════════════════════════════════════════════
#  後台手寫的艦船說明
# ═══════════════════════════════════════════════════════

def test_vehicle_note_shown_to_players(client, auth_headers, alice, seed_vehicles):
    url = '/item/vehicles/v-avenger/note'
    assert client.put(url, json={'note': '新手推薦'}, headers=alice).status_code in (401, 403)
    res = client.put(url, json={'note': '  新手推薦\n便宜好開  '}, headers=auth_headers)
    assert res.status_code == 200 and res.get_json()['data']['note'] == '新手推薦\n便宜好開'

    # 玩家：艦隊、持有船艦都帶得到
    _bulk(client, alice, ['v-avenger'])
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['vehicle']['note'] == '新手推薦\n便宜好開'
    found = client.get('/item/vehicles?q=avenger', headers=alice).get_json()['data']
    assert found[0]['note'] == '新手推薦\n便宜好開'

    # 重新同步（mapper 用 $set 寫回整份，沒有 note）不會蓋掉
    get_db()['vehicle_master'].update_one({'_id': 'v-avenger'}, {'$set': {'name': 'Avenger Stalker'}})
    assert get_db()['vehicle_master'].find_one({'_id': 'v-avenger'})['note'] == '新手推薦\n便宜好開'

    assert client.put(url, json={'note': ''}, headers=auth_headers).get_json()['data']['note'] is None
    assert client.put(url, json={'note': 'x' * 1001}, headers=auth_headers).status_code == 400
    assert client.put(url, json={'note': 3}, headers=auth_headers).status_code == 400
    assert client.put(url, json={}, headers=auth_headers).status_code == 400
    assert client.put('/item/vehicles/nope/note', json={'note': 'a'}, headers=auth_headers).status_code == 404


def test_vehicle_display_name_preferred(client, auth_headers, alice, seed_vehicles):
    """後台統一名稱（船廠 船名 其他）：全站中文名稱優先用它，清掉改回翻譯包。"""
    from src.sc_zh import vehicle_name_zh
    url = '/item/vehicles/v-avenger/display-name'
    assert client.put(url, json={'display_name': 'x'}, headers=alice).status_code in (401, 403)
    res = client.put(url, json={'display_name': '  艾吉斯   復仇者 潛獵者 '}, headers=auth_headers)
    data = res.get_json()['data']
    assert res.status_code == 200 and data['display_name'] == '艾吉斯 復仇者 潛獵者'
    assert data['name_zh'] == '艾吉斯 復仇者 潛獵者'

    # 列表、玩家艦隊、其他用 vehicle_name_zh 的地方（含只給英文名稱的）都拿到統一名稱
    found = client.get('/item/vehicles?q=avenger', headers=alice).get_json()['data']
    assert found[0]['name_zh'] == '艾吉斯 復仇者 潛獵者' and 'name_zh_pack' in found[0]
    _bulk(client, alice, ['v-avenger'])
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['vehicle']['name_zh'] == '艾吉斯 復仇者 潛獵者'
    assert vehicle_name_zh(name='Avenger Stalker') == '艾吉斯 復仇者 潛獵者'
    assert vehicle_name_zh('Avenger_Stalker', use_display=False) is None
    # 中文搜尋找得到
    found = client.get('/item/vehicles?q=潛獵者', headers=alice).get_json()['data']
    assert [r['_id'] for r in found] == ['v-avenger']

    assert client.put(url, json={'display_name': ''}, headers=auth_headers).get_json()['data']['display_name'] is None
    assert vehicle_name_zh(name='Avenger Stalker') is None
    assert client.put(url, json={'display_name': 'x' * 61}, headers=auth_headers).status_code == 400
    assert client.put(url, json={'display_name': 3}, headers=auth_headers).status_code == 400
    assert client.put(url, json={}, headers=auth_headers).status_code == 400
    assert client.put('/item/vehicles/nope/display-name', json={'display_name': 'a'},
                      headers=auth_headers).status_code == 404


def test_player_loadout_links(client, auth_headers, alice, seed_vehicles):
    """配件連結由玩家填在自己的艦隊登記上，公開給其他玩家（互查）與後台看。"""
    _bulk(client, alice, ['v-avenger'])
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    url = f"/player/fleet/{row['_id']}"
    links = [{'label': 'PvP', 'url': 'https://erkul.games/s/abcd1234'},
             {'url': ' https://erkul.games/s/abc '},
             {'label': '重複', 'url': 'abcd1234'}]
    assert client.put(url, json={'loadout_links': links}, headers=alice).status_code == 200
    saved = client.get('/player/fleet', headers=alice).get_json()['data'][0]['loadout_links']
    assert [(l['label'], l['url']) for l in saved] == [('PvP', 'https://erkul.games/s/abcd1234'),
                                                        (None, 'https://erkul.games/s/abc')], '去空白、重複只留一條'
    first_added = get_db()['fleet'].find_one({'vehicle_uuid': 'v-avenger'})['loadout_links'][0]['added_at']

    # 只改標籤 → added_at 保留；改數量不會動到連結
    client.put(url, json={'loadout_links': [{'label': 'PvP 新', 'url': 'https://erkul.games/s/abcd1234'}]},
               headers=alice)
    client.put(url, json={'quantity': 2}, headers=alice)
    kept = get_db()['fleet'].find_one({'vehicle_uuid': 'v-avenger'})['loadout_links']
    assert len(kept) == 1 and kept[0]['label'] == 'PvP 新' and kept[0]['added_at'] == first_added

    # 別的玩家：互查看得到；不能改別人的
    bob = _register_player(client, 'Bob', 'Bob')
    group = next(g for g in client.get('/player/fleet/holders', headers=bob).get_json()['data']
                 if g['vehicle_uuid'] == 'v-avenger')
    assert group['holders'][0]['loadout_links'][0]['url'] == 'https://erkul.games/s/abcd1234'
    assert client.put(url, json={'loadout_links': []}, headers=bob).status_code == 404
    # 後台列表也看得到
    admin_row = client.get('/item/fleet', headers=auth_headers).get_json()['data'][0]
    assert admin_row['loadout_links'][0]['label'] == 'PvP 新'

    from src.models.fleet import normalize_loadout_url
    assert normalize_loadout_url(' abcd1234 ') == 'https://erkul.games/s/abcd1234', '只填分享代碼'
    assert normalize_loadout_url('erkul.games/s/abcd1234') == 'https://erkul.games/s/abcd1234'
    assert normalize_loadout_url('https://www.spviewer.eu/x') == 'https://www.spviewer.eu/x'
    for bad in ([{'url': 'javascript:alert(1)'}], [{'url': 'not a url'}], [{'url': 'ab'}], [{'label': 'x'}],
                [{'url': 'https://a.b/' + 'x' * 2001}], [{'label': 'x' * 51, 'url': 'https://a.b'}],
                [{'url': f'https://a.b/{i}'} for i in range(11)], 'nope', ['x']):
        assert client.put(url, json={'loadout_links': bad}, headers=alice).status_code == 400, bad
    assert client.put(url, json={'loadout_links': []}, headers=alice).status_code == 200
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['loadout_links'] == []

def test_player_unit_names(client, auth_headers, alice, seed_vehicles):
    """同款船好幾艘時，玩家可以替每一艘取自己看的區別名稱；不給別人、後台看。"""
    _bulk(client, alice, ['v-avenger'], quantity=3)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    url = f"/player/fleet/{row['_id']}"
    assert client.put(url, json={'unit_names': [' 主力 ', '', '備用', '多的', '']},
                      headers=alice).status_code == 200
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['unit_names'] == \
        ['主力', '', '備用'], '去空白、超過數量的截掉'
    # 數量改少 → 多出來那艘的名稱一起截掉；結尾空的去掉
    client.put(url, json={'quantity': 2}, headers=alice)
    assert get_db()['fleet'].find_one({'vehicle_uuid': 'v-avenger'})['unit_names'] == ['主力']
    # 同時改數量與名稱，以新數量為準
    client.put(url, json={'quantity': 4, 'unit_names': ['a', 'b', 'c', 'd', 'e']}, headers=alice)
    assert get_db()['fleet'].find_one({'vehicle_uuid': 'v-avenger'})['unit_names'] == ['a', 'b', 'c', 'd']

    bob = _register_player(client, 'Bob', 'Bob')
    group = next(g for g in client.get('/player/fleet/holders', headers=bob).get_json()['data']
                 if g['vehicle_uuid'] == 'v-avenger')
    assert group['holders'][0]['unit_names'] == ['a', 'b', 'c', 'd'], '識別名稱公開給查詢持有資訊'
    assert client.put(url, json={'unit_names': []}, headers=bob).status_code == 404
    assert 'unit_names' not in client.get('/item/fleet', headers=auth_headers).get_json()['data'][0]

    for bad in ('nope', [3], ['x' * 51]):
        assert client.put(url, json={'unit_names': bad}, headers=alice).status_code == 400, bad
    assert client.put(url, json={'unit_names': []}, headers=alice).status_code == 200
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['unit_names'] == []


def test_admin_player_fleet_list(client, auth_headers, alice, seed_vehicles):
    _bulk(client, alice, ['v-avenger', 'v-cutlass'], quantity=2)
    bob = _register_player(client, 'Bob', 'Bobby')
    _bulk(client, bob, ['v-avenger'])
    assert client.get('/item/fleet', headers=alice).status_code in (401, 403)

    body = client.get('/item/fleet', headers=auth_headers).get_json()
    assert body['total'] == 3
    first = body['data'][0]
    assert first['name'] == 'Avenger Stalker' and first['vehicle']['manufacturer_name'] == 'Aegis Dynamics'
    assert 'notes' not in first and set(first['player']) == {'_id', 'star_citizen_id', 'nickname', 'player_name'}
    assert client.get('/item/fleet?player=bobby', headers=auth_headers).get_json()['total'] == 1
    assert client.get('/item/fleet?q=cutlass', headers=auth_headers).get_json()['data'][0]['quantity'] == 2
    assert client.get('/item/fleet?limit=1&offset=1', headers=auth_headers).get_json()['total'] == 3
    get_db()['players'].update_one({'star_citizen_id': 'Bob'}, {'$set': {'deleted_at': datetime.utcnow()}})
    assert client.get('/item/fleet', headers=auth_headers).get_json()['total'] == 2, '已刪除的玩家不列'


def test_vehicle_system_notes_for_same_name_variants(client, alice, seed_vehicles):
    """同名的變體標上 class_name 多出來的部分（系統說明），都照常顯示。"""
    from src.models.item import VehicleMaster
    col = get_db()['vehicle_master']
    col.insert_many([
        {'_id': 'f8c', 'name': 'Anvil F8C Lightning', 'name_lower': 'anvil f8c lightning', 'class_name': 'ANVL_Lightning_F8C', 'is_current': True},
        {'_id': 'f8c-plat', 'name': 'Anvil F8C Lightning', 'name_lower': 'anvil f8c lightning', 'class_name': 'ANVL_Lightning_F8C_Plat',
         'is_current': True},
        {'_id': 'exec-m', 'name': 'Cutlass Black PYAM Exec', 'class_name': 'DRAK_Cutlass_Black_Exec_Military',
         'is_current': True},
        {'_id': 'exec-s', 'name': 'Cutlass Black PYAM Exec', 'class_name': 'DRAK_Cutlass_Black_Exec_Stealth',
         'is_current': True},
        {'_id': 'idris-fw', 'name': 'Aegis Idris-P', 'class_name': 'AEGS_Idris_P_FW_25', 'is_current': True},
        {'_id': 'idris', 'name': 'Aegis Idris-P', 'class_name': 'AEGS_Idris_P', 'is_current': True},
        {'_id': 'idris-old', 'name': 'Aegis Idris-P', 'class_name': 'AEGS_Idris_Old', 'is_current': False},
    ])
    assert VehicleMaster.apply_system_notes() == 4
    note = {r['_id']: r.get('system_note') for r in col.find({}, {'system_note': 1})}
    assert note['f8c'] is None and note['f8c-plat'] == 'Plat'
    assert note['exec-m'] == 'Military' and note['exec-s'] == 'Stealth'
    assert note['idris'] is None and note['idris-fw'] == 'FW 25', '下架的不算進同名'
    assert note['v-avenger'] is None, '沒有同名的不標'
    assert VehicleMaster.apply_system_notes() == 0

    rows = client.get('/item/vehicles?q=anvil f8c', headers=alice).get_json()['data']
    assert sorted((r['_id'], r.get('system_note')) for r in rows) == [('f8c', None), ('f8c-plat', 'Plat')]
    _bulk(client, alice, ['f8c-plat'])
    assert client.get('/player/fleet', headers=alice).get_json()['data'][0]['vehicle']['system_note'] == 'Plat'


def test_import_hangarxplor_json(client, alice, seed_vehicles):
    """匯入 HangarXPLOR 的 shiplist.json：先預覽再寫入，重複匯入不會越加越多，自訂名稱填進區別名稱。"""
    get_db()['vehicle_master'].update_one({'_id': 'v-cutlass'}, {'$set': {
        'web_url': 'https://robertsspaceindustries.com/pledge/ships/drake-cutlass/Cutlass-Black',
        'game_name': 'Drake Cutlass Black'}})
    _bulk(client, alice, ['v-avenger'])          # 已經登記 1 艘（遊戲內買的）
    ships = [
        {'ship_code': 'DRAK_Cutlass_Black', 'name': 'Cutlass Black', 'ship_name': '黑鴉一號', 'entity_type': 'ship'},
        {'ship_code': 'DRAK_Cutlass_Black', 'name': 'Cutlass Black', 'ship_name': 'Cutlass Black', 'entity_type': 'ship'},
        {'ship_code': 'AEGS_Avenger_Stalker', 'name': 'Avenger Stalker', 'ship_name': 'Avenger Stalker'},
        {'ship_code': 'XXXX_Mystery', 'name': 'Mystery Ship', 'ship_name': 'Mystery Ship'},
        {'entity_type': 'skin', 'name': 'Paint'},
    ]
    url = '/player/fleet/import'
    preview = client.post(url, json={'ships': ships}, headers=alice).get_json()['data']
    rows = {r['vehicle_uuid']: r for r in preview['rows']}
    assert rows['v-cutlass']['count'] == 2 and rows['v-cutlass']['nicknames'] == ['黑鴉一號'], 'ship_code 對網址'
    assert rows['v-avenger']['existing_quantity'] == 1 and rows['v-avenger']['new_quantity'] == 1
    assert [u['name'] for u in preview['unmatched']] == ['Mystery Ship']
    assert preview['total'] == 4, '塗裝等非船艦不算'
    assert len(client.get('/player/fleet', headers=alice).get_json()['data']) == 1, '預覽不寫入'

    done = client.post(url, json={'ships': ships, 'apply': True}, headers=alice).get_json()['data']
    assert (done['added'], done['updated'], done['unchanged'], done['unmatched']) == (1, 0, 1, 1)
    fleet = {r['vehicle_uuid']: r for r in client.get('/player/fleet', headers=alice).get_json()['data']}
    assert fleet['v-cutlass']['quantity'] == 2 and fleet['v-cutlass']['unit_names'] == ['黑鴉一號']

    # 再匯入一次：不會變多；玩家自己改過的名稱不被覆蓋
    client.put(f"/player/fleet/{fleet['v-cutlass']['_id']}", json={'unit_names': ['主力', '']}, headers=alice)
    again = client.post(url, json={'ships': ships, 'apply': True}, headers=alice).get_json()['data']
    assert again['added'] == 0
    fleet = {r['vehicle_uuid']: r for r in client.get('/player/fleet', headers=alice).get_json()['data']}
    assert fleet['v-cutlass']['quantity'] == 2 and fleet['v-cutlass']['unit_names'] == ['主力', '黑鴉一號']

    for bad in ('nope', {'x': 1}, [], [{'entity_type': 'skin'}], [{}] * 1001):
        assert client.post(url, json={'ships': bad}, headers=alice).status_code == 400, bad
    assert client.post(url, json={'ships': ships}).status_code == 401


def test_player_unit_loadouts(client, auth_headers, alice, seed_vehicles):
    """配件網址設在每一艘上（unit_loadout）；整筆的 loadout_links 是所有艘的合併，給互查／後台。"""
    _bulk(client, alice, ['v-avenger'], quantity=3)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    url = f"/player/fleet/{row['_id']}"
    assert row['unit_loadouts'] == []
    assert client.put(url, json={'unit_loadout': {'unit': 2, 'links': [{'url': 'abcd1234'}]}},
                      headers=alice).status_code == 200
    assert client.put(url, json={'unit_loadout': {'unit': 3, 'links': [{'url': 'abcd1234'}, {'url': 'efgh5678'}]}},
                      headers=alice).status_code == 200
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert [[l['url'][-8:] for l in u] for u in row['unit_loadouts']] == [[], ['abcd1234'], ['abcd1234', 'efgh5678']]
    assert [l['url'][-8:] for l in row['loadout_links']] == ['abcd1234', 'efgh5678'], '合併、同網址只留一次'

    # 數量改少：多的那艘的配件網址截掉，合併跟著重算
    client.put(url, json={'quantity': 2}, headers=alice)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert len(row['unit_loadouts']) == 2 and [l['url'][-8:] for l in row['loadout_links']] == ['abcd1234']

    # 清掉第 2 艘的
    client.put(url, json={'unit_loadout': {'unit': 2, 'links': []}}, headers=alice)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['unit_loadouts'] == [] and row['loadout_links'] == []

    for bad in ({'unit': 5, 'links': []}, {'unit': 0, 'links': []}, {'unit': 'x', 'links': []},
                {'unit': 1, 'links': 'nope'}, 'nope'):
        assert client.put(url, json={'unit_loadout': bad}, headers=alice).status_code == 400, bad


def test_legacy_loadout_links_count_as_first_unit(client, alice, seed_vehicles):
    """舊資料只有整筆的 loadout_links：顯示成第 1 艘的，改別艘時保留下來。"""
    _bulk(client, alice, ['v-avenger'], quantity=2)
    get_db()['fleet'].update_one({'vehicle_uuid': 'v-avenger'}, {'$set': {
        'loadout_links': [{'label': None, 'url': 'https://erkul.games/s/oldold11', 'added_at': None}]}})
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert [l['url'][-8:] for l in row['unit_loadouts'][0]] == ['oldold11']
    client.put(f"/player/fleet/{row['_id']}", json={'unit_loadout': {'unit': 2, 'links': [{'url': 'newnew22'}]}},
               headers=alice)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert [[l['url'][-8:] for l in u] for u in row['unit_loadouts']] == [['oldold11'], ['newnew22']]


def test_player_remove_one_unit(client, alice, seed_vehicles):
    """好幾艘時刪掉其中一艘：數量減 1，那艘的區別名稱／配件網址拿掉，後面的往前補。"""
    _bulk(client, alice, ['v-avenger'], quantity=3)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    url = f"/player/fleet/{row['_id']}"
    client.put(url, json={'unit_names': ['A', 'B', 'C']}, headers=alice)
    client.put(url, json={'unit_loadout': {'unit': 2, 'links': [{'url': 'bbbbbbbb'}]}}, headers=alice)
    client.put(url, json={'unit_loadout': {'unit': 3, 'links': [{'url': 'cccccccc'}]}}, headers=alice)
    assert client.delete(f'{url}/units/2', headers=alice).status_code == 200
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['quantity'] == 2 and row['unit_names'] == ['A', 'C']
    assert [[l['url'][-8:] for l in u] for u in row['unit_loadouts']] == [[], ['cccccccc']]
    assert [l['url'][-8:] for l in row['loadout_links']] == ['cccccccc']
    assert client.delete(f'{url}/units/5', headers=alice).status_code == 400
    assert client.delete(f'{url}/units/1', headers=alice).status_code == 200
    assert client.delete(f'{url}/units/1', headers=alice).status_code == 400, '只剩 1 艘要刪整筆'
    bob = _register_player(client, 'Bob', 'Bob')
    assert client.delete(f'{url}/units/1', headers=bob).status_code == 404


def test_private_loadout_hidden_from_holders(client, alice, seed_vehicles):
    """配件網址可以設成不公開：自己看得到，查詢持有資訊（其他玩家）看不到。"""
    _bulk(client, alice, ['v-avenger'], quantity=1)
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    url = f"/player/fleet/{row['_id']}"
    links = [{'url': 'abcd1234'}, {'url': 'efgh5678', 'private': True}]
    assert client.put(url, json={'unit_loadout': {'unit': 1, 'links': links}}, headers=alice).status_code == 200
    mine = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert [l.get('private', False) for l in mine['unit_loadouts'][0]] == [False, True]
    bob = _register_player(client, 'Bob', 'Bob')
    group = next(g for g in client.get('/player/fleet/holders', headers=bob).get_json()['data']
                 if g['vehicle_uuid'] == 'v-avenger')
    h = group['holders'][0]
    assert [l['url'] for l in h['unit_loadouts'][0]] == ['https://erkul.games/s/abcd1234']
    assert all(not l.get('private') for l in h['loadout_links'])
    assert len(h['loadout_links']) == 1


def test_vehicle_auto_unified_name(client, alice, seed_translations):
    """沒手填統一名稱時自動產生「廠商短稱 船名」：翻譯包有的帶廠商有的沒帶，變體要一致；
    沒中文的變體用原型船中文＋英文；完全沒中文就不產生。"""
    from src.sc_zh import vehicle_name_zh

    def v(uuid, name, cls, **extra):
        return {'_id': uuid, 'name': name, 'name_lower': name.lower(), 'class_name': cls,
                'manufacturer_code': 'AEGS', 'manufacturer_name': 'Aegis Dynamics', 'is_current': True,
                'is_spaceship': True, 'size_class': 3, **extra}
    get_db()['vehicle_master'].insert_many([
        v('e1', 'Eclipse', 'AEGS_Eclipse'),
        v('e2', 'Eclipse', 'AEGS_Eclipse_BIS2950'),
        v('h1', 'Hammerhead', 'AEGS_Hammerhead'),
        v('h2', 'Hammerhead Collector', 'AEGS_Hammerhead_Collector'),
        v('x1', 'Nothing Known', 'AEGS_Nothing'),
    ])
    seed_translations({
        'vehicle_NameAEGS_Eclipse': ('Aegis Eclipse', '聖盾 日蝕'),
        'vehicle_NameAEGS_Eclipse_short': ('Eclipse', '日蝕'),
        'vehicle_NameAEGS_Eclipse_BIS2950': ('Aegis Eclipse', '聖盾 日蝕'),
        'vehicle_NameAEGS_Hammerhead_short': ('Hammerhead', '錘頭鯊'),
        'manufacturer_NameAEGS': ('Aegis Dynamics', '聖盾動力'),
    })
    rows = {r['_id']: r for r in client.get('/item/vehicles?limit=50', headers=alice).get_json()['data']}
    assert rows['e1']['name_zh'] == rows['e2']['name_zh'] == '聖盾 日蝕'
    assert rows['h1']['name_zh'] == '聖盾 錘頭鯊'
    assert rows['h2']['name_zh'] == '聖盾 錘頭鯊 Collector', '原型船中文＋英文'
    assert rows['x1']['name_zh'] is None, '完全沒中文不產生'
    assert rows['e2']['name_zh_pack'] == '聖盾 日蝕' and rows['h1']['name_zh_pack'] == '錘頭鯊'
    assert vehicle_name_zh(name='Hammerhead') == '聖盾 錘頭鯊'
    # 手填優先
    from src.models.item import VehicleMaster
    doc = VehicleMaster.set_display_name('h1', '聖盾 錘頭鯊 砲艇')
    assert doc['name_zh'] == '聖盾 錘頭鯊 砲艇' and doc['name_zh_auto'] == '聖盾 錘頭鯊'


def test_admin_fleet_summary_exact_player(client, auth_headers, alice, bob, seed_vehicles):
    """後台玩家詳細的艦隊合計：用玩家 _id 精確比對（不會混到名稱相近的玩家）、官網價 × 艘數、無官網價另計。"""
    get_db()['vehicle_master'].update_one({'_id': 'v-avenger'}, {'$set': {'msrp': 55}})
    _bulk(client, alice, ['v-avenger', 'v-cutlass'], quantity=2)
    _bulk(client, bob, ['v-avenger'])
    pid = str(get_db()['players'].find_one({'star_citizen_id': 'AlicePilot'})['_id'])
    url = '/item/fleet/summary'
    data = client.get(url, query_string={'player_id': pid}, headers=auth_headers).get_json()['data']
    assert data == {'models': 2, 'ships': 4, 'usd': 110, 'usd_missing': 1}
    assert client.get(url, query_string={'player_id': 'bad'}, headers=auth_headers).status_code == 400
    assert client.get(url, query_string={'player_id': pid}, headers=alice).status_code in (401, 403)


def test_display_names_refresh_by_version(monkeypatch, seed_vehicles):
    """統一名稱快取：版本（手填名稱版本號、同步 run_id）沒變就沿用；別的 process 改了手填名稱（版本號遞增）才重算。"""
    from src import sc_zh
    monkeypatch.setattr(sc_zh, '_DISPLAY_CHECK_S', 0)   # 每次都查版本
    db = get_db()
    assert sc_zh.vehicle_display_name('Avenger_Stalker') is None
    db['vehicle_master'].update_one({'_id': 'v-avenger'}, {'$set': {'display_name': '手填 名稱'}})
    assert sc_zh.vehicle_display_name('Avenger_Stalker') is None, '版本沒變沿用快取'
    # 模擬別的 process：只遞增版本號，不清本 process 的快取
    db['app_settings'].update_one({'_id': sc_zh._DISPLAY_VERSION_ID}, {'$inc': {'value': 1}}, upsert=True)
    assert sc_zh.vehicle_display_name('Avenger_Stalker') == '手填 名稱'


def test_vehicles_brief_cached_until_sync(client, app):
    """/item/vehicles/brief 依同步版本快取（W4）：同一版本不重算，同步過（run_id 變）才重算。"""
    from src.mongo import get_db
    db = get_db()
    db['vehicle_master'].insert_one({'_id': 'vb1', 'name': 'Brief One', 'class_name': 'BRF_One', 'is_current': True})
    db['sync_jobs'].update_one({'_id': 'vehicles'}, {'$set': {'last_run_id': 'r1'}}, upsert=True)
    first = client.get('/item/vehicles/brief').get_json()['data']
    db['vehicle_master'].insert_one({'_id': 'vb2', 'name': 'Brief Two', 'class_name': 'BRF_Two', 'is_current': True})
    assert len(client.get('/item/vehicles/brief').get_json()['data']) == len(first)
    db['sync_jobs'].update_one({'_id': 'vehicles'}, {'$set': {'last_run_id': 'r2'}})
    assert len(client.get('/item/vehicles/brief').get_json()['data']) == len(first) + 1


def test_player_unit_tags(client, auth_headers, alice, bob, seed_vehicles):
    """每艘船的標籤（遊戲幣／現金／自訂）：只有本人看得到；數量改少、刪某一艘時跟著調整。"""
    _bulk(client, alice, ['v-avenger'], quantity=3)
    body = client.get('/player/fleet', headers=alice).get_json()
    assert body['tag_presets'] == ['遊戲幣', '現金']
    url = f"/player/fleet/{body['data'][0]['_id']}"
    assert client.put(url, json={'unit_tags': [[['x']]]},
                      headers=alice).status_code == 400, '格式錯（巢狀）'
    assert client.put(url, json={'unit_tags': [['遊戲幣', ' 遊戲幣 '], [], ['現金', '公會  贈品'], ['多的']]},
                      headers=alice).status_code == 200
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['unit_tags'] == [['遊戲幣'], [], ['現金', '公會 贈品']], '去重、壓空白、超過數量的截掉'
    # 刪第 1 艘：後面的往前補
    assert client.delete(f'{url}/units/1', headers=alice).status_code == 200
    assert get_db()['fleet'].find_one({'vehicle_uuid': 'v-avenger'})['unit_tags'] == [[], ['現金', '公會 贈品']]
    client.put(url, json={'quantity': 1}, headers=alice)
    assert get_db()['fleet'].find_one({'vehicle_uuid': 'v-avenger'})['unit_tags'] == []
    for bad in ('nope', [['x' * 21]], [[str(i) for i in range(9)]]):
        assert client.put(url, json={'unit_tags': bad}, headers=alice).status_code == 400, bad
    # 不公開：查詢持有、後台列表都沒有
    client.put(url, json={'unit_tags': [['現金']]}, headers=alice)
    group = next(g for g in client.get('/player/fleet/holders', headers=bob).get_json()['data']
                 if g['vehicle_uuid'] == 'v-avenger')
    assert 'unit_tags' not in group['holders'][0]
    assert 'unit_tags' not in client.get('/item/fleet', headers=auth_headers).get_json()['data'][0]
    assert client.put(url, json={'unit_tags': []}, headers=bob).status_code == 404


def test_player_fleet_batch_tags(client, alice, bob, seed_vehicles):
    """勾選設定標籤：勾選的每筆、每一艘都加上／移除同一個標籤，其他標籤不動；只動自己的；標籤滿了的那艘跳過。"""
    _bulk(client, alice, ['v-avenger', 'v-nox'])
    rows = {r['vehicle_uuid']: r for r in client.get('/player/fleet', headers=alice).get_json()['data']}
    av, nox = rows['v-avenger']['_id'], rows['v-nox']['_id']
    client.put(f'/player/fleet/{av}', json={'quantity': 2, 'unit_tags': [['現金'], [str(i) for i in range(8)]]}, headers=alice)
    res = client.post('/player/fleet/tags', json={'ids': [av, nox], 'tag': ' 公會  贈品 ', 'action': 'add'}, headers=alice)
    assert res.status_code == 200
    data = res.get_json()['data']
    assert data['updated'] == 2 and data['full'] == 1, '第 2 艘已經 8 個標籤，跳過'
    assert data['unit_tags'][av][0] == ['現金', '公會 贈品'] and len(data['unit_tags'][av][1]) == 8
    assert data['unit_tags'][nox] == [['公會 贈品']]
    # 再加一次：沒有變動
    again = client.post('/player/fleet/tags', json={'ids': [nox], 'tag': '公會 贈品', 'action': 'add'}, headers=alice).get_json()['data']
    assert again['updated'] == 0
    # 移除：其他標籤留著
    client.post('/player/fleet/tags', json={'ids': [av, nox], 'tag': '公會 贈品', 'action': 'remove'}, headers=alice)
    rows = {r['vehicle_uuid']: r for r in client.get('/player/fleet', headers=alice).get_json()['data']}
    assert rows['v-avenger']['unit_tags'][0] == ['現金'] and rows['v-nox']['unit_tags'] == []
    # 別人的：不動也不報錯
    assert client.post('/player/fleet/tags', json={'ids': [av], 'tag': 'x', 'action': 'add'}, headers=bob).get_json()['data']['updated'] == 0
    for bad in ({'ids': [av], 'tag': '', 'action': 'add'}, {'ids': [av], 'tag': 'x', 'action': 'set'},
                {'ids': [], 'tag': 'x', 'action': 'add'}, {'ids': ['bad-id'], 'tag': 'x', 'action': 'add'},
                {'ids': [av], 'tag': 'x' * 21, 'action': 'add'}):
        assert client.post('/player/fleet/tags', json=bad, headers=alice).status_code == 400, bad


def test_vehicle_list_feature_filters(client, alice, seed_vehicles):
    """資料庫 › 艦船：維克洛可換、官網商店販售中、有借用船、有貨物網格／配裝資料、我已擁有／未擁有。"""
    from src.models import vehicle_features
    vehicle_features.clear_caches()
    db = get_db()
    db['wikelo_trades'].insert_one({'_id': 't1', 'is_current': True, 'reward_uuids': ['v-cutlass', 'item-x']})
    db['cargo_grid_master'].insert_one({'_id': 'g1', 'is_current': True, 'vehicle_uuids': ['v-hammerhead']})
    db['ship_loadout_master'].insert_one({'_id': 'other-id', 'is_current': True, 'class_name': 'avenger_stalker'})

    def ids(qs, headers=None):
        body = client.get(f'/item/vehicles?limit=100&{qs}', headers=headers or {}).get_json()
        return {r['_id'] for r in body['data']}

    assert ids('acquire=wikelo') == {'v-cutlass'}
    assert ids('feature=cargo_grid') == {'v-hammerhead'}
    assert ids('feature=loadout') == {'v-avenger'}, 'class_name 對得到也算'
    assert ids('feature=cargo_grid&feature=loadout') == {'v-hammerhead', 'v-avenger'}, '同一欄位取聯集'
    assert ids('acquire=wikelo&feature=loadout') == set(), '欄位之間取交集'
    _bulk(client, alice, ['v-avenger', 'v-nox'])
    assert ids('owned=1', alice) == {'v-avenger', 'v-nox'}
    assert 'v-avenger' not in ids('owned=0', alice) and 'v-cutlass' in ids('owned=0', alice)
    assert 'v-cutlass' in ids('owned=1'), '沒登入忽略 owned'
    assert ids('acquire=store') == set() and ids('feature=loaner') == set(), '沒有商店／借用船資料'
    # 官網商店：RSI 商店的船對到載具主檔、正在上架
    from datetime import datetime
    db['rsi_ships'].insert_one({'_id': 7, 'name': 'Nox', 'manufacturer': 'Aopoa', 'msrp': 45, 'vehicle_uuid': 'v-nox',
                                'is_current': True})
    db['ccu_offers'].insert_one({'_id': 'ship:1:7', 'kind': 'ship', 'sku_id': 1, 'ship_rsi_id': 7, 'vehicle_uuid': 'v-nox',
                                 'price': 45, 'is_current': True, 'store_confirmed': True,
                                 'periods': [{'start': datetime(2026, 12, 1), 'end': None}]})
    vehicle_features.clear_caches()
    assert ids('acquire=store') == {'v-nox'}
    # 借用船清單：Hammerhead 附借用船
    db['ship_loaners'].insert_one({'_id': 'hammerhead', 'ship': 'Hammerhead', 'names': [['Hammerhead', False]],
                                   'loaners': ['Cutlass Black'], 'is_current': True})
    vehicle_features.clear_caches()
    assert ids('feature=loaner') == {'v-hammerhead'}
    # 我的艦隊每筆也帶 features（前端在自己的艦隊裡篩）
    mine = {r['vehicle_uuid']: r['vehicle']['features'] for r in client.get('/player/fleet', headers=alice).get_json()['data']}
    assert mine == {'v-avenger': ['loadout'], 'v-nox': ['store']}


def test_supplement_vehicle_usable_everywhere(client, alice):
    """解包補上的船（沒有 raw、slug、web_url、cargo_grids、圖片、售價）：列表、篩選選項、明細數值、價格、艦隊登記都不出錯。"""
    from src import source_merge
    db = get_db()
    db['ship_loadout_master'].insert_one({'_id': 'n-hm6', 'name': 'Anvil HM6 Auxilia', 'class_name': 'ANVL_HM6_Auxilia',
                                          'manufacturer': 'ANVL', 'manufacturer_name': 'Anvil Aerospace', 'is_current': True,
                                          'is_spaceship': True, 'cargo': 12, 'crew': 2, 'mass': 9000, 'size': 3,
                                          'career': 'Support', 'role': 'Medical'})
    source_merge.run(['vehicles'])
    rows = client.get('/item/vehicles?q=HM6&with_prices=1').get_json()['data']
    assert [r['_id'] for r in rows] == ['n-hm6'] and rows[0]['name'] == 'HM6 Auxilia'
    assert client.get('/item/vehicles/facets').status_code == 200
    assert client.get('/item/vehicles/n-hm6/stats').status_code in (200, 404)
    assert client.get('/item/vehicles/n-hm6/prices').status_code == 200
    assert client.get('/item/sources/vehicle/n-hm6').status_code == 200
    body = _bulk(client, alice, ['n-hm6']).get_json()
    assert body['success'] and body['added'] == 1, body
    fleet = client.get('/player/fleet', headers=alice).get_json()['data']
    assert fleet[0]['vehicle']['name'] == 'HM6 Auxilia'


def test_bulk_register_with_tags(client, alice, seed_vehicles):
    """登記船艦時一起設定標籤：每一艘都加上；格式不對整批不登記。"""
    body = _bulk(client, alice, ['v-avenger'], quantity=2, tags=['遊戲幣', ' 公會  贈品 ', '遊戲幣']).get_json()
    assert body['success'] and body['added'] == 1
    row = client.get('/player/fleet', headers=alice).get_json()['data'][0]
    assert row['unit_tags'] == [['遊戲幣', '公會 贈品'], ['遊戲幣', '公會 贈品']]
    assert _bulk(client, alice, ['v-cyclone'], tags='nope').status_code == 400
    assert _bulk(client, alice, ['v-cyclone'], tags=['x' * 21]).status_code == 400
    assert get_db()['fleet'].count_documents({'vehicle_uuid': 'v-cyclone'}) == 0
    assert _bulk(client, alice, ['v-cyclone'], tags=[]).get_json()['added'] == 1, '空的＝不加標籤'


def test_player_facets_skip_hidden_vehicles(client, alice, auth_headers, seed_vehicles):
    """玩家頁的篩選選項不出現「不顯示」的船才有的值（廠商、尺寸…）；後台照樣看得到全部。"""
    get_db().vehicle_master.update_one({'_id': 'v-cyclone'}, {'$set': {'player_visible': False}})
    player = {m['value'] for m in client.get('/item/vehicles/facets', headers=alice).get_json()['data']['manufacturers']}
    admin = {m['value'] for m in client.get('/item/vehicles/facets', headers=auth_headers).get_json()['data']['manufacturers']}
    assert 'TMBL' in admin and 'TMBL' not in player


def test_holders_more_filters(client, alice, bob, seeded_fleets):
    """查詢持有資訊的細項條件：玩家多選、我有／我沒有、公開 Discord、人數與艘數範圍、識別名稱、配件網址、船艦條件。"""
    def ids(headers=alice, **params):
        return {g['vehicle_uuid'] for g in _holders(client, headers, **params)}
    every = {'v-avenger', 'v-cyclone', 'v-cutlass'}
    assert ids(player_id=['AlicePilot', 'BobHauler']) == every and ids(player_id='Nobody') == set()
    assert ids(mine=1) == {'v-avenger', 'v-cyclone'} and ids(mine=0) == {'v-cutlass'}
    assert ids(headers=bob, mine=0, type='ground') == {'v-cyclone'} and ids(mine=1, manufacturer_code='DRAK') == set()
    # 只有 Alice 公開 Discord；同時選 Bob 就沒有人符合
    assert ids(discord=1) == {'v-avenger', 'v-cyclone'} and ids(discord=1, player_id='BobHauler') == set()
    assert ids(holders_min=2) == {'v-avenger'} and ids(holders_max=1) == {'v-cyclone', 'v-cutlass'}
    assert ids(qty_min=2, qty_max=2) == {'v-cyclone'}
    # 識別名稱；有公開配件網址（不公開的不算，查不出誰有私人網址）
    db = get_db()
    db['fleet'].update_one({'vehicle_uuid': 'v-cutlass'}, {'$set': {
        'unit_names': ['Red Baron'], 'unit_loadouts': [[{'url': 'https://x', 'private': True}]]}})
    db['fleet'].update_one({'vehicle_uuid': 'v-cyclone'}, {'$set': {'unit_loadouts': [[{'url': 'https://y'}]]}})
    assert ids(unit_name='baron') == {'v-cutlass'} and ids(has_links=1) == {'v-cyclone'}
    # 跟資料庫 › 艦船同一套：貨艙、取得方式
    db['vehicle_master'].update_one({'_id': 'v-cutlass'}, {'$set': {'cargo_capacity_scu': 46, 'msrp': 110}})
    assert ids(scu_min=40) == {'v-cutlass'} and ids(usd_max=50) == set() and ids(acquire='buy') == set()
