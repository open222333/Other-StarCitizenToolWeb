"""艦船圖片（src/ship_images.py、GET /item/vehicles/<uuid>/image/<size>、同步項目 ship_images）。"""
import pytest

from src import ship_images as S
from src.models.item import VehicleMaster
from src.mongo import get_db

JPG = b'\xff\xd8\xff\xe0' + b'x' * 200


def _ship(rid, name, maker='Crusader Industries', slug=None):
    slug = slug or f'm{rid}'
    return {'id': rid, 'name': name, 'url': f'/pledge/ships/{slug}', 'manufacturer': {'name': maker, 'code': 'CRUS'},
            'media': [{'time_modified': '2026-05-19', 'images': {
                'store_small': f'https://media.robertsspaceindustries.com/{slug}/store_small.jpg',
                'store_large': f'https://media.robertsspaceindustries.com/{slug}/store_large.jpg'}}]}


class FakeRes:
    def __init__(self, status=200, data=None, content=b''):
        self.status_code, self._data, self.content = status, data, content

    def json(self):
        return self._data


class FakeClient:
    def __init__(self, ships, broken=()):
        self.ships, self.broken, self.calls = ships, set(broken), []

    def get(self, url):
        self.calls.append(url)
        if url == S.MATRIX_URL:
            return FakeRes(data={'data': self.ships})
        if any(b in url for b in self.broken):
            return FakeRes(status=500)
        return FakeRes(content=JPG + url.encode())


@pytest.fixture
def env(app, tmp_path, monkeypatch):
    monkeypatch.setenv('SHIP_IMAGES_DIR', str(tmp_path))
    monkeypatch.setattr(S, 'MIN_ROWS', 1)
    monkeypatch.setattr(S, 'DOWNLOAD_GAP_S', 0)
    get_db()['vehicle_master'].insert_many([
        {'_id': 'v-c2', 'name': 'C2 Hercules', 'manufacturer_name': 'Crusader Industries', 'is_current': True,
         'is_spaceship': True},
        {'_id': 'v-m2', 'name': 'M2 Hercules', 'manufacturer_name': 'Crusader Industries', 'is_current': True,
         'is_spaceship': True},
    ])
    return tmp_path


def test_parse_matrix_skips_rows_without_images():
    rows = S.parse_matrix({'data': [_ship(1, 'C2 Hercules'), {'id': 2, 'name': 'No media', 'media': []},
                                    {**_ship(3, 'Evil'), 'media': [{'images': {'store_small': 'https://evil.test/a.jpg',
                                                                                'store_large': 'https://evil.test/b.jpg'}}]}]})
    assert [r['name'] for r in rows] == ['C2 Hercules']
    assert rows[0]['page_url'] == 'https://robertsspaceindustries.com/pledge/ships/m1'
    with pytest.raises(S.ShipImageError):
        S.parse_matrix({'nope': 1})


def test_sync_downloads_only_when_needed(env):
    client = FakeClient([_ship(1, 'C2 Hercules'), _ship(2, 'M2 Hercules'), _ship(3, 'Unknown Concept')])
    st = S.sync(client)
    assert (st['seen'], st['matched'], st['downloaded'], st['unmatched']) == (3, 2, 2, 0)
    assert len(client.calls) == 5, '只下載有載具用到的圖（Unknown Concept 沒有載具）'
    assert (env / 'rsi' / '1' / 'thumb.jpg').read_bytes().startswith(JPG)
    doc = get_db()['ship_images'].find_one({'_id': 'v-c2'})
    assert doc['rsi_id'] == 1 and doc['sizes'] == ['thumb', 'medium'] and doc['matched_by'] == 'name'
    assert doc['source_url'].endswith('/pledge/ships/m1') and 'Cloud Imperium' in doc['credit']

    # 第二次：都正常 → 不下載
    client.calls.clear()
    st = S.sync(client)
    assert st['downloaded'] == 0 and st['skipped'] == 2 and client.calls == [S.MATRIX_URL]

    # 檔案不見、壞掉（checksum 不符）、網址變了 → 只補那幾張
    (env / 'rsi' / '1' / 'thumb.jpg').unlink()
    (env / 'rsi' / '2' / 'medium.jpg').write_bytes(b'broken')
    client.calls.clear()
    st = S.sync(client)
    assert st['downloaded'] == 2 and sorted(c.rsplit('/', 1)[-1] for c in client.calls[1:]) == ['store_large.jpg', 'store_small.jpg']
    client.ships[0] = _ship(1, 'C2 Hercules', slug='new')
    client.calls.clear()
    S.sync(client)
    assert all('/new/' in c for c in client.calls[1:]) and len(client.calls) == 3


