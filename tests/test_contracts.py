"""任務的解包資料（合約，src/scdata_contracts.py）→ 補 Wiki 還沒收錄的任務（src/source_merge.py 的 supplement_missions），
以及任務藍圖池跟藍圖的連動。"""
import io
import json
import lzma

import httpx

from src import scdata_contracts as C
from src import source_merge as sm
from src import scunpacked_source as S
from src.mongo import get_db


def _contract(uuid, title='', **kw):
    data = {'UUID': uuid, 'DebugName': kw.pop('debug', f'HH_Pyro_{uuid}'), 'Type': 'ContractGeneratorHandler_Career',
            'MissionType': {'Name': kw.pop('mtype', 'Mercenary')}, 'MissionGiver': kw.pop('giver', 'Headhunters'),
            'Title': title, 'Description': kw.pop('desc', 'Go there.'), 'MissionTokens': kw.pop('tokens', {}),
            'Faction': kw.pop('faction', {'UUID': 'f-hh', 'Name': 'Headhunters'}),
            'ReputationGained': [{'Faction': 'Headhunters', 'FactionUUID': 'f-hh', 'Scope': 'FactionReputation', 'Amount': 50}],
            'MinStanding': {'Name': 'Applicant', 'MinReputation': 0}, 'MaxStanding': {'Name': 'Elite', 'MinReputation': 9},
            'RankIndex': 0, 'Cooldown': {'PersonalSeconds': 45}, 'Shareable': False, 'Illegal': False, 'OnceOnly': False,
            'MaxPlayersPerInstance': 1, 'TimeToComplete': 8.34, 'Combat': [{'x': 1}], 'HaulingOrders': [],
            'AvailabilityLocations': [{'ResolvedLocations': [{'Name': 'Ruin Station'}, {'Name': 'Terminus'}]}],
            'NotForRelease': False, 'WorkInProgress': False, 'EntitySpawns': [{'huge': 'x' * 100}]}
    data.update(kw)
    return {'path': f'contracts/{uuid}.json', 'data': data}


POOL = [{'Chance': 1, 'PoolUUID': 'pool-1', 'PoolContents': [
    {'ItemName': 'Devastator Shotgun', 'ItemUUID': 'it-dev', 'BlueprintUUID': 'bp-dev'},
    {'ItemName': 'Prism Rifle', 'ItemUUID': 'it-pr', 'BlueprintUUID': 'bp-pr'}]}]


def _jsonl(rows) -> bytes:
    return ('\n'.join(json.dumps(r) for r in rows) + '\n').encode('utf-8')


def test_slim_and_map_contract():
    rows = [_contract('c1', '~mission(Contractor|Title)', tokens={'Contractor|Title': ['The Price of Freedom', 'x']},
                      Blueprints=POOL, FixedReward={'Amount': 25000, 'Max': 0, 'Currency': 'UEC'}),
            _contract('c2', 'Deep space hit', CalculatedReward=True, DisplayTitle=None),
            _contract('c3', '<= UNINITIALIZED =>'), _contract('c4', '[Title]'), _contract('c5', ''),
            {'path': 'contracts/index.json', 'data': {'chains': []}}]
    slim = list(C.iter_jsonl(C.xz_lines(iter([lzma.compress(_jsonl(rows)), b'']))))
    assert [s['UUID'] for s in slim] == ['c1', 'c2', 'c3', 'c4', 'c5'], '沒有 UUID 的（索引檔）不收'
    assert 'MissionTokens' not in slim[0] and 'EntitySpawns' not in slim[0] and slim[0]['title'] == 'The Price of Freedom'
    mapped = [C.map_contract(s) for s in slim]
    assert [m and m['_id'] for m in mapped] == ['c1', 'c2', None, None, None], '佔位標題不收'
    a, b = mapped[0], mapped[1]
    assert a['reward_min'] == 25000 and a['reward_max'] == 25000 and a['reward_currency'] == 'UEC' and not a['reward_calculated']
    assert b['reward_min'] is None and b['reward_calculated'] is True
    assert a['blueprint_uuids'] == ['bp-dev', 'bp-pr'] and a['has_blueprints']
    assert a['blueprint_pools'] == [{'pool_uuid': 'pool-1', 'drop_chance': 1.0, 'items': [
        {'name': 'Devastator Shotgun', 'item_uuid': 'it-dev', 'blueprint_uuid': 'bp-dev'},
        {'name': 'Prism Rifle', 'item_uuid': 'it-pr', 'blueprint_uuid': 'bp-pr'}]}]
    assert a['star_systems'] == ['Pyro'] and a['locations'] == ['Ruin Station', 'Terminus']
    assert a['faction_uuid'] == 'f-hh' and a['reward_scope'] == 'Mercenary' and a['min_standing_name'] == 'Applicant'
    assert a['cooldown_seconds'] == 45 and a['has_combat'] and a['reputation_gained'][0]['amount'] == 50
    # 寫成陣列給資料庫快取
    fp = io.BytesIO()
    assert C.write_array(slim, fp) == 5 and json.loads(fp.read())[1]['UUID'] == 'c2'


