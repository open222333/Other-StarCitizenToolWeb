"""物品資料：列表篩選、選項、UEX 買賣價、說明數值、玩家頁面顯示（app/item/view.py、
src/models/item.py 的 list_all／facets、src/models/uex_item_price.py）。"""
import pytest

from src.models import visibility
from src.models.player import Player
from src.mongo import get_db

ITEMS = [
    {'_id': 'a', 'name': 'Arrowhead Sniper Rifle', 'name_lower': 'arrowhead sniper rifle', 'name_zh': '箭頭狙擊步槍',
     'class_name': 'KLWE_SniperRifle_01', 'type': 'WeaponPersonal', 'sub_type': 'Sniper', 'size': 3, 'grade': 1,
     'manufacturer_code': 'KLWE', 'manufacturer_name': 'Klaus & Werner', 'is_current': True,
     'raw': {'description_data': [{'name': 'Item Type', 'value': 'Sniper Rifle'},
                                  {'name': 'Magazine Size', 'value': '5'}, {'name': 'Empty', 'value': ''}]},
     'description_en': 'A long rifle.'},
    {'_id': 'b', 'name': 'Bracer Cooler', 'name_lower': 'bracer cooler', 'class_name': 'COOL_Bracer',
     'type': 'Cooler', 'size': 1, 'grade': 3, 'manufacturer_code': 'JUST', 'manufacturer_name': 'Juno Starwerk',
     'item_class': 'Military', '_source': 'vehicle-items', 'is_current': True},
    {'_id': 'c', 'name': 'PLACEHOLDER Gun', 'name_lower': 'placeholder gun', 'class_name': 'test_gun',
     'type': 'WeaponPersonal', 'size': 1, 'is_current': True},
    {'_id': 'old', 'name': 'Old Cooler', 'name_lower': 'old cooler', 'type': 'Cooler', 'is_current': False},
]


@pytest.fixture
def items():
    db = get_db()
    db['item_master'].insert_many([dict(i) for i in ITEMS])
    db['uex_items'].insert_many([{'_id': '7', 'id': 7, 'wiki_uuid': 'a'}, {'_id': '8', 'id': 8, 'wiki_uuid': 'b'}])
    db['uex_terminals'].insert_many([
        {'_id': '10', 'id': 10, 'name': 'Center Mass - Area18', 'star_system_name': 'Stanton',
         'planet_name': 'ArcCorp', 'city_name': 'Area18'},
        {'_id': '11', 'id': 11, 'name': 'Port Tressler Shop', 'star_system_name': 'Stanton',
         'planet_name': 'microTech', 'space_station_name': 'Port Tressler'},
    ])
    db['uex_items_prices'].insert_many([
        {'_id': '7:10', 'id_item': 7, 'id_terminal': 10, 'price_buy': 9000, 'price_sell': 0, 'date_modified': 1},
        {'_id': '7:11', 'id_item': 7, 'id_terminal': 11, 'price_buy': 8500, 'price_sell': 4000},
        {'_id': '8:11', 'id_item': 8, 'id_terminal': 11, 'price_buy': 0, 'price_sell': 300},
    ])
    visibility.apply('items')


@pytest.fixture
def player_headers(client):
    Player.create(player_name='Pilot', star_citizen_id='Pilot', password='pw-123456')
    token = client.post('/player/login', json={'star_citizen_id': 'Pilot', 'password': 'pw-123456'}).get_json()['token']
    return {'Authorization': f'Bearer {token}'}


def _ids(client, headers, qs=''):
    body = client.get(f'/item/?{qs}', headers=headers).get_json()
    assert body['success'] is True
    return [r['_id'] for r in body['data']]


