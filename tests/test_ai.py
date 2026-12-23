"""AI 問答（src/ai/）：設定遮蔽 key、供應商輪換與冷卻、工具呼叫、每人限流、後台 API。

不會真的連外：把 router._post 換成假的回應。
"""
import json

import pytest

from src.ai import ask, config, router, tools
from src.mongo import get_db


def _setup(enabled=True, keys=('gemini', 'groq')):
    config.update({'enabled': enabled, 'providers': {k: {'api_key': f'key-{k}-1234'} for k in keys}})


def _answer(text):
    return {'choices': [{'message': {'role': 'assistant', 'content': text}}]}


def _tool_call(name, args):
    return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}}]}


def test_config_masks_keys_and_keeps_unset(app):
    _setup()
    st = config.status()
    gem = next(p for p in st['providers'] if p['key'] == 'gemini')
    assert gem['has_key'] and gem['masked_key'] == '••••1234'
    assert 'api_key' not in gem
    config.update({'providers': {'gemini': {'model': 'gemini-x'}}})
    assert config.load()['providers']['gemini']['api_key'] == 'key-gemini-1234', '沒帶 api_key 不動'
    config.update({'providers': {'gemini': {'api_key': ''}}})
    assert not config.load()['providers']['gemini']['api_key']
    with pytest.raises(ValueError):
        config.update({'order': ['nope']})


def test_rotation_on_rate_limit(app, monkeypatch):
    _setup()
    calls = []

    def fake_post(provider, payload):
        calls.append(provider['key'])
        if provider['key'] == 'gemini':
            raise router.ProviderError('429', 60)
        return _answer('好')
    monkeypatch.setattr(router, '_post', fake_post)
    result = ask.ask('你好')
    assert result['answer'] == '好' and result['providers'] == ['groq']
    # gemini 冷卻中：下一次直接跳過
    calls.clear()
    ask.ask('再問一次')
    assert calls == ['groq']
    assert router.runtime_status()['gemini']['cooldown'] > 0


def test_all_busy(app, monkeypatch):
    _setup()

    def fake_post(provider, payload):
        raise router.ProviderError('500', 30)
    monkeypatch.setattr(router, '_post', fake_post)
    with pytest.raises(ask.AskError):
        ask.ask('你好')
    assert get_db()['ai_logs'].find_one({'ok': False})


def test_tool_loop(app, monkeypatch):
    _setup()
    replies = iter([_tool_call('find_ship_holders', {'name': 'Nothing'}), _answer('沒人有')])
    seen = []

    def fake_post(provider, payload):
        seen.append(payload['messages'])
        return next(replies)
    monkeypatch.setattr(router, '_post', fake_post)
    result = ask.ask('誰有 Nothing？')
    assert result['answer'] == '沒人有'
    assert result['tools'][0]['name'] == 'find_ship_holders'
    tool_msg = seen[1][-1]
    assert tool_msg['role'] == 'tool' and json.loads(tool_msg['content'])['found'] is False


def test_tool_run_rejects_unknown_and_bad_args(app):
    assert 'error' in json.loads(tools.run('drop_database', '{}'))
    assert 'error' in json.loads(tools.run('find_item_holders', 'not json'))


def test_disabled_blocks_discord_but_not_admin(app, monkeypatch):
    _setup(enabled=False)
    monkeypatch.setattr(router, '_post', lambda p, payload: _answer('ok'))
    with pytest.raises(ask.AskError):
        ask.ask('hi', source='discord')
    assert ask.ask('hi', source='admin')['answer'] == 'ok'


def test_user_rate_limit(app):
    config.update({'user_per_minute': 2})
    ask.check_rate('discord:1')
    ask.check_rate('discord:1')
    with pytest.raises(ask.AskError):
        ask.check_rate('discord:1')


