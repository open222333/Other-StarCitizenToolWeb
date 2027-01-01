"""UEX 載具遊戲內購買價／租船價（src/models/uex_vehicle_price.py、API）。"""
from src.models import uex_vehicle_price as P
from src.mongo import get_db


def _seed(db):
    db['vehicle_master'].insert_many([
        {'_id': 'uuid-cutlass', 'name': 'Cutlass Black', 'name_lower': 'cutlass black', 'manufacturer_name': 'Drake Interplanetary',
         'is_current': True, 'is_spaceship': True, 'msrp': 110},
        {'_id': 'uuid-aurora', 'name': 'Aurora MR', 'name_lower': 'aurora mr', 'manufacturer_name': 'Roberts Space Industries',
         'is_current': True, 'is_spaceship': True},
        {'_id': 'uuid-nox', 'name': 'Nox', 'name_lower': 'nox', 'is_current': True},
    ])
    db['uex_vehicles'].insert_many([
        {'_id': '1', 'id': 1, 'uuid': 'uuid-cutlass', 'name': 'Cutlass Black'},          # uuid 對得上
        {'_id': '2', 'id': 2, 'uuid': None, 'name': 'Aurora MR',
         'name_full': 'Roberts Space Industries Aurora MR'},                               # 用名稱對
        {'_id': '3', 'id': 3, 'name': 'Unknown Ship'},                                      # 對不到
    ])
    db['uex_terminals'].insert_many([
        {'_id': '10', 'id': 10, 'name': 'New Deal', 'star_system_name': 'Stanton', 'city_name': 'Lorville'},
        {'_id': '11', 'id': 11, 'name': 'Astro Armada', 'star_system_name': 'Stanton', 'city_name': 'Area18'},
        {'_id': '12', 'id': 12, 'name': 'Vantage Rentals', 'star_system_name': 'Stanton',
         'space_station_name': 'Everus Harbor'},
    ])
    db['uex_vehicles_purchases'].insert_many([
        {'_id': '1:10', 'id_vehicle': 1, 'id_terminal': 10, 'price_buy': 2_100_000, 'vehicle_name': 'Cutlass Black'},
        {'_id': '1:11', 'id_vehicle': 1, 'id_terminal': 11, 'price_buy': 1_950_000, 'vehicle_name': 'Cutlass Black'},
        {'_id': '2:11', 'id_vehicle': 2, 'id_terminal': 11, 'price_buy': 0, 'vehicle_name': 'Aurora MR'},
        {'_id': '3:11', 'id_vehicle': 3, 'id_terminal': 11, 'price_buy': 5, 'vehicle_name': 'Unknown Ship'},
    ])
    db['uex_vehicles_rentals'].insert_many([
        {'_id': '1:12', 'id_vehicle': 1, 'id_terminal': 12, 'price_rent': 90_000},
        {'_id': '2:12', 'id_vehicle': 2, 'id_terminal': 12, 'price_rent': 12_000},
    ])


def test_vehicle_links(app):
    _seed(get_db())
    assert P.vehicle_links() == {'1': 'uuid-cutlass', '2': 'uuid-aurora'}


def test_summary_map(app):
    _seed(get_db())
    s = P.summary_map()
    assert s['uuid-cutlass'] == {
        'buy_min': 1_950_000, 'buy_count': 2, 'buy_at': {'location': ['Stanton', 'Area18'], 'count': 1},
        'rent_min': 90_000, 'rent_count': 1}
    assert s['uuid-aurora'] == {'buy_min': None, 'buy_count': 0, 'buy_at': None, 'rent_min': 12_000, 'rent_count': 1}, \
        '買價 0 不算買得到'
    assert 'uuid-nox' not in s
    assert set(P.summary_map(['uuid-aurora'])) == {'uuid-aurora'}


def test_prices_for(app):
    _seed(get_db())
    data = P.prices_for('uuid-cutlass')
    assert [r['terminal']['name'] for r in data['purchase']] == ['Astro Armada', 'New Deal'], '由便宜到貴'
    assert data['purchase'][0]['terminal']['location'] == ['Stanton', 'Area18']
    assert data['rental'][0]['price'] == 90_000
    assert P.prices_for('uuid-nox') == {'purchase': [], 'rental': []}


