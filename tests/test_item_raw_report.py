"""物品原始資料欄位檢查（src/item_raw_report.py）。"""
from src import item_raw_report
from src.mongo import get_db


def test_item_raw_report(app, capsys):
    get_db()['item_master'].insert_many([
        {'_id': 'm1', 'name': 'MedPen', 'type': 'FPS_Consumable', 'sub_type': 'Medical', 'is_current': True,
         'description_en': 'Heals you', 'raw': {'description': {'en_EN': 'Heals you'}, 'description_data': [{'name': 'Effect', 'value': 'Heal'}],
                                          'consumable': {'effects': ['Heal'], 'volume': 1}}},
        {'_id': 'a1', 'name': 'Scope 4x', 'type': 'WeaponAttachment', 'sub_type': 'IronSight', 'is_current': True,
         'raw': {'weapon_attachment': {'zoom': 4}}},
        {'_id': 'x', 'name': 'Old', 'type': 'Food', 'is_current': False, 'raw': {}},
    ])
    out = {g['group']: g for g in item_raw_report.report(item_raw_report.DEFAULT_TYPES)}
    assert set(out) == {'FPS_Consumable/Medical', 'WeaponAttachment/IronSight'}
    med = out['FPS_Consumable/Medical']
    assert ('consumable.effects', 1) in med['fields'] and med['desc_names'] == [('Effect', 1)] and med['desc_zh'] == 0
    assert 'consumable' in med['samples'][0]['blocks'] and 'description' not in med['samples'][0]['blocks']
    assert [g['group'] for g in item_raw_report.report(name='scope')] == ['WeaponAttachment/IronSight']
    item_raw_report.main(['--name', 'medpen', '--samples', '1'])
    text = capsys.readouterr().out
    assert 'consumable' in text and 'MedPen' in text