def test_admin_api(client, auth_headers, monkeypatch):
    res = client.put('/data/ai/config', headers=auth_headers,
                     json={'enabled': True, 'order': ['groq', 'gemini'], 'providers': {'groq': {'api_key': 'gsk-abcd9999'}}})
    assert res.status_code == 200, res.get_data(as_text=True)
    data = res.get_json()['data']
    assert data['order'][0] == 'groq' and data['providers'][0]['masked_key'] == '••••9999'
    assert 'gsk-abcd9999' not in res.get_data(as_text=True)
    monkeypatch.setattr(router, '_post', lambda p, payload: _answer('測試成功'))
    res = client.post('/data/ai/test', headers=auth_headers, json={'question': '你好'})
    assert res.get_json()['data']['answer'] == '測試成功'
    assert client.get('/data/ai/logs', headers=auth_headers).get_json()['data'][0]['question'] == '你好'
    assert client.get('/data/ai/config').status_code in (401, 422)


def test_tools_run_on_real_models(client, auth_headers):
    """工具直接跑在真的模型上（不經 AI）：有資料查得到、沒資料回 found=False，不會丟例外。"""
    from src.models.item import ItemMaster
    from src.models.player import Player
    db = get_db()
    db['item_master'].insert_one({'_id': 'item-x', 'name': 'Agricium', 'name_lower': 'agricium', 'name_zh': '農業金屬',
                                  'type': 'Commodity', 'is_current': True})
    Player.create(player_name='Tom Li', star_citizen_id='TomLi', nickname='湯姆')
    assert client.post('/inventory/add', headers=auth_headers,
                       json={'item': 'item-x', 'quantity': 40, 'location': 'Area18',
                             'owner_type': 'player', 'player': 'TomLi'}).status_code in (200, 201)
    hit = json.loads(tools.run('find_item_holders', {'name': 'agri'}))
    assert hit['found'] and hit['items'][0]['holders'][0]['holder'] == '湯姆（TomLi）'
    assert json.loads(tools.run('player_summary', {'player': '湯姆'}))['items'][0]['quantity'] == 40
    for name, args in (('find_blueprint_holders', {'name': 'x'}), ('find_ship_holders', {'name': 'x'}),
                       ('where_to_buy', {'name': 'agri'}), ('player_summary', {'player': 'nobody'})):
        json.loads(tools.run(name, args))
    assert ItemMaster.get('item-x')


# ── 模型清單（src/ai/models.py）、OpenAI、下架模型 ─────────────────────────

from datetime import datetime, timedelta

from src.ai import models as ai_models


def test_models_save_tracks_added_disabled_restored(app):
    t0 = datetime(2026, 12, 1)
    s = ai_models.save('groq', [{'id': 'openai/gpt-oss-120b', 'owned_by': 'OpenAI', 'context_window': 131072},
                                {'id': 'whisper-large-v3'}, {'id': 'old-model', 'active': True}], now=t0)
    assert s == {'seen': 3, 'added': 3, 'disabled': 0, 'restored': 0}
    rows = {r['model']: r for r in ai_models.list_models('groq', chat_only=False)}
    assert rows['openai/gpt-oss-120b']['chat'] and not rows['whisper-large-v3']['chat']
    assert rows['old-model']['created_at'] == t0 and rows['old-model']['disabled_at'] is None
    # 下一輪 old-model 不見了 → 停用；其他沒變的不動最後編輯日期
    t1 = t0 + timedelta(days=1)
    s = ai_models.save('groq', [{'id': 'openai/gpt-oss-120b', 'owned_by': 'OpenAI', 'context_window': 131072},
                                {'id': 'whisper-large-v3'}], now=t1)
    assert s['disabled'] == 1
    rows = {r['model']: r for r in ai_models.list_models('groq', chat_only=False)}
    assert rows['old-model']['disabled_at'] == t1 and rows['old-model']['updated_at'] == t1
    assert rows['openai/gpt-oss-120b']['updated_at'] == t0 and rows['openai/gpt-oss-120b']['last_seen_at'] == t1
    assert ai_models.disabled_set('groq') == {'old-model'}
    # 又出現 → 恢復
    t2 = t1 + timedelta(days=1)
    s = ai_models.save('groq', [{'id': 'old-model'}, {'id': 'openai/gpt-oss-120b', 'owned_by': 'OpenAI',
                                                       'context_window': 131072}, {'id': 'whisper-large-v3'}], now=t2)
    assert s['restored'] == 1 and not ai_models.disabled_set('groq')


