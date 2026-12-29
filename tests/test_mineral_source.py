"""礦物取得方式（src/models/mineral_source.py、app/mining/view.py 的 /mining/sources）。"""


def test_crud_and_validation(client, auth_headers):
    assert client.get('/mining/sources').get_json()['data'] == []
    body = {'resource_name': 'Carinite', 'methods': ['special', 'cave'], 'description': '先完成 **特殊行動**',
            'locations': ['Pyro', 'Pyro', ' '], 'source_url': 'https://example.com/x'}
    res = client.put('/mining/sources/Carinite', json=body, headers=auth_headers)
    assert res.status_code == 200
    data = client.get('/mining/sources').get_json()
    assert data['methods_label']['special'] == '特殊行動'
    row = data['data'][0]
    assert row['key'] == 'Carinite' and row['methods'] == ['special', 'cave'] and row['locations'] == ['Pyro']
    assert row['updated_at'].endswith('Z')
    # 改：整筆覆寫
    client.put('/mining/sources/Carinite', json={'methods': ['event']}, headers=auth_headers)
    assert client.get('/mining/sources').get_json()['data'][0]['methods'] == ['event']
    # 驗證
    for bad in ({'methods': ['nope']}, {'methods': []}, {'methods': ['special'], 'source_url': 'javascript:alert(1)'},
                {'methods': 'special'}, {'methods': ['special'], 'description': 'x' * 5001}):
        assert client.put('/mining/sources/Carinite', json=bad, headers=auth_headers).status_code == 400, bad
    # 刪除
    assert client.delete('/mining/sources/Carinite', headers=auth_headers).status_code == 200
    assert client.delete('/mining/sources/Carinite', headers=auth_headers).status_code == 404
    assert client.get('/mining/sources').get_json()['data'] == []


def test_write_requires_admin(client):
    assert client.put('/mining/sources/Carinite', json={'methods': ['special']}).status_code in (401, 403)
    assert client.delete('/mining/sources/Carinite').status_code in (401, 403)


def test_auto_sources_skip_refined(app):
    """精煉品（同名原礦有產地）不算需特殊取得；原礦自己也沒產地的照列。"""
    from src.models.mineral_source import auto_sources
    from src.mongo import get_db
    base = {'is_mineable': True, 'is_current': True, 'methods': [], 'location_count': 0}
    get_db()['commodity_master'].insert_many([
        {**base, '_id': '1', 'key': 'Copper', 'name': 'Copper'},
        {**base, '_id': '2', 'key': 'OreCopper', 'name': 'Copper (Ore)', 'methods': ['Ship'], 'location_count': 104},
        {**base, '_id': '3', 'key': 'Silicon', 'name': 'Silicon'},
        {**base, '_id': '4', 'key': 'RawSilicon', 'name': 'Raw Silicon', 'methods': ['Ship'], 'location_count': 9},
        {**base, '_id': '5', 'key': 'OreJaclium', 'name': 'Jaclium (Ore)'},
        {**base, '_id': '6', 'key': 'CarinitePure', 'name': 'Carinite (Pure)'},
        {**base, '_id': '7', 'key': 'Iron', 'name': 'Iron', 'methods': ['Ship'], 'location_count': 3},
        {**base, '_id': '8', 'key': 'NoName', 'name': ''},
    ])
    assert set(auto_sources()) == {'OreJaclium', 'CarinitePure', 'NoName'}


