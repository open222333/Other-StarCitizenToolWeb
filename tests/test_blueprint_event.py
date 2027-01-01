"""限時活動進度獎勵的藍圖（src/models/blueprint_event.py）：FR-76 這種任務資料庫對不到的。"""

import pytest

from src import scdata
from src.models.blueprint_event import event_of
from src.mongo import get_db


def test_event_of():
    ev = event_of(['BP_REWARDS_Xenothreat2_85_02', 'BP_REWARDS_Xenothreat2_100_01'])
    assert (ev['name'], ev['progress']) == ('Return of XenoThreat', 85), '好幾組取最早解鎖的'
    assert event_of(['BP_REWARD_cds_combat_heavy_core_01_02_02', 'BP_REWARDS_FullStrikeOnStationB', None]) is None
    assert event_of(None) is None


def test_reward_pools_mapped():
    doc = scdata.map_blueprint_quality({'UUID': 'x', 'Availability': {
        'Default': False, 'RewardPools': [{'UUID': 'p', 'Key': 'BP_REWARDS_Xenothreat2_85_02'}, {'UUID': 'q'}]}})
    assert doc['reward_pools'] == ['BP_REWARDS_Xenothreat2_85_02']


@pytest.fixture
def event_bp(app):
    db = get_db()
    db['blueprint_master'].insert_many([
        {'_id': 'fr76', 'name': 'FR-76', 'is_current': True, 'is_available_by_default': False},
        {'_id': 'plain', 'name': 'Plain', 'is_current': True, 'is_available_by_default': False}])
    db['blueprint_quality_master'].insert_many([
        {'_id': 'fr76', 'reward_pools': ['BP_REWARDS_Xenothreat2_85_02']},
        {'_id': 'plain', 'reward_pools': ['BP_REWARDS_Other']}])


def test_master_shows_event(client, auth_headers, event_bp):
    rows = client.get('/blueprint/master?has_missions=1', headers=auth_headers).get_json()['data']
    assert [(r['_id'], r['mission_count'], r['event']['progress']) for r in rows] == [('fr76', 0, 85)]
    rows = {r['_id']: r for r in client.get('/blueprint/master', headers=auth_headers).get_json()['data']}
    assert 'event' not in rows['plain']
    one = client.get('/blueprint/master/fr76', headers=auth_headers).get_json()['data']
    assert one['event']['name'] == 'Return of XenoThreat'