def test_models_gemini_prefix_and_sync_skips_missing_keys(app, monkeypatch):
    _setup(keys=('gemini',))
    monkeypatch.setattr(ai_models, '_fetch', lambda base, key: [{'id': 'models/gemini-3.5-flash-lite'},
                                                                 {'id': 'models/text-embedding-004'}])
    result = ai_models.sync()
    assert result['providers']['groq'] == {'skipped': '沒有 API key'}
    assert [r['model'] for r in ai_models.list_models('gemini')] == ['gemini-3.5-flash-lite']


def test_openrouter_only_free_models_with_tools(app, monkeypatch):
    config.update({'providers': {'openrouter': {'api_key': 'sk-or-1234'}, 'cerebras': {'api_key': 'csk-1234'}}})
    rows = {'openrouter': [
        {'id': 'openai/gpt-oss-120b:free', 'context_length': 131072, 'supported_parameters': ['tools', 'temperature']},
        {'id': 'some/free-no-tools:free', 'supported_parameters': ['temperature']},
        {'id': 'zero/price', 'pricing': {'prompt': '0', 'completion': '0'}},
        {'id': 'openai/gpt-5', 'pricing': {'prompt': '0.00001', 'completion': '0.00003'}, 'supported_parameters': ['tools']},
    ], 'cerebras': [{'id': 'gpt-oss-120b'}]}
    monkeypatch.setattr(ai_models, '_fetch', lambda base, key: rows['openrouter' if 'openrouter' in base else 'cerebras'])
    ai_models.sync()
    assert [r['model'] for r in ai_models.list_models('openrouter')] == ['openai/gpt-oss-120b:free', 'zero/price']
    assert ai_models.list_models('openrouter')[0]['context_window'] == 131072
    assert [r['model'] for r in ai_models.list_models('cerebras')] == ['gpt-oss-120b']
    order = [p['key'] for p in config.status()['providers']]
    assert order == ['gemini', 'groq', 'openrouter', 'nvidia', 'mistral', 'cloudflare', 'cohere', 'cerebras', 'openai']
    assert {p['key'] for p in config.active_providers()} >= {'cerebras', 'openrouter'}


def test_models_sync_all_fail(app, monkeypatch):
    _setup(keys=('groq',))

    def boom(base, key):
        raise ai_models.ModelSyncError('請求被拒（401）')
    monkeypatch.setattr(ai_models, '_fetch', boom)
    with pytest.raises(ai_models.ModelSyncError):
        ai_models.sync()


def test_retired_default_and_disabled_model_fallback(app):
    get_db()['app_settings'].update_one({'_id': config.CONFIG_ID}, {'$set': {
        'providers.gemini.model': 'gemini-2.5-flash', 'providers.groq.model': 'my-groq-model',
        'providers.gemini.api_key': 'k-gem', 'providers.groq.api_key': 'k-groq'}}, upsert=True)
    cfg = config.load()
    assert cfg['providers']['gemini']['model'] == 'gemini-3.5-flash-lite', '舊預設已下架，改用新預設'
    ai_models.save('groq', [{'id': 'my-groq-model'}, {'id': 'openai/gpt-oss-120b'}])
    ai_models.save('groq', [{'id': 'openai/gpt-oss-120b'}])
    groq = next(p for p in config.active_providers() if p['key'] == 'groq')
    assert groq['model'] == 'openai/gpt-oss-120b', '設定的模型被停用 → 改用預設'
    st = next(p for p in config.status()['providers'] if p['key'] == 'groq')
    assert st['model'] == 'my-groq-model' and st['model_disabled']