def _seed_contracts(rows):
    db = get_db()
    for r in rows:
        doc = C.map_contract(C.slim_contract(r['data']))
        if doc:
            db['contract_master'].insert_one({**doc, 'is_current': True})


def test_supplement_missions_groups_and_skips_wiki():
    db = get_db()
    db['mission_master'].insert_many([
        {'_id': 'w-1', 'title': 'Old Mission', 'title_lower': 'old mission', 'debug_name': 'Old_Debug', 'is_current': True,
         '_source': 'missions'},
        {'_id': 'w-2', 'title': 'Legacy', 'title_lower': 'legacy', 'is_current': True},   # 舊資料沒有 _source
    ])
    db['blueprint_master'].insert_many([
        {'_id': 'bp-dev', 'name': 'Devastator', '_source': 'blueprints', 'is_current': True},
        {'_id': 'bp-pr', 'name': 'Prism Rifle', '_source': 'scunpacked', 'is_current': True}])
    _seed_contracts([
        # 新任務的三個變體（同標題、同勢力）→ 一筆；藍圖池聯集、報酬取範圍
        _contract('n-2', 'Deep Space Hit', Blueprints=POOL, FixedReward={'Amount': 4000}),
        _contract('n-1', 'Deep Space Hit', debug='HH_Stanton_x', FixedReward={'Amount': 9000}),
        _contract('n-3', 'Deep Space Hit', Blueprints=[{'Chance': 0.5, 'PoolUUID': 'pool-2', 'PoolContents': [
            {'ItemName': 'X', 'ItemUUID': 'it-x', 'BlueprintUUID': 'bp-x'}]}]),
        # 同標題、不同勢力 → 另一筆
        _contract('n-4', 'Deep Space Hit', faction={'UUID': 'f-cfp', 'Name': 'Citizens for Prosperity'}, CalculatedReward=True),
        # Wiki 已經有的：同 uuid、同 debug 名稱、同標題都不補
        _contract('w-1', 'Old Mission'), _contract('o-1', 'Renamed', debug='Old_Debug'), _contract('o-2', 'legacy'),
    ])
    res = sm.run(['missions'])['missions']
    assert res['supplement_added'] == 2 and res['supplement_current'] == 2
    docs = {d['_id']: d for d in db['mission_master'].find({'_source': 'scunpacked'})}
    assert set(docs) == {'n-1', 'n-4'}, '以 uuid 最小的為主'
    m = docs['n-1']
    assert m['variant_count'] == 3 and m['reward_min'] == 4000 and m['reward_max'] == 9000 and not m['reward_calculated']
    assert m['blueprint_uuids'] == ['bp-dev', 'bp-pr', 'bp-x'] and len(m['blueprint_pools']) == 2 and m['has_blueprints']
    assert m['star_systems'] == ['Stanton', 'Pyro'] and m['game_version'] is None and m['is_current'] is True
    assert docs['n-4']['reward_calculated'] is True and docs['n-4']['faction_name'] == 'Citizens for Prosperity'
    assert 'player_visible' in m, '補完套用玩家可見'
    # 藍圖連動：任務數本來就從任務資料庫算；補充藍圖的「解鎖任務數」也補上（Wiki 的藍圖不動）
    from src.models.mission import Mission
    assert Mission.counts_for_blueprints(['bp-dev', 'bp-pr', 'bp-x']) == {'bp-dev': 1, 'bp-pr': 1, 'bp-x': 1}
    assert db['blueprint_master'].find_one({'_id': 'bp-pr'})['unlocking_missions_count'] == 1
    assert 'unlocking_missions_count' not in db['blueprint_master'].find_one({'_id': 'bp-dev'})
    assert sm.run(['missions'])['missions']['supplement_added'] == 0, '重跑不重複'

    # Wiki 收錄了同標題 → 補充的下架；Wiki 同步範圍不含補充任務
    db['mission_master'].insert_one({'_id': 'w-3', 'title': 'Deep Space Hit', 'title_lower': 'deep space hit',
                                     'is_current': True, '_source': 'missions'})
    assert sm.run(['missions'])['missions']['supplement_retired'] == 2
    from src.scdata import WIKI_SCOPES
    assert 'n-1' not in {d['_id'] for d in db['mission_master'].find(WIKI_SCOPES['missions'])}
    assert db['blueprint_master'].find_one({'_id': 'bp-pr'})['unlocking_missions_count'] == 0


