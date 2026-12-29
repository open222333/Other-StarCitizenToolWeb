"""scunpacked 來源（鏡像）選擇：官方還沒跟上改版時，自動換成版本較新的同格式鏡像（src/scunpacked_source.py），
多來源合併「新版本優先」把解包排到 Wiki 前面（src/source_merge.py）。"""
import httpx

from src import scunpacked_source as S
from src.mongo import get_db


def _client(versions: dict):
    """versions：{鏡像 key: _version.json 內容（None＝404，'boom'＝500）}"""
    by_base = {S.MIRRORS[k]['base']: v for k, v in versions.items()}

    def handler(request):
        url = str(request.url)
        for base, body in by_base.items():
            if url.startswith(base):
                if body is None:
                    return httpx.Response(404)
                if body == 'boom':
                    return httpx.Response(500)
                return httpx.Response(200, json=body)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


AZ_50 = {'jeu': {'branche': 'sc-alpha-5.0.0', 'version': '5.0.205.33738', 'patch': '5.0'}, 'genere_le': '2026-12-19 09:43:38'}


def _wiki(app, version='4.10.3-LIVE.13165946'):
    get_db().item_master.insert_one({'_id': 'i1', 'name': 'X', 'is_current': True, 'game_version': version})


def test_patch_tuple():
    assert S.patch_tuple('5.0.205.33738') == (5, 0)
    assert S.patch_tuple('4.10.3-LIVE.13165946') == (4, 10)
    assert S.patch_tuple('') == () and S.patch_tuple(None) == ()


def test_auto_picks_newer_mirror(app):
    _wiki(app)
    choice = S.choose(_client({'official': None, 'azharran': AZ_50}), force=True)
    assert choice['key'] == 'azharran' and choice['patch'] == '5.0'
    official = next(m for m in choice['mirrors'] if m['key'] == 'official')
    assert official['inferred'] and official['patch'] == '4.10', '官方沒有版本檔：當成跟 Wiki 一樣'
    assert S.base(_client({})) == S.MIRRORS['azharran']['base'], '快取期間不重查'
    assert S.last_choice()['key'] == 'azharran'
    assert S.scunpacked_newer_than_wiki()


def test_auto_same_patch_keeps_official_and_errors_fall_back(app):
    _wiki(app, '5.0.0-LIVE.13459838')
    assert S.choose(_client({'official': None, 'azharran': AZ_50}), force=True)['key'] == 'official', '一樣新用官方'
    assert not S.scunpacked_newer_than_wiki()
    S.clear_cache()
    assert S.choose(_client({'official': 'boom', 'azharran': 'boom'}), force=True)['key'] == 'official'


def test_other_process_settings_and_choice_adopted(app):
    """每個 process（api、Celery worker）各一份快取：別的 process 改了設定（updated_at 變）就重選；
    別的 process 重新檢查寫進資料庫的較新選擇直接沿用。"""
    from datetime import datetime, timedelta
    _wiki(app)
    assert S.choose(_client({'official': None, 'azharran': AZ_50}), force=True)['key'] == 'azharran'
    col = get_db()['app_settings']
    # 另一個 process 改成固定官方（不經過這個 process 的 clear_cache）
    col.update_one({'_id': S.SETTING_ID}, {'$set': {'mode': 'official', 'updated_at': datetime.utcnow()}})
    assert S.choose(_client({'official': None, 'azharran': AZ_50}))['key'] == 'official'
    # 另一個 process 寫了較新的選擇 → 沿用，不重查
    newer = dict(S.last_choice(), key='azharran', base=S.MIRRORS['azharran']['base'],
                 checked_at=S.last_choice()['checked_at'] + timedelta(seconds=5))
    col.update_one({'_id': S.SETTING_ID}, {'$set': {'last_choice': newer}})
    assert S.choose(_client({}))['key'] == 'azharran'


def test_fallback_bases_order(app):
    """缺檔時要試的其他鏡像：讀得到版本的新到舊，讀不到的接後面；不含自己解包、排除的。"""
    _wiki(app)
    client = _client({'official': None, 'azharran': AZ_50})
    S.choose(client, force=True)
    bases = S.fallback_bases(client)
    assert bases[0] == S.MIRRORS['azharran']['base'] and S.MIRRORS['official']['base'] in bases
    assert S.LOCAL_BASE not in bases
    assert S.MIRRORS['azharran']['base'] not in S.fallback_bases(client, exclude=(S.MIRRORS['azharran']['base'],))
    assert S.label_of(S.MIRRORS['azharran']['base']) == S.MIRRORS['azharran']['label']