def test_openai_provider_without_temperature(app, monkeypatch):
    _setup(keys=('openai',))
    seen = []

    def fake_post(provider, payload):
        seen.append((provider['key'], payload))
        return _answer('嗨')
    monkeypatch.setattr(router, '_post', fake_post)
    ask.ask('你好')
    key, payload = seen[0]
    assert key == 'openai' and payload['model'] == 'gpt-5.4-mini' and 'temperature' not in payload


def test_model_not_found_message(app, monkeypatch):
    class Res:
        status_code = 404
        text = '{"error":{"code":"model_not_found"}}'
        headers = {}
    monkeypatch.setattr(router.httpx, 'post', lambda *a, **k: Res())
    with pytest.raises(router.ProviderError) as exc:
        router._post({'base_url': 'x', 'api_key': 'k', 'model': 'llama-old'}, {})
    assert '已下架' in str(exc.value) and 'llama-old' in str(exc.value)


def test_admin_models_api(client, auth_headers, monkeypatch):
    _setup(keys=('groq',))
    monkeypatch.setattr(ai_models, '_fetch', lambda base, key: [{'id': 'openai/gpt-oss-120b'}])
    h = auth_headers
    res = client.post('/data/ai/models/sync', headers=h)
    assert res.status_code == 200 and res.get_json()['data']['seen'] == 1
    res = client.get('/data/ai/models?provider=groq', headers=h)
    rows = res.get_json()['data']['rows']
    assert rows[0]['model'] == 'openai/gpt-oss-120b' and rows[0]['created_at']
    assert client.get('/data/ai/models?provider=nope', headers=h).status_code == 400
    assert client.get('/data/ai/models').status_code in (401, 422)


# ── 同一家多把 key（朋友提供的免費 key）──────────────────────────────

def test_legacy_single_key_reads_as_list(app):
    get_db()['app_settings'].update_one({'_id': config.CONFIG_ID},
                                        {'$set': {'providers.groq.api_key': 'gsk-old-5678'}}, upsert=True)
    groq = next(p for p in config.status()['providers'] if p['key'] == 'groq')
    assert [k['id'] for k in groq['keys']] == ['legacy'] and groq['keys'][0]['masked_key'] == '••••5678'
    # 存成清單後換新 id、拿掉舊欄位，key 本身不動
    config.update({'providers': {'groq': {'keys': [{'id': 'legacy', 'owner': '小明'}]}}})
    doc = get_db()['app_settings'].find_one({'_id': config.CONFIG_ID})
    assert 'api_key' not in doc['providers']['groq']
    k = doc['providers']['groq']['keys'][0]
    assert k['id'] != 'legacy' and k['api_key'] == 'gsk-old-5678' and k['owner'] == '小明'


def test_merge_keys_rules(app):
    config.update({'providers': {'groq': {'keys': [{'api_key': 'gsk-a-1111', 'owner': '甲'},
                                                   {'api_key': 'gsk-b-2222', 'owner': '乙', 'daily_limit': 50}]}}})
    keys = config.load()['providers']['groq']['keys']
    assert [k['owner'] for k in keys] == ['甲', '乙'] and keys[1]['daily_limit'] == 50
    a, b = keys
    # 換順序、刪掉甲、乙沒帶 api_key＝不動、新增丙
    config.update({'providers': {'groq': {'keys': [{'id': b['id'], 'daily_limit': ''},
                                                   {'api_key': 'gsk-c-3333', 'owner': '丙', 'enabled': False}]}}})
    keys = config.load()['providers']['groq']['keys']
    assert [(k['owner'], k['api_key'], k['daily_limit'], k['enabled']) for k in keys] == [
        ('乙', 'gsk-b-2222', None, True), ('丙', 'gsk-c-3333', None, False)]
    for bad in ([{'owner': '沒 key'}], [{'id': 'nope'}], [{'id': b['id'], 'daily_limit': 0}],
                [{'api_key': 'has space'}]):
        with pytest.raises(ValueError):
            config.update({'providers': {'groq': {'keys': bad}}})
    assert 'gsk-' not in json.dumps(config.status(), default=str), '狀態不能帶完整 key'


