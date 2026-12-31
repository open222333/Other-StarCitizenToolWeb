"""UEX 對應檢查（src/uex_check.py）：同步後找出價格不見、共用 UUID、名稱不一致、對不到的。"""
from datetime import datetime, timedelta

from src import uex_check as U
from src.mongo import get_db

NOW = datetime(2026, 12, 30)


def _seed():
    db = get_db()
    db['vehicle_master'].insert_many([
        {'_id': 'qi', 'name': 'Guardian QI', 'is_current': True}, {'_id': 'mx', 'name': 'Guardian MX', 'is_current': True}])
    db['uex_vehicles'].insert_many([
        {'_id': '1', 'id': 1, 'uuid': 'qi', 'name': 'Guardian QI'}, {'_id': '2', 'id': 2, 'uuid': 'qi', 'name': 'Guardian MX'},
        {'_id': '3', 'id': 3, 'uuid': None, 'name': 'Unknown Ship'}, {'_id': '4', 'id': 4, 'uuid': None, 'name': 'No Price'}])
    db['uex_vehicles_purchases'].insert_many([
        {'_id': '1:1', 'id_vehicle': 1, 'price_buy': 100}, {'_id': '2:1', 'id_vehicle': 2, 'price_buy': 300},
        {'_id': '2:2', 'id_vehicle': 2, 'price_buy': 200}, {'_id': '3:1', 'id_vehicle': 3, 'price_buy': 50}])
    db['item_master'].insert_many([
        {'_id': 'a', 'name': 'Alpha', 'is_current': True}, {'_id': 'b', 'name': 'Beta', 'is_current': True},
        {'_id': 'd1', 'name': 'Twin', 'is_current': True}, {'_id': 'd2', 'name': 'Twin', 'is_current': True},
        {'_id': 'old', 'name': 'Gone', 'is_current': False}])
    db['uex_items'].insert_many([
        {'_id': '10', 'id': 10, 'uuid': 'a', 'wiki_uuid': 'a', 'name': 'Beta'},        # uuid 是 Alpha、名稱是 Beta
        {'_id': '11', 'id': 11, 'uuid': None, 'wiki_uuid': None, 'name': 'beta '},      # 沒填 uuid，名稱唯一
        {'_id': '12', 'id': 12, 'uuid': None, 'wiki_uuid': None, 'name': 'Twin'},       # 名稱對到兩個：不補
        {'_id': '13', 'id': 13, 'uuid': None, 'wiki_uuid': None, 'name': 'Gone'}])      # 已下架：不補
    db['uex_items_prices'].insert_many([{'_id': f'{i}:1', 'id_item': i, 'price_buy': 10 * i} for i in (10, 11, 12, 13)])


def _group(key):
    return next(g for g in U.latest()['groups'] if g['key'] == key)


def test_fill_and_report(client, auth_headers):
    assert client.get('/item/uex-check', headers=auth_headers).get_json()['data']['at'] is None
    _seed()
    assert U.fill_item_uuids() == 1
    row = get_db()['uex_items'].find_one({'_id': '11'})
    assert row['wiki_uuid'] == 'b' and row['wiki_uuid_by'] == 'name' and row['uuid'] is None
    assert U.fill_item_uuids() == 1, '重跑結果一樣'

    U.run(NOW)
    shared = _group('shared')
    assert shared['total'] == 1 and [r['linked_name'] for r in shared['rows'][0]['rows']] == ['Guardian QI', 'Guardian MX']
    mis = {r['uex_name']: r for r in _group('mismatch')['rows']}
    assert mis['Guardian MX']['fixed'] is True and mis['Guardian MX']['price'] == 200
    assert mis['Beta']['fixed'] is False and (mis['Beta']['uuid_name'], mis['Beta']['named_name']) == ('Alpha', 'Beta')
    assert {r['uex_name'] for r in _group('unlinked')['rows']} == {'Unknown Ship', 'Twin', 'Gone'}
    assert _group('lost')['total'] == 0, '第一次沒有上次可以比'
    data = client.get('/item/uex-check', headers=auth_headers).get_json()['data']
    assert data['at'] and [g['key'] for g in data['groups']] == list(U.KINDS)


def test_fill_skips_taken_item(app):
    _seed()
    get_db()['uex_items'].insert_one({'_id': '20', 'id': 20, 'uuid': 'b', 'wiki_uuid': 'b', 'name': 'Beta'})
    assert U.fill_item_uuids() == 0, '已經有別筆 UEX 資料對到'


def test_lost_prices(app):
    db = get_db()
    _seed()
    U.run(NOW)
    # QI：UEX 不再列價；MX：UEX 還有價格但名稱、uuid 都改掉，對不到了
    db['uex_vehicles_purchases'].delete_one({'_id': '1:1'})
    db['uex_vehicles'].update_one({'_id': '2'}, {'$set': {'uuid': 'x', 'name': 'Guardian M'}})
    U.run(NOW + timedelta(days=1))
    assert [(r['name'], r['reason']) for r in _group('lost')['rows']] == [('Guardian MX', 'link'), ('Guardian QI', 'gone')]
    # 下一次同步還沒回來：繼續列，日期是第一次不見的那天
    U.run(NOW + timedelta(days=2))
    assert {r['since'] for r in _group('lost')['rows']} == {NOW + timedelta(days=1)}
    # 價格表整張是空的（上游異常）：不當成全部不見
    keep = list(db['uex_items_prices'].find())
    db['uex_items_prices'].delete_many({})
    U.run(NOW + timedelta(days=3))
    assert _group('lost')['total'] == 2
    db['uex_items_prices'].insert_many(keep)
    # 價格回來就不列；太久的也不列
    db['uex_vehicles'].update_one({'_id': '2'}, {'$set': {'name': 'Guardian MX'}})
    U.run(NOW + timedelta(days=4))
    assert [r['name'] for r in _group('lost')['rows']] == ['Guardian QI']
    U.run(NOW + timedelta(days=40))
    assert _group('lost')['total'] == 0


def test_uex_check_needs_admin(client):
    assert client.get('/item/uex-check').status_code == 401