def test_admin_list(app):
    _seed(get_db())
    rows, total = P.admin_list('purchase', q='cutlass')
    assert total == 2 and rows[0]['vehicle'] == {'uuid': 'uuid-cutlass', 'name': 'Cutlass Black'}
    rows, total = P.admin_list('purchase', q='unknown')
    assert total == 1 and rows[0]['vehicle'] is None, '對不到主檔的也要列出來，方便檢查'
    rows, total = P.admin_list('rental')
    assert total == 2
    try:
        P.admin_list('nope')
        assert False
    except ValueError:
        pass


def test_api(client, auth_headers, app):
    _seed(get_db())
    body = client.get('/item/vehicles?with_prices=1&limit=10', headers=auth_headers).get_json()
    by_id = {r['_id']: r for r in body['data']}
    assert by_id['uuid-cutlass']['uex_price']['buy_min'] == 1_950_000
    assert by_id['uuid-nox']['uex_price'] is None
    assert 'uex_price' not in client.get('/item/vehicles?limit=10', headers=auth_headers).get_json()['data'][0]
    body = client.get('/item/vehicles/uuid-aurora/prices', headers=auth_headers).get_json()
    assert body['data']['rental'][0]['price'] == 12_000
    body = client.get('/item/uex-vehicle-prices?kind=rental', headers=auth_headers).get_json()
    assert body['total'] == 2
    assert client.get('/item/uex-vehicle-prices?kind=x', headers=auth_headers).status_code == 400


def test_player_fleet_has_prices(client, app):
    _seed(get_db())
    client.post('/player/register', json={'nickname': 'abcd1234', 'star_citizen_id': 'abcd1234',
                                           'password': 'player-pw-123'})
    token = client.post('/player/login', json={'star_citizen_id': 'abcd1234',
                                                'password': 'player-pw-123'}).get_json()['token']
    headers = {'Authorization': f'Bearer {token}'}
    assert client.post('/player/fleet/bulk', json={'vehicle_uuids': ['uuid-cutlass'], 'quantity': 1},
                       headers=headers).status_code in (200, 201)
    rows = client.get('/player/fleet', headers=headers).get_json()['data']
    assert rows[0]['vehicle']['uex_price']['rent_min'] == 90_000
    assert rows[0]['vehicle']['msrp'] == 110
    assert rows[0]['auec_price'] is None, '沒選地點：前端用最低價'
    # 遊戲幣總價改用選的購買地點（New Deal 2,100,000，不是最低的 1,950,000）
    fid = rows[0]['_id']
    assert client.put(f'/player/fleet/{fid}', json={'auec_terminal': '10'}, headers=headers).status_code == 200
    row = client.get('/player/fleet', headers=headers).get_json()['data'][0]
    assert row['auec_terminal'] == '10' and row['auec_price'] == 2_100_000
    assert row['auec_at'] == {'location': ['Stanton', 'Lorville'], 'count': 1}
    # 選的地點不賣了 → None（前端退回最低價）；空字串清掉
    get_db()['uex_vehicles_purchases'].delete_one({'_id': '1:10'})
    assert client.get('/player/fleet', headers=headers).get_json()['data'][0]['auec_price'] is None
    assert client.put(f'/player/fleet/{fid}', json={'auec_terminal': ''}, headers=headers).status_code == 200
    assert client.get('/player/fleet', headers=headers).get_json()['data'][0]['auec_terminal'] is None


def test_acquire_filter(client, auth_headers, app):
    _seed(get_db())
    assert P.vehicle_ids_with(['buy']) == {'uuid-cutlass'}
    assert P.vehicle_ids_with(['rent']) == {'uuid-cutlass', 'uuid-aurora'}
    assert P.vehicle_ids_with(['nope']) == set()
    ids = lambda qs: sorted(r['_id'] for r in client.get(f'/item/vehicles?{qs}', headers=auth_headers)
                            .get_json()['data'])
    assert ids('acquire=buy') == ['uuid-cutlass']
    assert ids('acquire=rent') == ['uuid-aurora', 'uuid-cutlass']
    assert ids('acquire=buy&acquire=rent') == ['uuid-aurora', 'uuid-cutlass'], '多選取聯集'
    assert ids('acquire=rent&q=aurora') == ['uuid-aurora'], '跟關鍵字一起用'
    assert len(ids('acquire=bogus')) == 3, '不認得的值當作沒帶'