def test_systems_from_starmap():
    """星系：備援清單，或星圖資料庫實際有的星系（新星系不用改程式）"""
    assert C.systems_in('HH_Pyro_x_stanton') == ['Pyro', 'Stanton']
    assert C.systems_in('Odin_Hauling_1', ['Stanton', 'Odin']) == ['Odin']
    assert C.systems_in('', ['Odin']) == [] and C.systems_in('Pyronix_1') == []
    db = get_db()
    db['starmap_master'].insert_many([{'_id': 's1', 'system_name': 'Stanton'}, {'_id': 's2', 'system_name': 'Odin'}])
    _seed_contracts([_contract('n-9', 'New Frontier', debug='Odin_Bounty_Pyro_1')])
    sm.run(['missions'])
    assert db['mission_master'].find_one({'_id': 'n-9'})['star_systems'] == ['Odin'], '星圖沒有的 Pyro 不算'


def test_supplement_mission_usable_in_api(client, seed_translations):
    """補上的任務（沒有 raw、web_url、明細）：列表、明細、藍圖的解鎖任務、勢力聲望都能用；中文名稱照查。"""
    seed_translations({'Headhunters_name': ('Headhunters', '獵頭者')})
    db = get_db()
    db['faction_master'].insert_one({'_id': 'f-hh', 'name': 'Headhunters', 'name_lower': 'headhunters', 'is_current': True})
    db['blueprint_master'].insert_one({'_id': 'bp-dev', 'name': 'Devastator', 'is_current': True, 'player_visible': True})
    _seed_contracts([_contract('n-1', 'Deep Space Hit', Blueprints=POOL, CalculatedReward=True)])
    sm.run(['missions'])
    db['mission_master'].update_one({'_id': 'n-1'}, {'$set': {'player_visible': True}})
    rows = client.get('/mission/').get_json()['data']
    assert [r['_id'] for r in rows] == ['n-1'] and rows[0]['reward_calculated'] is True
    assert client.get('/mission/n-1').status_code == 200
    brief = client.get('/mission/for-blueprint/bp-dev').get_json()['data']
    assert [m['_id'] for m in brief] == ['n-1'] and brief[0]['cooldown_seconds'] == 45
    rep = client.get('/mission/factions/f-hh/reputation')
    assert rep.status_code == 200
    from src.models.mission import Mission
    assert Mission.refresh_translations() >= 0
    assert db['mission_master'].find_one({'_id': 'n-1'})['title'] == 'Deep Space Hit', '重新比對中文不會清掉補充任務'