def test_rotate_keys_within_provider_and_daily_limit(app, monkeypatch):
    config.update({'enabled': True, 'order': ['groq', 'gemini'], 'providers': {
        'groq': {'keys': [{'api_key': 'gsk-a-1111', 'owner': '甲'}, {'api_key': 'gsk-b-2222', 'owner': '乙', 'daily_limit': 1}]},
        'gemini': {'api_key': 'gem-9999'}}})
    calls = []

    def fake_post(provider, payload):
        calls.append(provider['api_key'])
        if provider['api_key'] == 'gsk-a-1111':
            raise router.ProviderError('429', 60)
        return _answer('好')
    monkeypatch.setattr(router, '_post', fake_post)
    result = ask.ask('你好')
    assert calls == ['gsk-a-1111', 'gsk-b-2222'], '甲被限流 → 同一家換乙，不是換下一家'
    assert result['providers'] == ['groq'] and result['keys'] == ['Groq #2（乙）']
    # 乙今天已用到上限 1 次、甲冷卻中 → 換 Gemini
    calls.clear()
    assert ask.ask('再問')['providers'] == ['gemini'] and calls == ['gem-9999']
    st = router.runtime_status()['groq']
    ids = [k['id'] for k in config.load()['providers']['groq']['keys']]
    assert st['keys'][ids[0]]['cooldown'] > 0 and st['keys'][ids[1]]['today'] == 1 and st['week'] == 1
    assert st['cooldown'] == 0, '乙沒在冷卻，整家不算冷卻'


def test_quota_from_response_headers(app, monkeypatch):
    from datetime import timezone
    now = datetime(2026, 12, 2, 6, 0, 0, tzinfo=timezone.utc)
    q = router.parse_quota({'x-ratelimit-limit-requests': '1000', 'x-ratelimit-remaining-requests': '998',
                            'x-ratelimit-reset-requests': '2m59.56s', 'x-ratelimit-limit-tokens': '6000',
                            'x-ratelimit-remaining-tokens': '5800', 'x-ratelimit-reset-tokens': '120ms'}, now)
    assert q['requests'] == {'limit': 1000, 'remaining': 998, 'reset_at': '2026-12-02T06:02:59.560000+00:00'}
    assert q['tokens']['remaining'] == 5800 and q['tokens']['reset_at'].startswith('2026-12-02T06:00:00.12')
    assert router.parse_quota({'content-type': 'application/json'}) is None, 'Gemini 沒有這些標頭'

    class Res:
        status_code = 200
        headers = {'x-ratelimit-limit-requests': '14400', 'x-ratelimit-remaining-requests': '14399'}
        text = ''

        def json(self):
            return _answer('好')
    config.update({'providers': {'groq': {'keys': [{'api_key': 'gsk-a-1111', 'owner': '甲'}]}}})
    kid = config.load()['providers']['groq']['keys'][0]['id']
    monkeypatch.setattr(router.httpx, 'post', lambda *a, **k: Res())
    router._post({'key': 'groq', 'key_id': kid, 'base_url': 'x', 'api_key': 'k', 'model': 'm'}, {})
    quota = router.runtime_status()['groq']['keys'][kid]['quota']
    assert quota['requests']['remaining'] == 14399 and quota['requests']['limit'] == 14400


def test_user_rate_limit_can_be_turned_off(app):
    config.update({'user_per_minute': 1, 'user_per_day': 1, 'user_per_minute_on': False, 'user_per_day_on': False})
    st = config.status()
    assert st['user_per_minute_on'] is False and st['user_per_day_on'] is False
    for _ in range(5):
        ask.check_rate('discord:off')
    config.update({'user_per_day_on': True})
    ask.check_rate('discord:off2')
    with pytest.raises(ask.AskError, match='每天'):
        ask.check_rate('discord:off2')