def test_list_filters(client, auth_headers, items):
    assert _ids(client, auth_headers) == ['a', 'b', 'c'], '只列現行物品'
    assert _ids(client, auth_headers, 'q=狙擊') == ['a']
    assert _ids(client, auth_headers, 'q=sniper') == ['a']
    assert _ids(client, auth_headers, 'q=cool_') == ['b'], 'class name 也比對'
    assert _ids(client, auth_headers, 'type=Cooler&type=WeaponPersonal&size=3') == ['a']
    assert _ids(client, auth_headers, 'manufacturer_code=JUST') == ['b']
    assert _ids(client, auth_headers, 'grade=3') == ['b']
    assert _ids(client, auth_headers, 'acquire=buy') == ['a']
    assert _ids(client, auth_headers, 'acquire=sell') == ['a', 'b']
    assert _ids(client, auth_headers, 'sort_by=size&sort_dir=desc') == ['a', 'b', 'c']
    assert _ids(client, auth_headers, 'player_visible=0') == ['c'], '佔位名稱自動不顯示'
    assert _ids(client, auth_headers, 'source=vehicle') == ['b'], '飛船組件'
    assert _ids(client, auth_headers, 'source=personal') == ['a', 'c']
    assert _ids(client, auth_headers, 'item_class=Military') == ['b']


def test_list_with_prices_and_facets(client, auth_headers, items):
    rows = {r['_id']: r for r in client.get('/item/?with_prices=1', headers=auth_headers).get_json()['data']}
    assert rows['a']['uex_price'] == {'buy_min': 8500, 'buy_count': 2, 'sell_max': 4000, 'sell_count': 1}
    assert rows['b']['uex_price'] == {'buy_min': None, 'buy_count': 0, 'sell_max': 300, 'sell_count': 1}
    assert rows['c']['uex_price'] is None
    facets = client.get('/item/facets', headers=auth_headers).get_json()['data']
    assert facets['types'] == ['Cooler', 'WeaponPersonal']
    assert facets['manufacturers'] == [{'value': 'JUST', 'label': 'Juno Starwerk（JUST）'},
                                       {'value': 'KLWE', 'label': 'Klaus & Werner（KLWE）'}]
    assert facets['sizes'] == [1, 3] and facets['grades'] == [1, 3]
    assert facets['item_classes'] == ['Military']


def test_player_sees_visible_only(client, player_headers, items):
    assert _ids(client, player_headers) == ['a', 'b']
    assert _ids(client, player_headers, 'player_visible=0') == ['a', 'b'], '玩家不能看不顯示的'


def test_uex_prices_and_stats(client, player_headers, items):
    body = client.get('/item/a/uex-prices', headers=player_headers).get_json()
    assert body['source'] == 'uex'
    assert [r['price'] for r in body['data']['buy']] == [8500, 9000], '由便宜到貴'
    assert body['data']['buy'][1]['terminal']['place'] == 'Area18'
    assert [r['price'] for r in body['data']['sell']] == [4000]
    empty = client.get('/item/c/uex-prices', headers=player_headers).get_json()
    assert empty['data'] == {'buy': [], 'sell': []} and empty['source'] is None
    detail = client.get('/item/a?with_stats=1', headers=player_headers).get_json()['data']
    assert detail['stats'] == [{'name': 'Item Type', 'value': 'Sniper Rifle'}, {'name': 'Magazine Size', 'value': '5'}]
    assert detail['description'] == 'A long rifle.' and 'raw' not in detail


def test_uex_prices_falls_back_to_wiki(client, auth_headers):
    get_db()['item_master'].insert_one({'_id': 'w', 'name': 'W', 'is_current': True, 'raw': {'uex_prices': {
        'purchase': [{'price_buy': 120, 'terminal_name': 'Shop', 'starmap_location': {'name': 'Lorville'}}]}}})
    body = client.get('/item/w/uex-prices', headers=auth_headers).get_json()
    assert body['source'] == 'wiki' and body['data']['buy'][0]['terminal']['place'] == 'Lorville'


