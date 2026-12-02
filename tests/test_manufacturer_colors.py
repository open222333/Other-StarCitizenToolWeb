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