def test_rate_limited_short_wait_retries_same_key(app, monkeypatch):
    config.update({'enabled': True, 'order': ['groq', 'gemini'],
                   'providers': {'groq': {'api_key': 'gsk-1111'}, 'gemini': {'api_key': 'gem-2222'}}})
    calls, slept = [], []
    monkeypatch.setattr(router.time, 'sleep', lambda s: slept.append(s))

    def fake_post(provider, payload):
        calls.append(provider['key'])
        if len(calls) == 1:
            raise router.ProviderError('429', 60, retry=2)
        return _answer('好')
    monkeypatch.setattr(router, '_post', fake_post)
    assert ask.ask('你好')['providers'] == ['groq']
    assert calls == ['groq', 'groq'] and slept == [2.5], '等一下同一把重試，不換家、不冷卻'
    assert router.runtime_status()['groq']['cooldown'] == 0


def test_rate_limited_long_wait_moves_on(app, monkeypatch):
    config.update({'enabled': True, 'order': ['groq', 'gemini'],
                   'providers': {'groq': {'api_key': 'gsk-1111'}, 'gemini': {'api_key': 'gem-2222'}}})
    calls = []
    monkeypatch.setattr(router.time, 'sleep', lambda s: None)

    def fake_post(provider, payload):
        calls.append(provider['key'])
        if provider['key'] == 'groq':
            raise router.ProviderError('429', 3600, retry=3600)
        return _answer('好')
    monkeypatch.setattr(router, '_post', fake_post)
    assert ask.ask('你好')['providers'] == ['gemini'] and calls == ['groq', 'gemini']
    assert router.runtime_status()['groq']['cooldown'] > 0


def test_retry_after_parsing():
    class R:
        def __init__(self, headers, text=''):
            self.headers, self.text = headers, text
    assert router._retry_after(R({'retry-after': '4'})) == 4
    assert router._retry_after(R({'x-ratelimit-reset-tokens': '7.66s', 'x-ratelimit-reset-requests': '2m'})) == 7.66
    assert router._retry_after(R({}, '{"error":{"details":[{"retryDelay":"12s"}]}}')) == 12
    assert router._retry_after(R({}, 'Please try again in 850ms.')) == 0.85
    assert router._retry_after(R({}, 'Please try again in 1.5s.')) == 1.5
    assert router._retry_after(R({})) is None


def test_round_robin_rotates_per_question_and_backup_last(app, monkeypatch):
    config.update({'enabled': True, 'strategy': 'round_robin', 'order': ['gemini', 'groq', 'openai'], 'providers': {
        'gemini': {'api_key': 'gem-1111'}, 'groq': {'api_key': 'gsk-2222'},
        'openai': {'api_key': 'sk-3333', 'backup_only': True}}})
    assert config.status()['strategy'] == 'round_robin'
    used = []
    monkeypatch.setattr(router, '_post', lambda p, payload: used.append(p['key']) or _answer('好'))
    for _ in range(4):
        ask.ask('你好')
    assert sorted(set(used)) == ['gemini', 'groq'] and used[0] != used[1] and used[1] != used[2], '輪流、OpenAI 只當備援'
    # 備援：輪流的兩家都不能用才用 OpenAI
    used.clear()

    def fake(p, payload):
        used.append(p['key'])
        if p['key'] != 'openai':
            raise router.ProviderError('500', 30)
        return _answer('好')
    monkeypatch.setattr(router, '_post', fake)
    assert ask.ask('再問')['providers'] == ['openai'] and used[-1] == 'openai'
    with pytest.raises(ValueError):
        config.update({'strategy': 'random'})