def test_wiki_fallback_location_path_and_loadout_price(client, auth_headers):
    """Wiki 內嵌的購買價：地點帶星系／行星、更新時間換成 unix 秒；配裝模擬的「可購買／最低價」也看它
    （UEX 價格表沒有購買價時，雷達、飛彈很多只有內嵌的）。"""
    from src.models import loadout, uex_item_price
    get_db()['item_master'].insert_one({'_id': 'rad', 'name': 'Radar', 'is_current': True, 'raw': {'uex_prices': {
        'purchase': [{'price_buy': 900, 'terminal_id': 114, 'terminal_name': "Dumper's Area 18",
                      'date_updated': '2026-12-19T07:49:12+00:00',
                      'starmap_location': {'name': 'Area18', 'parent_name': 'ArcCorp', 'star_system_name': 'Stanton'}},
                     {'price_buy': 700, 'terminal_name': 'Platinum Bay', 'starmap_location': {'name': 'Port Tressler'}},
                     {'price_buy': 0, 'terminal_name': 'Free'}]}}})
    buy = client.get('/item/rad/uex-prices', headers=auth_headers).get_json()['data']['buy']
    assert [b['price'] for b in buy] == [700, 900]
    t = buy[1]['terminal']
    assert t['location'] == ['Stanton', 'ArcCorp', 'Area18'] and t['planet'] == 'ArcCorp' and t['id'] == '114'
    assert buy[1]['date_modified'] == 1797666552 and buy[0]['date_modified'] is None
    assert uex_item_price.buy_summary_map(['rad', 'nope']) == {'rad': {'buy_min': 700, 'buy_count': 2}}
    # 物品列表、願望清單、維克洛也一樣退回內嵌的（fallback）；不退回的照舊只看價格表
    row = uex_item_price.attach_summaries([{'_id': 'rad'}], fallback=True)[0]['uex_price']
    assert row['buy_min'] == 700 and row['buy_source'] == 'wiki'
    assert uex_item_price.attach_summaries([{'_id': 'rad'}])[0]['uex_price'] is None
    rows = loadout.annotate([{'id': 'rad'}, {'id': 'nope'}])
    assert (rows[0]['price'], rows[0]['buyable']) == (700, True) and (rows[1]['price'], rows[1]['buyable']) == (None, False)


def test_visibility_toggle_items(client, auth_headers, items):
    res = client.put('/item/visibility/items/c', json={'player_visible': True}, headers=auth_headers)
    assert res.status_code == 200 and res.get_json()['data']['player_visible'] is True


def test_item_type_translations(client, seed_translations):
    """物品類型／子類型中文：遊戲 key item_Type<代碼>／item_SubType<代碼>；沒有就退回藍圖類型的人工條目。"""
    seed_translations({
        'item_TypeWeaponPersonal': ('Personal Weapon', '個人武器'),
        'item_SubTypeSniper': ('Sniper', '狙擊'),
        'item_TypeFlightController,P': ('Flight Controller', '引擎'),
        'item_SubTypeBombRack,P': ('Bomb Rack', '炸彈架'),
    })
    from src.sc_zh import item_sub_type_zh, item_type_zh
    assert item_type_zh('WeaponPersonal') == '個人武器'
    assert item_type_zh('Cooler') == '散熱器', '退回藍圖類型的人工條目'
    assert item_type_zh('FlightController') == '引擎', '遊戲 key 尾巴多了 ,P'
    assert item_type_zh('SeatAccess') == '座椅出入口', '翻譯包沒有的內部類型用人工條目'
    assert item_sub_type_zh('BombRack') == '炸彈架'
    assert item_sub_type_zh('MidRangeRadar') == '中程雷達'
    assert item_sub_type_zh('Sniper') == '狙擊' and item_sub_type_zh('UNDEFINED') is None
    body = client.get('/item/translations?domain=item_type&text=WeaponPersonal&text=Nope').get_json()
    assert body['data'] == {'WeaponPersonal': '個人武器', 'Nope': ''} or body['data'].get('WeaponPersonal') == '個人武器'


