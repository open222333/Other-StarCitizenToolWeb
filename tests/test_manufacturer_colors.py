"""船廠代表色（src/models/app_setting.py 的 ManufacturerColors、/item/manufacturer-colors；待辦 K1）。"""
import pytest

from src.models.app_setting import DEFAULT_MANUFACTURER_COLORS, ManufacturerColors


def test_defaults(app):
    data = ManufacturerColors.get()
    assert data['custom'] is False and len(data['colors']) == len(DEFAULT_MANUFACTURER_COLORS)
    rsi = next(c for c in data['colors'] if c['code'] == 'RSI')
    assert rsi['hex'] == '#75B8D0' and rsi['label'] == '淡科技藍'


def test_set_validates_and_resets(app):
    with pytest.raises(ValueError):
        ManufacturerColors.set([{'code': 'RSI', 'hex': 'blue'}])
    with pytest.raises(ValueError):
        ManufacturerColors.set([{'code': 'RSI', 'hex': '#000000'}, {'code': 'rsi', 'hex': '#111111'}])
    with pytest.raises(ValueError):
        ManufacturerColors.set([{'code': '', 'names': [], 'hex': '#000000'}])
    out = ManufacturerColors.set([{'code': 'rsi', 'names': [' Roberts Space Industries '], 'label': '淡藍', 'hex': '#75b8d0'},
                                  {'code': '', 'names': ['Casse Aerospace'], 'hex': '#71899C'}], updated_by='admin')
    assert out['custom'] and out['colors'][0] == {'code': 'RSI', 'names': ['Roberts Space Industries'], 'label': '淡藍',
                                                   'hex': '#75B8D0', 'role': ''}
    assert ManufacturerColors.get()['colors'][1]['names'] == ['Casse Aerospace']
    assert ManufacturerColors.set([])['custom'] is False


def test_endpoints(client, auth_headers):
    body = client.get('/item/manufacturer-colors').get_json()
    assert body['success'] and body['data']['colors']
    res = client.put('/item/manufacturer-colors', json={'colors': [{'code': 'ARGO', 'hex': '#E68B36'}]}, headers=auth_headers)
    assert res.status_code == 200 and res.get_json()['data']['colors'][0]['code'] == 'ARGO'
    assert client.put('/item/manufacturer-colors', json={'colors': [{'code': 'X', 'hex': 'nope'}]},
                      headers=auth_headers).status_code == 400
    assert client.put('/item/manufacturer-colors', json={'colors': []}).status_code == 401


def test_vehicles_brief(client):
    from src.mongo import get_db
    get_db()['vehicle_master'].insert_many([
        {'_id': 'v-c2', 'name': 'C2 Hercules', 'class_name': 'CRUS_Starlifter_C2', 'is_current': True, 'is_spaceship': True,
         'cargo_capacity_scu': 696, 'manufacturer_code': 'CRUS', 'manufacturer_name': 'Crusader Industries', 'size_class': 5,
         'role': 'Heavy Freight', 'msrp': 400},
        {'_id': 'v-old', 'name': 'Old', 'is_current': False}])
    res = client.get('/item/vehicles/brief')
    assert res.status_code == 200
    rows = res.get_json()['data']
    assert [r['id'] for r in rows] == ['v-c2']
    r = rows[0]
    assert r['vehicle_type'] == 'ship' and r['cargo_capacity_scu'] == 696 and r['class_name'] == 'CRUS_Starlifter_C2'
    assert 'buy_min' in r and 'rent_min' in r


def test_vehicle_stats(client):
    from src.mongo import get_db
    db = get_db()
    db['vehicle_master'].insert_one({'_id': 'v-c2', 'name': 'C2 Hercules', 'class_name': 'CRUS_Starlifter_C2', 'is_current': True})
    db['ship_loadout_master'].insert_one({
        '_id': 'other-uuid', 'class_name': 'crus_starlifter_c2', 'name': 'C2 Hercules', 'mass': 1000,
        'hull': {'hp': 50000, 'armor_hp': 20000, 'parts': [{'name': f'p{i}', 'hp': i} for i in range(20)],
                 'deflection': {'physical': 30}}, 'slots': [{'x': 1}], 'power': {'big': 1}})
    data = client.get('/item/vehicles/v-c2/stats').get_json()['data']
    assert data['hull']['hp'] == 50000 and data['loadout_id'] == 'other-uuid', '對不到 uuid 用 class_name'
    assert len(data['hull']['parts']) == 12 and data['hull']['parts'][0]['hp'] == 19
    assert 'slots' not in data and 'power' not in data
    assert client.get('/item/vehicles/nope/stats').get_json()['data'] is None
