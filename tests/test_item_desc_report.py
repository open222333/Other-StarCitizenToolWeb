"""物品說明對不到中文的原因（src/item_desc_report.py）。"""
from src import item_desc_report as R
from src.mongo import get_db


def test_item_desc_report(client, seed_translations, capsys):
    seed_translations({
        'item_DescHAS_KEY': ('Has key text', None),                                   # 有條目沒中文
        'item_Desc_Variant_ODD_CLASS_01': ('Odd', '怪'),                               # key 寫法不同
        'mission_desc_x': ('Lives elsewhere in the pack', '別處'),                     # 別類條目
        'item_DescOTHER': ('The quick brown fox jumps over the lazy dog, version two.', '狐狸'),  # 開頭對得到
        'item_DescOK': ('Fine', '好'),
    })
    rows = [('a', 'HAS_KEY', 'Has key text'), ('b', 'ODD_CLASS', 'Odd text'), ('c', 'X1', 'Lives elsewhere in the pack'),
            ('d', 'X2', 'The quick brown fox jumps over the lazy dog, version one.'), ('e', 'X3', 'Nothing like it'),
            ('f', 'OK', 'Fine')]
    get_db()['item_master'].insert_many([{'_id': i, 'name': i, 'class_name': c, 'type': 'Food', 'is_current': True,
                                          'description_en': en, 'raw': {'description': {'zh_CN': '简体'} if i == 'e' else {}}}
                                         for i, c, en in rows])
    d = R.report()
    assert d['total'] == 6 and d['matched'] == 1
    assert dict(d['reasons']) == {'untranslated': 1, 'key_differs': 1, 'other_prefix': 1, 'text_differs': 1, 'missing': 1}
    assert d['cn']['missing'] == 1
    R.main([])
    assert '翻譯包完全沒有' in capsys.readouterr().out
