"""採礦區展開成實際地點與星圖座標（src/models/mining_places.py）、星圖底圖（GET /starmap/nav/map）。"""
import pytest

from src.mongo import get_db


@pytest.fixture
def places(client):
    db = get_db()

    def spot(_id, name, x, system='stanton', **kw):
        return {'_id': _id, 'name': name, 'is_current': True, 'pos': {'x': x, 'y': 0, 'z': 0}, 'pos_system': system, **kw}
    db['starmap_master'].insert_many([
        spot('s', 'Stanton', 0, type='Star', is_named=True), spot('p', 'Hurston', 9, type='Planet', size=5, is_named=True),
        spot('l1', 'HUR L1', 1), spot('l4', 'HUR L4', 4), spot('l4x', 'HUR L4', 44, 'pyro'),
        spot('m1', 'Mining Base #A', 10), spot('m2', 'Mining Base #B', 11),
        spot('k1', 'Keeger Belt Cluster', 20, 'nyx'), spot('k2', 'Keeger Belt Mission Location', 21, 'nyx'),
        spot('d1', 'Derelict Outpost', 30), spot('d2', 'Derelict Outpost', 31)])

    def provider(_id, name, *locations):
        groups = [{'group_name': 'SpaceShip_Mineables', 'deposits': [{'resource_uuid': 'x', 'relative_probability': 1}]}]
        return {'_id': _id, 'provider_name': name, 'is_current': True, 'location_name': locations[0][0], 'system': locations[0][1],
                'location_name_lower': locations[0][0].lower(), 'location_type': locations[0][2], 'groups': groups,
                'raw': {'Locations': [{'Name': n, 'System': s, 'Type': t} for n, s, t in locations]}}
    db['mining_location_master'].insert_many([
        provider('a', 'HPP_Lagrange_A', ('HUR L1', 'Stanton', 'lagrangepoint'), ('HUR L4', 'Stanton', 'lagrangepoint'),
                 ('HUR L1', 'Stanton', 'lagrangepoint')),
        provider('h', 'HPP_AaronHalo', ('Mining Base #A', 'Stanton', 'lagrange'), ('Mining Base #B', 'Stanton', 'lagrange'),
                 ('Stanton', 'Stanton', 'star')),
        provider('k', 'HPP_Nyx_KeegerBelt', ('Keeger Belt', 'Nyx', 'lagrange')),
        provider('c', 'Loot_Caves', ('Derelict Outpost', 'Stanton', 'cave')),
        {**provider('o', 'Old', ('Hurston', 'Stanton', 'planet')), 'raw': {}}])
    res = client.get('/mining/locations')
    return {r['provider_name']: r['places'] for r in res.get_json()['data']}


def brief(rows):
    return [(p['name'], p['type'], p['system_key'], [q[0] for q in p['points']]) for p in rows]


def test_every_location_listed_with_position(places):
    assert brief(places['HPP_Lagrange_A']) == [('HUR L1', 'lagrange', 'stanton', [1.0]), ('HUR L4', 'lagrange', 'stanton', [4.0])], \
        '全部列出、去重複；同名的用星系挑'


def test_belts_use_representative_points(places):
    assert brief(places['HPP_AaronHalo']) == [('Aaron Halo', 'belt', 'stanton', [10.0, 11.0])], '一堆 Mining Base 合成一個，恆星不算'
    assert brief(places['HPP_Nyx_KeegerBelt']) == [('Keeger Belt', 'lagrange', 'nyx', [20.0, 21.0])]


def test_ambiguous_and_missing(places):
    assert brief(places['Loot_Caves']) == [('Derelict Outpost', 'cave', 'stanton', [])], '同名的有兩個，不猜'
    assert brief(places['Old']) == [('Hurston', 'planet', 'stanton', [9.0])], '沒有上游清單的用 location_name'


def test_nav_map(client, places):
    from src.models import nav
    nav.clear_cache()
    data = client.get('/starmap/nav/map').get_json()['data']
    assert {b['name'] for b in data['stanton']['bodies']} == {'Stanton', 'Hurston'} and set(data) == {'stanton'}
    nav.clear_cache()
