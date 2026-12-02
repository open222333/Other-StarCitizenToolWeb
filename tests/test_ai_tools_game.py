"""AI 問答的遊戲資料庫工具（src/ai/tools.py）與對話記憶（src/ai/conversation.py）。"""
import json
from datetime import datetime, timedelta

import pytest

from src.ai import ask, config, conversation, router, tools
from src.mongo import get_db


@pytest.fixture
def ships(app, monkeypatch):
    import src.models.item as item_mod
    zh = {'CRUS_Starlifter_C2': '大力神 C2', 'CRUS_Starlifter_M2': '大力神 M2'}
    monkeypatch.setattr(item_mod, 'vehicle_name_zh', lambda cls, name, game_name=None: zh.get(cls))
    get_db()['vehicle_master'].insert_many([
        {'_id': 'v-c2', 'name': 'C2 Hercules', 'name_lower': 'c2 hercules', 'class_name': 'CRUS_Starlifter_C2',
         'is_current': True, 'is_spaceship': True, 'msrp': 400, 'cargo_capacity_scu': 696,
         'manufacturer_name': 'Crusader Industries', 'role': 'Heavy Freight', 'size_class': 5, 'crew_max': 2},
        {'_id': 'v-m2', 'name': 'M2 Hercules', 'name_lower': 'm2 hercules', 'class_name': 'CRUS_Starlifter_M2',
         'is_current': True, 'is_spaceship': True, 'msrp': 520},
    ])
    prices = {'v-c2': {
        'purchase': [{'price': 15_000_000, 'terminal': {'name': 'New Deal', 'location': ['Stanton', 'ArcCorp', 'Area18']}}],
        'rental': [{'price': 180_000, 'terminal': {'name': 'Vantage Rentals', 'location': ['Stanton', 'Crusader', 'Orison']}},
                   {'price': 120_000, 'terminal': {'name': 'Cheap Rentals', 'location': ['Stanton', 'microTech']}}],
    }}
    monkeypatch.setattr(tools.uex_vehicle_price, 'prices_for',
                        lambda uuid: prices.get(uuid, {'purchase': [], 'rental': []}))


def test_ship_price_english_and_chinese(ships):
    for q in ('C2 Hercules', '大力神 C2'):
        r = tools.ship_price(q)
        assert r['found'] and r['ship'] == '大力神 C2' and r['ship_en'] == 'C2 Hercules'
        assert r['ingame_buy_auec'] == [{'price_auec': 15_000_000, 'terminal': 'New Deal', 'location': 'Stanton › ArcCorp › Area18'}]
        assert [x['price_auec'] for x in r['ingame_rent_auec']] == [180_000, 120_000]
        assert r['pledge_usd'] == 400, '官網美金價跟遊戲幣分開'


def test_ship_price_not_found_and_no_uex(ships):
    r = tools.ship_price('Nonexistent Ship')
    assert r == {'found': False, 'message': '船艦資料庫找不到「Nonexistent Ship」'}
    r = tools.ship_price('M2 Hercules')
    assert r['ingame_buy_auec'] == [] and r['ingame_rent_auec'] == [] and r['pledge_usd'] == 520
    assert '沒有遊戲內購買' in r['message']
    get_db()['vehicle_master'].update_one({'_id': 'v-m2'}, {'$set': {'msrp': None}})
    assert tools.ship_price('M2 Hercules')['found'] is False


def test_ship_info(ships):
    r = tools.ship_info('C2')
    assert r['found'] and r['cargo_scu'] == 696 and r['manufacturer'] == 'Crusader Industries'


def test_mineral_info(app):
    db = get_db()
    db['mining_deposit_master'].insert_many([
        {'_id': 'd1', 'deposit_name': 'Quantainium Deposit', 'is_current': True, 'tier': 'Epic',
         'parts': [{'resource_key': 'quan', 'resource_name': 'Quantainium', 'resource_name_zh': '量子礦',
                    'min_percentage': 5, 'max_percentage': 30, 'probability': 0.4}]},
        {'_id': 'd2', 'deposit_name': 'Iron Deposit', 'is_current': True,
         'parts': [{'resource_key': 'iron', 'resource_name': 'Iron', 'min_percentage': 10, 'max_percentage': 60}]}])
    db['mining_location_master'].insert_many([
        {'_id': 'l1', 'location_name': 'Lyria', 'system': 'Stanton', 'is_current': True,
         'groups': [{'group_probability': 0.5, 'deposits': [{'resource_uuid': 'd1', 'relative_probability': 0.2}]}]},
        {'_id': 'l2', 'location_name': 'Daymar', 'system': 'Stanton', 'is_current': True,
         'groups': [{'group_probability': 1, 'deposits': [{'resource_uuid': 'd2', 'relative_probability': 1}]}]}])
    r = tools.mineral_info('量子礦')
    assert r['found'] and r['mineral']['name_en'] == 'Quantainium'
    assert [x['location'] for x in r['locations']] == ['Lyria'] and r['deposits'][0]['max_pct'] == 30
    assert tools.mineral_info('Unobtainium')['found'] is False


def test_tools_all_registered_and_run_returns_json(app):
    names = {t['function']['name'] for t in tools.TOOLS}
    assert names == set(tools._IMPL) and {'ship_price', 'mineral_info', 'wikelo_trades'} <= names
    for name in ('item_info', 'blueprint_info', 'mission_search', 'location_info', 'wikelo_trades'):
        arg = 'query' if name == 'mission_search' else 'name'
        out = json.loads(tools.run(name, {arg: 'zzz-nothing'}))
        assert out['found'] is False, name


def test_conversation_history_and_idle(app):
    t0 = datetime(2026, 12, 2, 10, 0)
    assert conversation.history('th1') == [] and not conversation.exists('th1')
    conversation.append('th1', 'C2 多少？', '1500 萬 aUEC', now=t0)
    conversation.append('th1', '那租的呢？', '12 萬', now=t0 + timedelta(minutes=5))
    h = conversation.history('th1', now=t0 + timedelta(minutes=10))
    assert [m['role'] for m in h] == ['user', 'assistant', 'user', 'assistant'] and h[2]['content'] == '那租的呢？'
    assert conversation.exists('th1')
    assert conversation.history('th1', now=t0 + timedelta(hours=3)) == [], '閒置太久重新開始'
    for i in range(10):
        conversation.append('th2', f'q{i}', f'a{i}', now=t0)
    h = conversation.history('th2', now=t0)
    assert len(h) == conversation.MAX_TURNS * 2 and h[0]['content'] == 'q4'


def test_ask_sends_history(app, monkeypatch):
    config.update({'enabled': True, 'providers': {'groq': {'api_key': 'gsk-x-1234'}}})
    seen = []

    def fake_post(provider, payload):
        seen.append(payload['messages'])
        return {'choices': [{'message': {'role': 'assistant', 'content': '12 萬 aUEC'}}]}
    monkeypatch.setattr(router, '_post', fake_post)
    ask.ask('那租的呢？', history=[{'role': 'user', 'content': 'C2 多少？'},
                                   {'role': 'assistant', 'content': '1500 萬'}, {'role': 'tool', 'content': 'x'}])
    msgs = seen[0]
    assert [m['role'] for m in msgs] == ['system', 'user', 'assistant', 'user'] and msgs[-1]['content'] == '那租的呢？'
    assert '一般知識' in msgs[0]['content'] and 'aUEC' in msgs[0]['content']