def test_builtin_parts_hidden_and_type_options(client, auth_headers, player_headers, items):
    """船體內建零件（依類型）自動不顯示；類型選單只列玩家看得到、且符合物品範圍的類型；玩家搜尋、比對也看不到。"""
    db = get_db()
    db['item_master'].insert_many([
        {'_id': 'tank', 'name': 'Internal Tank', 'name_lower': 'internal tank', 'type': 'FuelTank',
         '_source': 'vehicle-items', 'is_current': True},
        {'_id': 'tur', 'name': 'Remote Turret', 'name_lower': 'remote turret', 'type': 'Turret',
         '_source': 'vehicle-items', 'is_current': True},
    ])
    visibility.apply('items')
    assert db['item_master'].find_one({'_id': 'tank'})['player_hidden_reason'] == '船體內建零件（FuelTank）'
    assert visibility.auto_reason('items', {'name': 'Bracer', 'type': 'Cooler'}) is None
    assert visibility.auto_reason('items', {'name': 'Aegis Sabre - Decoy Launcher', 'type': 'WeaponDefensive'})

    player_types = client.get('/item/types', headers=player_headers).get_json()['data']
    assert player_types == ['Cooler', 'WeaponPersonal'], '佔位物品、內建零件的類型不列'
    assert 'FuelTank' in client.get('/item/types', headers=auth_headers).get_json()['data'], '後台照常看得到'
    facets = client.get('/item/facets?source=vehicle', headers=player_headers).get_json()['data']
    assert facets['types'] == ['Cooler']
    assert client.get('/item/facets?source=personal', headers=player_headers).get_json()['data']['types'] == ['WeaponPersonal']

    assert client.get('/item/search?q=internal', headers=player_headers).get_json()['data'] == []
    assert [r['_id'] for r in client.get('/item/search?q=internal', headers=auth_headers).get_json()['data']] == ['tank']
    got = client.post('/item/match', json={'names': ['Remote Turret']}, headers=player_headers).get_json()['data'][0]
    assert got['item'] is None and got['candidates'] == []


def test_type_with_sub_type_filter(client, auth_headers, items):
    """類型可以細分到子類型（「類型/子類型」），跟整個類型混著帶取聯集；/item/types?with_sub=1 列出子類型。"""
    assert _ids(client, auth_headers, 'type=WeaponPersonal/Sniper') == ['a']
    assert _ids(client, auth_headers, 'type=WeaponPersonal/Sniper&type=Cooler') == ['a', 'b']
    assert _ids(client, auth_headers, 'type=WeaponPersonal/Pistol') == []
    assert _ids(client, auth_headers, 'type=WeaponPersonal') == ['a', 'c']
    tree = client.get('/item/types?with_sub=1', headers=auth_headers).get_json()['data']
    assert {'type': 'WeaponPersonal', 'sub_types': ['Sniper']} in tree
    assert {'type': 'Cooler', 'sub_types': []} in tree
    assert 'Cooler' in client.get('/item/types', headers=auth_headers).get_json()['data']


def test_name_search_matches_word_start(client, auth_headers, items):
    """英文名稱、class name 只比字首：LL 找得到 Delta LL，找不到字中間有 ll 的（Telescopic、Collector）。"""
    get_db()['item_master'].insert_many([
        {'_id': 'd', 'name': 'Delta LL (1x Reflex)', 'name_lower': 'delta ll (1x reflex)', 'class_name': 'optics_delta_ll',
         'type': 'WeaponAttachment', 'is_current': True},
        {'_id': 'e', 'name': 'FarSight "Snow Camo" (8x Telescopic)', 'name_lower': 'farsight "snow camo" (8x telescopic)',
         'class_name': 'optics_collector_farsight', 'type': 'WeaponAttachment', 'is_current': True},
    ])
    assert _ids(client, auth_headers, 'q=LL') == ['d']
    assert _ids(client, auth_headers, 'q=tele') == ['e']
    # 多個關鍵字都要符合、順序不拘；前後標點會去掉
    assert _ids(client, auth_headers, 'q=ll delta') == ['d']
    assert _ids(client, auth_headers, 'q="snow camo"') == ['e']
    assert _ids(client, auth_headers, 'q=delta tele') == []
    # 字首找不到才放寬成任意位置，回 match=loose 讓前端提示
    body = client.get('/item/?q=lescopic', headers=auth_headers).get_json()
    assert [r['_id'] for r in body['data']] == ['e'] and body['match'] == 'loose'
    assert client.get('/item/?q=LL', headers=auth_headers).get_json()['match'] == 'strict'