def test_fixed_mode_and_settings(app):
    _wiki(app)
    S.save_settings({'mode': 'official', 'prefer_newer': False}, 'admin')
    assert S.choose(_client({'official': None, 'azharran': AZ_50}), force=True)['key'] == 'official'
    assert S.settings() == {'mode': 'official', 'prefer_newer': False}
    for bad in ({'mode': 'nope'}, {}):
        try:
            S.save_settings(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_source_priority_prefers_newer_scunpacked(app):
    from src.source_merge import SourcePriority
    _wiki(app)
    assert SourcePriority.get()['item_basic'][0] == 'wiki', '還沒選過鏡像：照設定'
    S.choose(_client({'official': None, 'azharran': AZ_50}), force=True)
    assert SourcePriority.get()['item_basic'][0] == 'wiki', '預設關：衝突時以 Wiki 為主'
    S.save_settings({'prefer_newer': True})
    assert SourcePriority.get()['item_basic'][:2] == ['scunpacked', 'wiki']
    assert SourcePriority.get()['vehicle_msrp'] == ['rsi', 'openhangar', 'wiki'], '沒有解包來源的群組不動'
    desc = {g['key']: g for g in SourcePriority.describe()}
    assert [s['key'] for s in desc['item_basic']['order']][0] == 'wiki', '可編輯的順序是設定值'
    assert desc['item_basic']['effective'][0] == 'scunpacked'
    S.save_settings({'prefer_newer': False})
    assert SourcePriority.get()['item_basic'][0] == 'wiki'


def test_admin_api(client, auth_headers, app):
    _wiki(app)
    res = client.get('/item/scunpacked-source', headers=auth_headers).get_json()['data']
    assert res['settings']['mode'] == 'auto' and {m['key'] for m in res['mirrors']} >= {'official', 'azharran'}
    assert client.put('/item/scunpacked-source', json={'mode': 'azharran'}, headers=auth_headers).get_json()['data']['mode'] == 'azharran'
    assert client.put('/item/scunpacked-source', json={'mode': 'x'}, headers=auth_headers).status_code == 400
    assert client.get('/item/scunpacked-source').status_code in (401, 403)


def test_sync_jobs_provider_versions(client, auth_headers, app):
    """排程頁上游 API 表的「資料版本」：遊戲 LIVE（基準）、Wiki 主檔、解包資料，比 LIVE 舊的標落後。"""
    _wiki(app)
    get_db().game_version_status.insert_one({'_id': 'status', 'live': '5.0.0', 'ptu': None})
    S.choose(_client({'official': None, 'azharran': AZ_50}), force=True)
    providers = {p['key']: p for p in client.get('/item/sync-jobs', headers=auth_headers).get_json()['data']['providers']}
    assert providers['cargodeck']['data_version']['live'] and providers['cargodeck']['data_version']['text'] == 'LIVE 5.0.0'
    assert providers['wiki']['data_version']['outdated'] is True and providers['wiki']['data_version']['patch'] == '4.10'
    assert providers['github']['data_version']['outdated'] is False and providers['github']['data_version']['text'] == '5.0.205.33738'
    assert providers['uex']['data_version'] is None


def test_other_sources_api(client, app):
    """玩家頁「其他來源資料」：沒採用的來源值、同名被藏起來的補充物品；列表帶 has_alt。"""
    from src.models import visibility
    db = get_db()
    db.item_master.insert_many([
        {'_id': 'w1', 'name': 'Deadbolt', 'is_current': True, 'size': 3,
         '_merge': {'fields': {'size': 'wiki', 'name': 'wiki'},
                    'values': {'size': {'wiki': 3, 'scunpacked': 4}, 'name': {'wiki': 'Deadbolt', 'uex': 'Deadbolt'}}}},
        {'_id': 's1', 'name': 'Deadbolt', 'name_lower': 'deadbolt', 'class_name': 'DB_Turret', '_source': 'scunpacked',
         'is_current': True},
        {'_id': 'w2', 'name': 'Plain', 'is_current': True, '_merge': {'fields': {'name': 'wiki'}, 'values': {'name': {'wiki': 'Plain'}}}},
    ])
    visibility.apply('items')
    data = client.get('/item/sources/item/w1').get_json()['data']
    size = next(f for f in data['fields'] if f['field'] == 'size')
    assert size['used'] == 'wiki' and size['differs'] and [v['source'] for v in size['values']] == ['wiki', 'scunpacked']
    assert not next(f for f in data['fields'] if f['field'] == 'name')['differs']
    assert [s['_id'] for s in data['same_name']] == ['s1'] and data['same_name'][0]['class_name'] == 'DB_Turret'
    assert client.get('/item/sources/item/nope').status_code == 404
    assert client.get('/item/sources/bad/w1').status_code == 404
    rows = {r['_id']: r for r in client.get('/item/?limit=50').get_json()['data']}
    assert rows['w1']['has_alt'] is True and rows['w2']['has_alt'] is False
    assert 's1' not in rows, '同名的補充物品玩家頁不列'