def test_same_question_rounds_stick_to_one_key(app, monkeypatch):
    config.update({'enabled': True, 'strategy': 'round_robin', 'order': ['gemini', 'groq'],
                   'providers': {'gemini': {'api_key': 'gem-1111'}, 'groq': {'api_key': 'gsk-2222'}}})
    replies = iter([_tool_call('find_ship_holders', {'name': 'Nothing'}), _answer('沒人有')])
    used = []
    monkeypatch.setattr(router, '_post', lambda p, payload: used.append(p['key']) or next(replies))
    ask.ask('誰有 Nothing？')
    assert len(used) == 2 and used[0] == used[1], '同一題查資料和回答用同一把'



def test_cloudflare_needs_account_id(app):
    """Cloudflare Workers AI 的網址要帶帳號 ID（Z2）：沒填不能用，填了才出現在可用的供應商。"""
    config.update({'providers': {'cloudflare': {'api_key': 'cf-token-1234'}}})
    assert 'cloudflare' not in {p['key'] for p in config.active_providers()}
    with pytest.raises(ValueError):
        config.update({'providers': {'cloudflare': {'account_id': 'bad id!'}}})
    st = config.update({'providers': {'cloudflare': {'account_id': 'abc123def456'}}})
    cf = next(p for p in st['providers'] if p['key'] == 'cloudflare')
    assert cf['needs_account'] and cf['account_id'] == 'abc123def456'
    p = next(p for p in config.active_providers() if p['key'] == 'cloudflare')
    assert p['base_url'] == 'https://api.cloudflare.com/client/v4/accounts/abc123def456/ai/v1'


def test_parse_quota_cerebras_and_openrouter_headers():
    """Cerebras 的 -day／-minute 標頭、OpenRouter 的 x-ratelimit-limit／remaining（Z5）。"""
    from datetime import datetime, timezone
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    q = router.parse_quota({'x-ratelimit-limit-requests-day': '14400', 'x-ratelimit-remaining-requests-day': '14000',
                            'x-ratelimit-reset-requests-day': '3600', 'x-ratelimit-limit-tokens-minute': '60000',
                            'x-ratelimit-remaining-tokens-minute': '59000'}, now)
    assert q['requests']['remaining'] == 14000 and q['requests']['window'] == 'day'
    assert q['tokens']['limit'] == 60000 and q['tokens']['window'] == 'minute'
    q = router.parse_quota({'x-ratelimit-limit': '20', 'x-ratelimit-remaining': '19', 'x-ratelimit-reset': '1797912000000'}, now)
    assert q['requests'] == {'limit': 20, 'remaining': 19, 'reset_at': '2026-12-22T04:00:00+00:00'}


def test_invalid_key_is_disabled_and_flagged(app):
    """存成中文說明文字之類的 key：當作停用（不會拿去打 API）、後台標「格式不對」；新存的直接擋；換一把正確的自動啟用。"""
    from datetime import datetime
    from src.mongo import get_db
    get_db()['app_settings'].update_one({'_id': 'ai_config'}, {'$set': {'providers.cerebras.keys': [
        {'id': 'k1', 'api_key': '請到官網申請金鑰', 'owner': '', 'enabled': True, 'daily_limit': None,
         'created_at': datetime.utcnow()}]}}, upsert=True)
    cer = config.load()['providers']['cerebras']
    assert cer['keys'][0]['invalid'] and not cer['keys'][0]['enabled'] and not cer['api_key']
    row = next(p for p in config.status()['providers'] if p['key'] == 'cerebras')
    assert row['keys'][0]['invalid'] and not row['has_key'] and row['keys'][0]['masked_key'] == '格式不對'
    with pytest.raises(ValueError):
        config.update({'providers': {'cerebras': {'keys': [{'api_key': '金鑰abc123'}]}}})
    config.update({'providers': {'cerebras': {'keys': [{'id': 'k1', 'api_key': 'csk-good-1234', 'enabled': False}]}}})
    cer = config.load()['providers']['cerebras']
    assert cer['keys'][0]['enabled'] and not cer['keys'][0]['invalid'] and cer['api_key'] == 'csk-good-1234'