def test_name_search_relevance_order(client, auth_headers, items):
    """沒指定排序時依相符程度：名稱完全相同 → 開頭符合 → 字首符合 → 只在 class name；指定排序就照排序。"""
    get_db()['item_master'].insert_many([
        {'_id': 'x1', 'name': 'Gemini Arrow Edition', 'name_lower': 'gemini arrow edition', 'type': 'X', 'is_current': True},
        {'_id': 'x2', 'name': 'Arrow', 'name_lower': 'arrow', 'type': 'X', 'is_current': True},
        {'_id': 'x3', 'name': 'Zeta', 'name_lower': 'zeta', 'class_name': 'arrow_zeta', 'type': 'X', 'is_current': True},
    ])
    assert _ids(client, auth_headers, 'q=arrow&type=X') == ['x2', 'x1', 'x3']
    assert _ids(client, auth_headers, 'q=arrow&type=X&sort_by=name&sort_dir=desc') == ['x3', 'x1', 'x2']


def test_player_item_facets_skip_placeholder_manufacturer(client, auth_headers, player_headers):
    """玩家頁物品「廠商」選項：名稱是佔位文字的廠商不列（跟艦船一樣），後台照列。"""
    get_db()['item_master'].insert_many([
        {'_id': 'a', 'name': 'Bracer', 'name_lower': 'bracer', 'type': 'Cooler', 'is_current': True,
         'manufacturer_code': 'ACOM', 'manufacturer_name': 'ACOM', 'player_visible': True},
        {'_id': 'b', 'name': 'Odd', 'name_lower': 'odd', 'type': 'Cooler', 'is_current': True,
         'manufacturer_code': 'PH', 'manufacturer_name': '<= PLACEHOLDER =>', 'player_visible': True},
    ])
    codes = lambda h: {m['value'] for m in client.get('/item/facets', headers=h).get_json()['data']['manufacturers']}  # noqa: E731
    assert codes(player_headers) == {'ACOM'} and codes(auth_headers) == {'ACOM', 'PH'}


def test_sub_type_filter_in_match_and_blueprints(client, auth_headers, items):
    """貼上清單比對、藍圖列表的類型條件也支援「類型/子類型」；藍圖類型樹只有一種子類型的不細分。"""
    def match(types):
        got = client.post('/item/match', json={'names': ['Sniper X'], 'types': types}, headers=auth_headers)
        return got.get_json()['data'][0]['item']
    get_db()['item_master'].insert_one({'_id': 'sx', 'name': 'Sniper X', 'name_lower': 'sniper x', 'type': 'WeaponPersonal',
                                        'sub_type': 'Sniper', 'is_current': True})
    assert match(['WeaponPersonal/Sniper'])['_id'] == 'sx'
    assert match(['WeaponPersonal'])['_id'] == 'sx'
    assert match(['WeaponPersonal/Pistol']) is None

    get_db()['blueprint_master'].insert_many([
        {'_id': f'b-{sub}-{t}', 'name': f'{t} {sub}', 'output_type': t, 'output_sub_type': sub, 'is_current': True}
        for t, sub in [('Char_Armor_Helmet', 'Heavy'), ('Char_Armor_Helmet', 'Light'), ('WeaponGun', 'Gun')]])
    tree = client.get('/blueprint/master/types?with_sub=1', headers=auth_headers).get_json()['data']
    assert tree == [{'type': 'Char_Armor_Helmet', 'sub_types': ['Heavy', 'Light']}, {'type': 'WeaponGun', 'sub_types': []}]
    rows = client.get('/blueprint/master?output_type=Char_Armor_Helmet/Heavy&output_type=WeaponGun', headers=auth_headers).get_json()['data']
    assert {r['_id'] for r in rows} == {'b-Heavy-Char_Armor_Helmet', 'b-Gun-WeaponGun'}
    from src.models.item import BlueprintMaster
    assert BlueprintMaster.uuids_of_type(['Char_Armor_Helmet/Light']) == ['b-Light-Char_Armor_Helmet']


