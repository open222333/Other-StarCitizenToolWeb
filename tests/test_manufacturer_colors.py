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
    assert data['component_sizes'] == []


def test_vehicle_stats_component_sizes(client):
    """常用配件尺寸：武器算實際裝槍的格（雲台、砲塔裡的），飛彈架跟飛彈分開，其他算頂層槽位。"""
    from src.mongo import get_db

    def slot(port, types, size, children=(), tags=None):
        return {'id': port, 'port': port, 'types': types, 'min': size, 'max': size, 'children': list(children),
                **({'tags': tags} if tags else {})}
    gun = lambda s: slot('g', ['WeaponGun.Gun'], s)  # noqa: E731
    slots = [
        slot('nose', ['Turret.GunTurret', 'WeaponGun.Gun'], 3, [gun(3)]),
        slot('wing_l', ['WeaponGun.Gun'], 3), slot('wing_r', ['WeaponGun.Gun'], 2),
        slot('rear', ['TurretBase.MannedTurret'], 6, [slot('t', ['Turret.GunTurret'], 4, [gun(4)]), gun(4)]),
        slot('top', ['Turret.TopTurret'], 4, [gun(3), gun(3)]),
        slot('pdc', ['Turret.GunTurret'], 1, [gun(1)], tags=['PDC']),
        slot('rack1', ['MissileLauncher.MissileRack'], 3, [slot('m1', ['Missile.Missile'], 2), slot('m2', ['Missile.Missile'], 2)]),
        slot('rack2', ['MissileLauncher.MissileRack'], 3, [slot('m1', ['Missile.Missile'], 3)]),
        slot('sh1', ['Shield'], 2), slot('sh2', ['Shield'], 2), slot('pp', ['PowerPlant'], 2), slot('cl', ['Cooler'], 1),
        slot('qd', ['QuantumDrive.QDrive'], 2, [slot('jd', ['JumpDrive.JumpDrive'], 2)]),
        slot('rd', ['Radar.MidRangeRadar'], 1), slot('cm', ['WeaponDefensive.CountermeasureLauncher'], 1),
    ]
    get_db()['ship_loadout_master'].insert_one({'_id': 'v1', 'name': 'X', 'slots': slots})
    data = client.get('/item/vehicles/v1/stats').get_json()['data']
    got = {g['key']: [(s['size'], s['count']) for s in g['sizes']] for g in data['component_sizes']}
    assert got == {'pilot': [(3, 2), (2, 1)], 'manned': [(4, 2)], 'remote': [(3, 2)], 'pdc': [(1, 1)],
                   'missile': [(3, 2)], 'missiles': [(3, 1), (2, 2)], 'shield': [(2, 2)], 'power': [(2, 1)],
                   'cooler': [(1, 1)], 'quantum': [(2, 1)], 'radar': [(1, 1)]}
    assert [g['label'] for g in data['component_sizes']][:2] == ['駕駛武器', '有人砲塔武器']
    assert client.get('/item/vehicles/nope/stats').get_json()['data'] is None