def test_auto_sources_from_commodities(client):
    """Wiki API 標成可開採、卻沒有產地的礦物（例如 Carinite）自動列為「需特殊取得」；有產地的不列。"""
    from src.mongo import get_db
    get_db()['commodity_master'].insert_many([
        {'_id': 'c1', 'key': 'Carinite', 'name': 'Carinite', 'is_mineable': True, 'is_current': True,
         'methods': [], 'location_count': 0, 'description': 'A rare mineral', 'web_url': 'https://w/carinite'},
        {'_id': 'c2', 'key': 'Iron', 'name': 'Iron', 'is_mineable': True, 'is_current': True,
         'methods': ['Ship'], 'location_count': 5},
        # 舊資料（還沒重新同步，新欄位不在）：從 raw 判斷
        {'_id': 'c3', 'key': 'Beradom', 'name': 'Beradom', 'is_mineable': True, 'is_current': True,
         'raw': {'methods': ['GroundVehicle'], 'locations': [{}]}},
        {'_id': 'c4', 'key': 'Water', 'name': 'Water', 'is_mineable': False, 'is_current': True, 'methods': []},
    ])
    body = client.get('/mining/sources').get_json()
    assert [a['key'] for a in body['auto']] == ['Carinite']
    a = body['auto'][0]
    assert a['methods'] == ['unplaced'] and a['description_en'] == 'A rare mineral'
    assert body['methods_label']['unplaced'] == '需特殊取得'


CARINITE_WIKITEXT = """{{Entity
|uuid = d7d39082
|name = Carinite
}}

'''Carinite''' is a deep-red-colored harvestable mineral found only on [[Aberdeen]] and [[Daymar]].<ref name=":0">{{Cite game|build=4.2}}</ref>

== Description ==
{{Entity/Description}}

== Acquisition ==
{{Entity/Availability}}

== Harvest locations ==
{| class="wikitable sortable"
!Locations
|-
!System
!Planet/ Moon
|-
|[[Stanton system|Stanton]]
|[[Aberdeen]] and [[Daymar]], caves exposed by the hathor orbital laser platforms
|-
|}

== References ==
<references/>
"""


def test_wiki_note_parse():
    from src import mineral_wiki as W
    note = W.parse_note(CARINITE_WIKITEXT)
    assert note['lead'] == 'Carinite is a deep-red-colored harvestable mineral found only on Aberdeen and Daymar.'
    assert note['locations'] == ['Stanton：Aberdeen and Daymar, caves exposed by the hathor orbital laser platforms']
    assert W.page_titles('Jaclium (Ore)') == ['Jaclium (Ore)', 'Jaclium']
    assert W.parse_note('{{Entity}}\n== Acquisition ==\n{{Entity/Availability}}') == {'lead': '', 'locations': []}


def test_wiki_note_refresh_and_api(client):
    """同步「商品」後抓特殊礦物的 Wiki 頁面（頁名去掉括號再試），存起來給 /mining/sources；抓不到的保留舊的。"""
    import httpx
    from src import mineral_wiki as W
    from src.mongo import get_db
    get_db()['commodity_master'].insert_many([
        {'_id': 'c1', 'key': 'Carinite', 'name': 'Carinite', 'is_mineable': True, 'is_current': True,
         'methods': [], 'location_count': 0},
        {'_id': 'c2', 'key': 'Jaclium', 'name': 'Jaclium (Ore)', 'is_mineable': True, 'is_current': True,
         'methods': [], 'location_count': 0},
    ])

    def handler(request):
        page = request.url.params.get('page')
        if page == 'Carinite':
            return httpx.Response(200, json={'parse': {'title': 'Carinite', 'wikitext': CARINITE_WIKITEXT}})
        return httpx.Response(200, json={'error': {'code': 'missingtitle'}})
    out = W.refresh(httpx.Client(transport=httpx.MockTransport(handler)))
    assert out == {'saved': 1, 'missing': 1, 'failed': 0}
    auto = {a['key']: a for a in client.get('/mining/sources').get_json()['auto']}
    note = auto['Carinite']['wiki_note']
    assert note['url'] == 'https://starcitizen.tools/Carinite' and note['locations'][0].startswith('Stanton：')
    assert auto['Jaclium']['wiki_note'] is None

    def boom(request):
        raise httpx.ConnectError('down', request=request)
    assert W.refresh(httpx.Client(transport=httpx.MockTransport(boom)))['failed'] == 2
    assert get_db()['mineral_wiki_notes'].find_one({'_id': 'Carinite'})['lead'], '失敗時保留上次抓到的'