def test_buy_area_filter(client, auth_headers, items):
    """購買地點篩選（星系／行星／地點）：同一個終端要全部符合；價格只算所選地點；Wiki 內嵌購買價的也算。"""
    db = get_db()
    db['item_master_raw'].insert_many([
        # b 價格表只有收購價：購買地點看內嵌的，終端查得到時用 uex_terminals 的地點名稱
        {'_id': 'b', 'raw': {'uex_prices': {'purchase': [
            {'price_buy': 500, 'terminal_id': 10, 'terminal_name': 'CM', 'starmap_location': {'name': 'Area 18', 'star_system_name': 'Stanton'}},
            {'price_buy': 450, 'terminal_name': 'Ruin', 'starmap_location': {'name': 'Ruin Station', 'star_system_name': 'Pyro', 'parent_name': 'Pyro VI'}}]}}},
        # a 價格表已有購買價：內嵌的不看
        {'_id': 'a', 'raw': {'uex_prices': {'purchase': [
            {'price_buy': 1, 'starmap_location': {'name': 'Ruin Station', 'star_system_name': 'Pyro', 'parent_name': 'Pyro VI'}}]}}},
    ])
    areas = client.get('/item/buy-areas', headers=auth_headers).get_json()['data']
    assert areas == [{'system': 'Pyro', 'planet': 'Pyro VI', 'place': 'Ruin Station'},
                     {'system': 'Stanton', 'planet': 'ArcCorp', 'place': 'Area18'},
                     {'system': 'Stanton', 'planet': 'microTech', 'place': 'Port Tressler'}]
    assert _ids(client, auth_headers, 'buy_system=Stanton') == ['a', 'b']
    assert _ids(client, auth_headers, 'buy_system=Pyro') == ['b']
    assert _ids(client, auth_headers, 'buy_planet=microTech') == ['a']
    assert _ids(client, auth_headers, 'buy_system=Stanton&buy_only=1') == ['a'], 'b 在 Pyro 也有賣'
    assert _ids(client, auth_headers, 'buy_place=Area18&buy_place=Ruin Station') == ['a', 'b']
    assert _ids(client, auth_headers, 'buy_planet=microTech&buy_place=Area18') == [], '要同一個終端符合'
    assert _ids(client, auth_headers, 'buy_place=Area18&type=Cooler') == ['b']
    assert _ids(client, auth_headers, 'acquire=buy') == ['a', 'b'], '只有內嵌購買價的也算買得到'
    rows = {r['_id']: r['uex_price'] for r in client.get('/item/?buy_place=Area18&with_prices=1', headers=auth_headers).get_json()['data']}
    assert (rows['a']['buy_min'], rows['a']['buy_count']) == (9000, 1), '只算 Area18（全部最低是 8500）'
    assert rows['b']['buy_min'] == 500

    def order(qs):
        return [r['_id'] for r in client.get(f'/item/?sort_by=buy_min&{qs}', headers=auth_headers).get_json()['data']]
    # 依最低價排序（a 8500、b 450，其他沒有價格排最後）；選了地點就依那裡的
    assert order('sort_dir=asc')[:2] == ['b', 'a'] and order('sort_dir=desc')[:2] == ['a', 'b']
    assert order('sort_dir=desc&limit=1&offset=1') == ['b'] and order('buy_place=Port Tressler') == ['a']
    detail = client.get('/item/b/uex-prices', headers=auth_headers).get_json()
    assert [r['price'] for r in detail['data']['buy']] == [450, 500] and [r['price'] for r in detail['data']['sell']] == [300]
    # 只賣「玩家頁面不顯示」物品的地點：玩家端選項不列、後台照列
    db['item_master'].update_one({'_id': 'b'}, {'$set': {'player_visible': False}})
    assert 'Ruin Station' not in {a['place'] for a in client.get('/item/buy-areas').get_json()['data']}
    assert 'Ruin Station' in {a['place'] for a in client.get('/item/buy-areas', headers=auth_headers).get_json()['data']}
