"""航線分享連結（src/models/route_share.py、POST/GET /starmap/nav/share）。"""


def _form(**kw):
    return {'start': {'id': 'p1', 'text': 'Lorville'}, 'stops': [{'id': 'p2', 'text': 'Area18', 'on': True}],
            'endMode': 'start', 'shipId': 's1', 'startFuel': {'mode': 'pct', 'value': 80}, **kw}


def test_share_create_and_get(client):
    res = client.post('/starmap/nav/share', json=_form(secret='x', popupResult=False))
    assert res.status_code == 200
    code = res.get_json()['data']['code']
    assert len(code) == 10
    # 同一份表單再分享一次：同一個代碼
    assert client.post('/starmap/nav/share', json=_form()).get_json()['data']['code'] == code
    data = client.get(f'/starmap/nav/share/{code}').get_json()['data']
    assert data['start'] == {'id': 'p1', 'text': 'Lorville'}
    assert data['stops'][0]['id'] == 'p2' and data['stops'][0]['on'] is True
    assert data['endMode'] == 'start' and data['startFuel'] == {'mode': 'pct', 'value': 80}
    assert 'secret' not in data and 'popupResult' not in data, '只存白名單欄位'
    # 不同表單 → 不同代碼
    assert client.post('/starmap/nav/share', json=_form(endMode='none')).get_json()['data']['code'] != code


def test_share_validation(client):
    assert client.post('/starmap/nav/share', json={'stops': []}).status_code == 400
    assert client.post('/starmap/nav/share', data='x', content_type='text/plain').status_code == 400
    big = _form(stops=[{'id': f'p{i}', 'text': 'x' * 190} for i in range(300)],
                startCargo=[{'item': 'y' * 190, 'scu': 1, **{f'k{j}': 'z' * 190 for j in range(18)}} for _ in range(50)])
    assert client.post('/starmap/nav/share', json=big).status_code == 400
    assert client.get('/starmap/nav/share/nope').status_code == 404