def test_duplicates_and_variants_share_one_file(env):
    get_db()['vehicle_master'].insert_many([
        {'_id': 'v-c2-dup', 'name': 'C2 Hercules', 'manufacturer_name': 'Crusader Industries', 'is_current': True},
        {'_id': 'v-a2', 'name': 'A2 Hercules Starlifter', 'manufacturer_name': 'Crusader Industries', 'is_current': True},
        {'_id': 'v-c2-wik', 'name': 'C2 Hercules Wikelo War Special', 'manufacturer_name': 'Crusader Industries',
         'is_current': True},
        {'_id': 'v-ballista', 'name': 'HM6 Ballista Snowblind', 'manufacturer_name': 'Anvil Aerospace', 'is_current': True},
        {'_id': 'v-600i', 'name': '600i', 'manufacturer_name': 'Origin Jumpworks', 'is_current': True},
        {'_id': 'v-hulld', 'name': 'Hull D', 'manufacturer_name': 'MISC', 'is_current': True},
    ])
    client = FakeClient([_ship(1, 'C2 Hercules'), _ship(2, 'M2 Hercules'), _ship(3, 'A2 Hercules'),
                         _ship(4, 'Anvil Ballista Snowblind', maker='Anvil Aerospace'),
                         _ship(5, '600i Touring', maker='Origin Jumpworks'), _ship(6, 'Hull A', maker='MISC')])
    st = S.sync(client)
    col = get_db()['ship_images']
    assert col.find_one({'_id': 'v-c2-dup'})['rsi_id'] == 1, '同名重複的每筆都有圖'
    assert col.find_one({'_id': 'v-a2'})['rsi_id'] == 3
    wik = col.find_one({'_id': 'v-c2-wik'})
    assert wik['rsi_id'] == 1 and wik['inherited'] is True
    assert col.find_one({'_id': 'v-ballista'})['rsi_id'] == 4
    assert col.find_one({'_id': 'v-600i'})['rsi_id'] == 5
    assert col.find_one({'_id': 'v-hulld'}) is None and 'Hull D' in st['unmatched_names']
    assert st['downloaded'] == 5, 'C2 的圖只下載一次'
    info = S.infos_for(['v-c2', 'v-c2-dup', 'v-c2-wik'])
    assert info['v-c2']['thumb'] == info['v-c2-wik']['thumb'] and info['v-c2-wik']['inherited']


def test_sync_failure_keeps_old_file_and_records_error(env):
    S.sync(FakeClient([_ship(1, 'C2 Hercules')]))
    old = (env / 'rsi' / '1' / 'medium.jpg').read_bytes()
    st = S.sync(FakeClient([_ship(1, 'C2 Hercules', slug='changed')], broken=['store_large']))
    assert st['failed'] == 1 and 'C2 Hercules' in st['errors'][0]
    assert (env / 'rsi' / '1' / 'medium.jpg').read_bytes() == old, '下載失敗不刪舊圖'
    assert get_db()['ship_images'].find_one({'_id': 'v-c2'})['last_error']


def test_legacy_uuid_dirs_removed(env):
    old = env / 'v-c2'
    old.mkdir()
    (old / 'thumb.jpg').write_bytes(JPG)
    keep = env / 'notes'
    keep.mkdir()
    (keep / 'readme.txt').write_text('x')
    st = S.sync(FakeClient([_ship(1, 'C2 Hercules')]))
    assert st['legacy_removed'] == 1 and not old.exists() and keep.exists()


def test_matrix_too_small_fails(env, monkeypatch):
    monkeypatch.setattr(S, 'MIN_ROWS', 5)
    with pytest.raises(S.ShipImageError):
        S.sync(FakeClient([_ship(1, 'C2 Hercules')]))


def test_vehicle_rows_carry_image_and_endpoint_serves_file(env, client):
    S.sync(FakeClient([_ship(1, 'C2 Hercules')]))
    rows = VehicleMaster.with_type([{'_id': 'v-c2', 'name': 'C2 Hercules'}, {'_id': 'v-m2', 'name': 'M2 Hercules'}])
    assert rows[1]['image'] is None
    img = rows[0]['image']
    assert img['thumb'].startswith('/item/ship-images/1/thumb?v=') and 'credit' in img and img['inherited'] is False
    res = client.get(img['thumb'])
    assert res.status_code == 200 and res.mimetype == 'image/jpeg' and 'immutable' in res.headers['Cache-Control']
    assert res.data.startswith(JPG)
    assert client.get('/item/ship-images/2/thumb').status_code == 404
    assert client.get('/item/ship-images/1/source').status_code == 404
    assert client.get('/item/ship-images/..%2F..%2Fetc/thumb').status_code == 404


def test_file_path_rejects_bad_input(env):
    assert S.file_path('../x', 'thumb') is None and S.file_path('1', 'big') is None
    assert S.file_path(12, 'thumb') == env / 'rsi' / '12' / 'thumb.jpg'


def test_sync_guard_when_far_fewer_matches(env):
    """對到的載具少於原本有圖的 80%：整輪失敗、不下架（待辦 AA5）。"""
    S.sync(FakeClient([_ship(1, 'C2 Hercules'), _ship(2, 'M2 Hercules')]))
    get_db()['vehicle_master'].update_many({}, {'$set': {'name': 'Renamed'}})
    import pytest as _pytest
    with _pytest.raises(S.ShipImageError, match='80%'):
        S.sync(FakeClient([_ship(1, 'C2 Hercules'), _ship(2, 'M2 Hercules')]))
    assert get_db()['ship_images'].count_documents({'is_current': True}) == 2, '舊的圖不下架'