def test_price_and_cargo_range_filters(client, auth_headers, app):
    db = get_db()
    _seed(db)
    db['vehicle_master'].update_one({'_id': 'uuid-cutlass'}, {'$set': {'cargo_capacity_scu': 46}})
    db['vehicle_master'].update_one({'_id': 'uuid-aurora'}, {'$set': {'cargo_capacity_scu': 3, 'msrp': 25}})

    def ids(qs):
        body = client.get(f'/item/vehicles?limit=10&{qs}', headers=auth_headers).get_json()
        return {r['_id'] for r in body['data']}

    assert ids('usd_min=100') == {'uuid-cutlass'}
    assert ids('usd_max=50') == {'uuid-aurora'}
    assert ids('auec_max=2000000') == {'uuid-cutlass'}, '沒有遊戲內售價的不列'
    assert ids('auec_min=2000000') == set()
    assert ids('scu_min=10') == {'uuid-cutlass'}
    assert ids('scu_max=10&usd_min=1') == {'uuid-aurora'}
    assert ids('acquire=rent&auec_max=3000000') == {'uuid-cutlass'}
    assert ids('usd_min=abc') == {'uuid-cutlass', 'uuid-aurora', 'uuid-nox'}, '格式錯誤的參數忽略'


def test_price_sorts_and_rent_range(client, auth_headers, app):
    db = get_db()
    _seed(db)
    db['vehicle_master'].update_one({'_id': 'uuid-aurora'}, {'$set': {'msrp': 25}})

    def order(qs):
        body = client.get(f'/item/vehicles?limit=10&with_prices=1&{qs}', headers=auth_headers).get_json()
        return [r['_id'] for r in body['data']], body['total']

    assert order('sort_by=auec')[0] == ['uuid-cutlass', 'uuid-aurora', 'uuid-nox'], '沒有價格的排最後'
    assert order('sort_by=rent&sort_dir=desc')[0][:2] == ['uuid-cutlass', 'uuid-aurora']
    assert order('sort_by=msrp&sort_dir=desc')[0] == ['uuid-cutlass', 'uuid-aurora', 'uuid-nox']
    assert order('sort_by=msrp')[0] == ['uuid-aurora', 'uuid-cutlass', 'uuid-nox'], '升冪時沒有價格的也排最後'
    assert order('sort_by=auec_per_usd')[0][0] == 'uuid-cutlass'
    ids, total = order('sort_by=auec&limit=1&offset=1')
    assert total == 3
    assert order('rent_max=20000')[0] == ['uuid-aurora']


def test_wrong_uex_uuid_uses_name(app):
    """UEX 把 uuid 填成別艘的（Guardian MX 用了 Guardian QI 的 uuid）：名稱對得上另一艘時以名稱為準；
    名稱對不到的照 uuid；同名時用現行的那筆。"""
    from src.mongo import get_db
    from src.models import uex_vehicle_price as P
    from src.source_merge import _vehicle_sources
    db = get_db()
    db['vehicle_master'].insert_many([
        {'_id': 'old-mx', 'name': 'Guardian MX', 'is_current': False},
        {'_id': 'qi', 'name': 'Guardian QI', 'manufacturer_name': 'Mirai', 'is_current': True},
        {'_id': 'mx', 'name': 'Guardian MX', 'manufacturer_name': 'Mirai', 'is_current': True},
        {'_id': 'pr', 'name': 'Prowler', 'is_current': True},
    ])
    db['uex_vehicles'].insert_many([
        {'_id': '239', 'id': 239, 'uuid': 'qi', 'name': 'Guardian QI', 'name_full': 'Mirai Guardian QI', 'scu': 1},
        {'_id': '257', 'id': 257, 'uuid': 'qi', 'name': 'Guardian MX', 'name_full': 'Mirai Guardian MX', 'scu': 2},
        {'_id': '300', 'id': 300, 'uuid': 'pr', 'name': 'Prowler (renamed)', 'name_full': 'Esperia Prowler (renamed)'},
    ])
    db['uex_vehicles_purchases'].insert_one({'_id': '257:148', 'id_vehicle': 257, 'id_terminal': 148, 'price_buy': 7408800})
    assert P._vehicle_links() == {'239': 'qi', '257': 'mx', '300': 'pr'}
    assert set(P.summary_map()) == {'mx'}
    uex = _vehicle_sources(db)['uex']
    assert uex['qi']['cargo_capacity_scu'] == 1 and uex['mx']['cargo_capacity_scu'] == 2