def _xz(rows) -> bytes:
    return lzma.compress(_jsonl(rows))


def test_fetch_contract_rows_falls_back_to_mirror_with_file():
    """官方 scunpacked-data 沒有合約檔（404）→ 改用有的鏡像；第二次 ETag 沒變（304）用資料庫快取。"""
    from src import scdata
    body = _xz([_contract('n-1', 'Deep Space Hit')])
    asked = []

    def handler(req):
        url = str(req.url)
        asked.append((url, req.headers.get('if-none-match')))
        if url.endswith('/_version.json'):
            return httpx.Response(404)
        if url.startswith(S.MIRRORS['azharran']['base']) and url.endswith('contracts.jsonl.xz'):
            if req.headers.get('if-none-match') == '"e1"':
                return httpx.Response(304)
            return httpx.Response(200, content=body, headers={'ETag': '"e1"'})
        return httpx.Response(404)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    rows = list(scdata.fetch_scunpacked_rows(client, C.CONTRACTS_PATH))
    assert [r['UUID'] for r in rows] == ['n-1'] and rows[0]['title'] == 'Deep Space Hit'
    rows = list(scdata.fetch_scunpacked_rows(client, C.CONTRACTS_PATH))
    assert [r['UUID'] for r in rows] == ['n-1'] and asked[-1][1] == '"e1"'

    none = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(404)))
    S.clear_cache()
    assert scdata.fetch_scunpacked_rows(none, C.CONTRACTS_PATH) is None, '都沒有：回 None（同步跳過，不算失敗）'


def test_sync_contracts_skips_when_no_source(monkeypatch):
    import tasks.scdata_sync as T
    monkeypatch.setattr(T, 'fetch_scunpacked_rows', lambda client, path: None)
    get_db()['contract_master'].insert_one({'_id': 'keep', 'is_current': True})
    out = T._sync_scunpacked_resource(None, 'contracts', 'run-1', None)
    assert out['seen'] == 0 and out['note']
    assert get_db()['contract_master'].find_one({'_id': 'keep'})['is_current'] is True, '主檔維持原狀'


def test_self_dump_contracts_jsonl(client, auth_headers, tmp_path, monkeypatch):
    """自己解包上傳的 contracts.jsonl（沒壓縮）也能讀。"""
    import zipfile
    from src import scdata, scdump
    monkeypatch.setenv('SCDUMP_DIR', str(tmp_path / 'scdump'))
    assert 'contracts.jsonl' in scdump.needed_files() and 'contracts.jsonl.xz' not in scdump.needed_files()
    key = client.post('/data/api-keys', json={'name': 'dump', 'scopes': ['scdump:write']},
                      headers=auth_headers).get_json()['data']['key']
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('_version.json', json.dumps({'version': '5.0.1'}))
        zf.writestr('contracts.jsonl', _jsonl([_contract('n-1', 'Deep Space Hit'), _contract('n-2', 'Other')]))
    buf.seek(0)
    r = client.post('/item/scdump/upload', headers={'X-API-Key': key}, data={'file': (buf, 'x.zip')},
                    content_type='multipart/form-data')
    assert r.status_code == 200, r.get_json()
    offline = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(404)))
    assert S.choose(offline, force=True)['key'] == 'self'
    rows = list(scdata.fetch_scunpacked_rows(offline, C.CONTRACTS_PATH))
    assert [r['UUID'] for r in rows] == ['n-1', 'n-2'] and 'EntitySpawns' not in rows[0]