def test_buy_area_filter(client, auth_headers, app):
    """艦船的購買地點篩選：購買價、價格範圍、排序都只算所選地點；只能租的地點不算。"""
    db = get_db()
    _seed(db)
    db['uex_vehicles_purchases'].insert_one({'_id': '2:10', 'id_vehicle': 2, 'id_terminal': 10, 'price_buy': 180_000})

    def rows(qs):
        return {r['_id']: r['uex_price'] for r in client.get(f'/item/vehicles?with_prices=1&{qs}', headers=auth_headers).get_json()['data']}
    areas = client.get('/item/vehicles/facets', headers=auth_headers).get_json()['data']['buy_areas']
    assert [a['place'] for a in areas] == ['Area18', 'Lorville'], '只能租的 Everus Harbor 不列'
    assert set(rows('buy_system=Stanton')) == {'uuid-cutlass', 'uuid-aurora'} and set(rows('buy_place=Area18')) == {'uuid-cutlass'}
    got = rows('buy_place=Lorville')
    assert (got['uuid-cutlass']['buy_min'], got['uuid-cutlass']['buy_count'], got['uuid-cutlass']['rent_min']) == (2_100_000, 1, 90_000)
    assert got['uuid-cutlass']['buy_at'] == {'location': ['Stanton', 'Lorville'], 'count': 1}, '選了地點就是那裡的價格與地點'
    assert got['uuid-cutlass']['cheaper'] == {'buy_min': 1_950_000, 'buy_at': {'location': ['Stanton', 'Area18'], 'count': 1}}
    assert got['uuid-aurora']['cheaper'] is None and rows('buy_place=Area18')['uuid-cutlass']['cheaper'] is None
    assert rows('buy_place=Lorville&buy_only=1').keys() == {'uuid-aurora'}, 'Cutlass 在 Area18 也有賣'
    assert rows('buy_system=Stanton&buy_only=1').keys() == {'uuid-cutlass', 'uuid-aurora'}, '範圍是整個星系'
    assert rows('buy_only=1').keys() == rows('').keys(), '沒選地點時不算'
    assert rows('buy_place=Lorville&auec_max=2000000').keys() == {'uuid-aurora'}, '最低價 195 萬在 Area18，不算'
    assert list(rows('buy_place=Lorville&sort_by=auec&sort_dir=desc')) == ['uuid-cutlass', 'uuid-aurora']
    assert rows('buy_place=Nowhere') == {}
    # 只賣「玩家頁面不顯示」艦船的地點：玩家端選項不列
    db['vehicle_master'].update_one({'_id': 'uuid-aurora'}, {'$set': {'player_visible': False}})
    db['uex_vehicles_purchases'].delete_one({'_id': '1:10'})
    P._buy_index_cache.clear()
    from src.sync_version import clear_ttl_caches
    clear_ttl_caches()
    assert [a['place'] for a in client.get('/item/vehicles/facets').get_json()['data']['buy_areas']] == ['Area18']


def test_buy_at_same_price_in_two_places(app):
    """好幾個地方同價：buy_at 給一個地點＋同價幾處；同一個地點有兩個終端只算一處。"""
    from src.models import buy_area
    rows = [('Stanton', 'microTech', 'New Babbage', 5), ('Stanton', 'ArcCorp', 'Area18', 5),
            ('Stanton', 'ArcCorp', 'Area18', 5), ('Pyro', None, None, 9)]
    assert buy_area.cheapest(rows) == {'buy_min': 5, 'buy_count': 4,
                                       'buy_at': {'location': ['Stanton', 'ArcCorp', 'Area18'], 'count': 2}}
