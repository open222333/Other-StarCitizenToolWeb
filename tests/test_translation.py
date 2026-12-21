"""遊戲文字翻譯（sc_translations）—— 全站中文化的唯一來源。

涵蓋：翻譯包格式解析、寫入（串流、沒變不重寫、移除不存在的 key、人工條目
不被覆蓋）、快取隨同步版本作廢、各領域的查法（src/sc_zh.py）、同步任務的
保護與部署後自動補跑、公開的 /item/translations。
"""
from datetime import datetime

import pytest

from src.models import translation as T
from src.mongo import get_db
from src import scdata
import src.sc_zh as Z


# ═══════════════════════════════════════════════════════
#  解析
# ═══════════════════════════════════════════════════════

def test_strip_english_formats():
    # 名稱類：「English\n中文」
    assert T.strip_english('Avenger Stalker\\n復仇者 追獵', 'Avenger Stalker') == '復仇者 追獵'
    # 地點／陣營：「中文（English）」
    assert T.strip_english('羅威爾（Lorville）', 'Lorville') == '羅威爾'
    # 翻譯包前半的英文跟遊戲英文表不一字不差，仍然是「英文\n翻譯」格式
    assert T.strip_english('Heph (Raw)\\n火神石（原礦）', 'Hephaestanite (R)') == '火神石（原礦）'
    # 說明文字裡的 \n 是真正的換行，不能切
    desc = '製造商：聖盾動力\\n定位：攔截機'
    assert T.strip_english(desc, 'Manufacturer: Aegis') == desc
    # 只有翻譯
    assert T.strip_english('截擊', 'Interceptor') == '截擊'


def test_iter_translation_ini_strips_flags_bom_and_comments():
    text = '﻿vehicle_class_interceptor=截擊\n; 註解\nPU_Foo,P=喔\nbroken line\n'
    assert dict(scdata.iter_translation_ini(text)) == {
        'vehicle_class_interceptor': '截擊', 'PU_Foo': '喔'}


def test_iter_translation_entries_joins_english_and_translation():
    labels = {'﻿vehicle_class_interceptor': 'Interceptor',
              'Stanton1_Lorville': 'Lorville',
              'only_english,P': 'Only English'}
    ini = ('vehicle_class_interceptor=截擊\n'
           'Stanton1_Lorville=羅威爾（Lorville）\n'
           'only_in_pack=Pack Name\\n包裡才有\n'
           'no_english_at_all=純中文\n')
    entries = {k: t for k, t, _ in scdata.iter_translation_entries(
        scdata.normalize_labels(labels), ini, 'zh-TW')}
    assert entries['vehicle_class_interceptor'] == {'en': 'Interceptor', 'zh-TW': '截擊'}
    assert entries['Stanton1_Lorville'] == {'en': 'Lorville', 'zh-TW': '羅威爾'}
    assert entries['only_english'] == {'en': 'Only English'}, '英文表的 ,P 旗標也要去掉'
    # 翻譯包有、英文表沒有：英文取中英並列格式的前半
    assert entries['only_in_pack'] == {'en': 'Pack Name', 'zh-TW': '包裡才有'}
    # 兩邊都沒有英文就不收（無從反查）
    assert 'no_english_at_all' not in entries


# ═══════════════════════════════════════════════════════
#  寫入
# ═══════════════════════════════════════════════════════

def _entries(d):
    return ((k, {'en': en, 'zh-TW': zh}, None) for k, (en, zh) in d.items())


def test_replace_source_skips_unchanged_and_removes_stale(client):
    now = datetime.utcnow()
    first = T.replace_source(_entries({'a': ('A', '甲'), 'b': ('B', '乙')}), T.SOURCE_GAME, now)
    assert first == {'seen': 2, 'written': 2, 'retired': 0}

    again = T.replace_source(_entries({'a': ('A', '甲'), 'b': ('B', '乙')}), T.SOURCE_GAME, now)
    assert again['written'] == 0, '內容沒變不該重寫'

    changed = T.replace_source(_entries({'a': ('A', '甲改')}), T.SOURCE_GAME, now)
    assert changed == {'seen': 1, 'written': 1, 'retired': 1}
    assert get_db()[T.COLLECTION].find_one({'_id': 'b'}) is None
    assert get_db()[T.COLLECTION].find_one({'_id': 'a'})['text']['zh-TW'] == '甲改'


def test_game_sync_does_not_touch_manual_entries(client):
    now = datetime.utcnow()
    T.sync_manual(now)
    manual_before = T.count(T.SOURCE_MANUAL)
    assert manual_before > 0
    T.replace_source(_entries({'a': ('A', '甲')}), T.SOURCE_GAME, now)
    T.replace_source(_entries({}), T.SOURCE_GAME, now)
    assert T.count(T.SOURCE_MANUAL) == manual_before


def test_cache_is_invalidated_by_a_new_sync_version(client, seed_translations):
    seed_translations({'Stanton1_Lorville': ('Lorville', '羅威爾')})
    assert Z.location_name_zh('Lorville') == '羅威爾'

    # 同步寫入新翻譯＋新版本 → 不用重啟 process 就查得到新值
    T.replace_source(_entries({'Stanton1_Lorville': ('Lorville', '新譯名')}), T.SOURCE_GAME,
                     datetime.utcnow())
    assert Z.location_name_zh('Lorville') == '羅威爾', '版本還沒換之前用快取'
    T.mark_synced('v2', datetime.utcnow())
    assert Z.location_name_zh('Lorville') == '新譯名'


def test_untranslated_text_counts_as_no_translation(client, seed_translations):
    seed_translations({'Stanton1_Foo': ('Foo', 'Foo')})
    assert Z.location_name_zh('Foo') is None


# ═══════════════════════════════════════════════════════
#  各領域的查法
# ═══════════════════════════════════════════════════════

def test_location_lookup_prefers_location_keys_and_ignores_case(client, seed_translations):
    seed_translations({
        'mission_location_stanton_0061': ('Grim HEX', '任務用的譯名'),
        'Stanton1_Lorville': ('Lorville', '羅威爾'),
        'stanton2_housing_grimhex': ('Grim HEX', '六角灣'),
        'some_mission_text_lorville': ('Lorville', '不該被選到'),
        'AsteroidCluster_MiningBase_Stanton01_Medium_07': ('Mining Base #365-YNZ', '採礦基地 #365-YNZ'),
    })
    assert Z.location_name_zh('Grim Hex') == '六角灣', 'StantonN_ 系列優先於任務地點，不分大小寫'
    assert Z.location_name_zh('Lorville') == '羅威爾'
    assert Z.location_name_zh('Mining Base #365-YNZ') == '採礦基地 #365-YNZ'
    assert Z.location_name_zh('Nowhere') is None


def test_location_lookup_falls_back_to_starmap_keys(client, seed_translations):
    """太空站（People's Service Station 等）的 key 不在地點類前綴底下：查不到時改用星圖地點的規則，
    定居點、倉庫地點才會跟「設置定居點」清單一樣顯示中文。"""
    seed_translations({
        'RR_P2_L4': ("People's Service Station Lambda", '人民服務站 Lambda'),
        'Stanton1_Lorville': ('Lorville', '羅威爾'),
    })
    assert Z.location_name_zh("People's Service Station Lambda") == '人民服務站 Lambda'
    data = client.get('/item/translations', query_string={'domain': 'location',
                                                         'text': "People's Service Station Lambda"}).get_json()['data']
    assert data["People's Service Station Lambda"] == '人民服務站 Lambda'
    assert Z.location_name_zh('Lorville') == '羅威爾'


def test_known_location_names(client, seed_translations):
    seed_translations({
        'Stanton': ('Stanton', '斯坦頓'),
        'Stanton1_Lorville': ('Lorville', '羅威爾'),
        'Stanton1_Lorville_Desc': ('Lorville is the capital…', '說明'),
        'Pyro1_L1': ('PYR1 L1', None),
        # 星球／衛星說明：key 形狀跟地點一樣，值是整段描述，不能出現在地點清單
        'Stanton1_Desc': ('A wealth of ore and other resources are mined on Hurston…', '說明'),
        'Pyro3_desc': ('This icy terrestrial world has a breathable atmosphere…', None),
        'Stanton2c_Desc,P': ('Named after the oldest of the three siblings…', '說明'),
    })
    names = Z.known_location_names()
    assert names == {'Stanton': '斯坦頓', 'Lorville': '羅威爾', 'PYR1 L1': None}


def test_item_lookup_prefers_class_name(client, seed_translations):
    seed_translations({
        'item_NameAEGS_Idris_Mav_Fixed_CIV': ('Fixed Mav Thruster', '聯合式機動推進器'),
        'item_Name_other_same_english': ('Fixed Mav Thruster', '別的譯名'),
    })
    assert Z.item_name_zh('Fixed Mav Thruster', 'AEGS_Idris_Mav_Fixed_CIV') == '聯合式機動推進器'
    assert Z.item_name_zh('Unknown', 'NOPE') is None


def test_mining_lookups(client, seed_translations):
    seed_translations({
        'items_commodities_aluminum_ore': ('Aluminum (Ore)', '鋁礦石'),
        'items_commodities_ice': ('Ice', '冰'),
    })
    assert Z.mining_resource_name_zh('Ore_Aluminum', 'Aluminum (Ore)') == '鋁礦石'
    # 原名查不到時退回去掉 "Raw " 前綴的寫法
    assert Z.mining_resource_name_zh('Raw_Ice', 'Raw Ice') == '冰'
    # 沒給名稱時用 resource_key 還原
    assert Z.mining_resource_name_zh('Raw_Ice') == '冰'
    # 礦床：岩石分類是人工條目，單一礦物的礦床用礦物的查法
    assert Z.mining_deposit_name_zh('Granite Deposit') == '花崗岩礦床'
    assert Z.mining_deposit_name_zh('Aluminum (Ore)') == '鋁礦石'


def test_blueprint_types_are_manual_entries(client, seed_translations):
    seed_translations({})
    assert Z.blueprint_type_zh('WeaponGun') == '載具武器'
    names = Z.blueprint_type_names()
    assert names['PowerPlant'] == '發電機' and len(names) == 27


def test_mission_type_from_translation_pack(client, seed_translations):
    """任務類型（reward_scope）從翻譯包反查：聲望範圍名稱優先，再來是 mobiGlas 合約分類。"""
    seed_translations({
        'RepScope_Assassination_Name': ('Assassination', '暗殺'),
        'RepScope_TransportGuild_Name': ('Hauling', '貨運'),
        'mobiGlas_ui_MissionType_Hauling': ('Hauling', '貨運任務'),
        'mobiglas_ui_Mercenary': ('Mercenary', '僱傭兵'),
        'item_ShipFocus_Mining': ('Mining', '採礦焦點'),
    })
    assert Z.mission_type_zh('Hauling') == '貨運'
    assert Z.mission_type_zh('mercenary') == '僱傭兵'
    assert Z.mission_type_zh('Mining') is None, '其他類別的 key 不算'
    assert Z.mission_type_zh('') is None
    body = client.get('/item/translations?domain=mission_type&text=Assassination').get_json()
    assert body['data'] == {'Assassination': '暗殺'}



def test_reputation_scope_codes_and_ranks(client, seed_translations):
    """聲望種類的內部代號（階級表的 scope）直接當 key 查；別名表處理拼法不同的；階級名稱英文反查。"""
    seed_translations({
        'mobiGlas_Reputation_Standing': ('Standing', '立場'),
        'RepScope_Bounty_Name': ('Bounty Hunting', '賞金獵人'),
        'RepScope_Security_Name': ('Security', '保全'),
        'mobiGlas_Reputation_ScopeTitle_Affinity': ('Affinity', '親和度'),
        'RepScope_Contractor_Rank1': ('Junior Contractor', '初級承包商'),
        'RepStanding_Bounty_Probation_Name': ('Probationary Guild Member', '試用公會成員'),
    })
    assert Z.mission_type_zh('FactionReputation') == '立場'
    assert Z.mission_type_zh('BountyHunter') == '賞金獵人'
    assert Z.mission_type_zh('Security') == '保全'
    assert Z.mission_type_zh('Affinity') == '親和度'
    assert Z.mission_type_zh('NoSuchScope') is None
    assert Z.rep_rank_zh('Junior Contractor') == '初級承包商'
    assert Z.rep_rank_zh('probationary guild member') == '試用公會成員'
    assert Z.rep_rank_zh('Security') is None, '聲望種類名稱不算階級'
    body = client.get('/item/translations?domain=rep_rank&text=Junior Contractor').get_json()
    assert body['data'] == {'Junior Contractor': '初級承包商'}

def test_manual_entries_are_written_at_startup(app):
    """app 啟動（ensure_indexes）就會寫人工條目，不用等第一次同步。"""
    from src.mongo import ensure_indexes
    ensure_indexes()
    assert Z.blueprint_type_zh('WeaponGun') == '載具武器'


# ═══════════════════════════════════════════════════════
#  同步任務
# ═══════════════════════════════════════════════════════

@pytest.fixture
def sync_mod():
    import tasks.scdata_sync as m
    return m


def _fake_sources(monkeypatch, sync_mod, labels, ini):
    monkeypatch.setattr(sync_mod, 'fetch_scunpacked_rows',
                        lambda client, path, expect=list: labels)
    monkeypatch.setattr(sync_mod, 'fetch_translation_ini', lambda client: ini)


def _big_sources(n=1200):
    labels = {f'key_{i}': f'English {i}' for i in range(n)}
    labels['vehicle_class_interceptor'] = 'Interceptor'
    ini = ''.join(f'key_{i}=中文 {i}\n' for i in range(n)) + 'vehicle_class_interceptor=截擊\n'
    return labels, ini


def test_sync_translations_writes_everything(client, sync_mod, monkeypatch):
    labels, ini = _big_sources()
    _fake_sources(monkeypatch, sync_mod, labels, ini)
    result = sync_mod._sync_translations(None, 'run-1', datetime.utcnow())
    assert result['resource'] == 'translations' and result['seen'] == 1201
    assert result['manual'] > 0
    assert T.status()['version'] == 'run-1'
    assert Z.vehicle_role_zh('Interceptor') == '截擊'


def test_sync_translations_refuses_a_truncated_download(client, sync_mod, monkeypatch):
    labels, ini = _big_sources(2000)
    _fake_sources(monkeypatch, sync_mod, labels, ini)
    sync_mod._sync_translations(None, 'run-1', datetime.utcnow())

    # 翻譯包只抓到一小段（例如 GitHub 回了半份）→ 整批跳過，不能把九成翻譯刪掉
    _fake_sources(monkeypatch, sync_mod, labels, 'key_0=中文 0\n' * 10)
    with pytest.raises(sync_mod.ScDataError):
        sync_mod._sync_translations(None, 'run-2', datetime.utcnow())
    assert T.count(T.SOURCE_GAME) == 2001
    assert T.status()['version'] == 'run-1'


def test_heartbeat_bootstraps_translations_once(client, sync_mod, monkeypatch):
    calls = []
    monkeypatch.setattr(sync_mod, '_do_sync', lambda **kw: calls.append(kw) or {'ok': True})
    monkeypatch.setattr(sync_mod, 'dispatch_jobs', lambda keys, by=None: ([], list(keys)))

    sync_mod.check_and_run_scheduled_sync()
    assert calls == [{'translations_only': True}]

    # 30 分鐘內不重試（失敗時不要每 5 分鐘打一次 GitHub）
    sync_mod.check_and_run_scheduled_sync()
    assert calls[1:] != [{'translations_only': True}]


def test_translations_only_runs_do_not_move_the_schedule(client, sync_mod, monkeypatch):
    """部署後自動補跑的「只同步翻譯」只算翻譯那一項，其他項目照樣是「從沒跑過」。"""
    from src.models.sync_schedule import SyncJobs
    monkeypatch.setattr(sync_mod, '_run_job', lambda key, *a: ([], [], True))
    sync_mod._do_sync(translations_only=True)
    assert SyncJobs.is_due(SyncJobs.get('translations'))[1] != 'never_run'
    assert SyncJobs.is_due(SyncJobs.get('items')) == (True, 'never_run')


# ═══════════════════════════════════════════════════════
#  /item/translations（公開）
# ═══════════════════════════════════════════════════════

def test_translations_endpoint_is_public(client, seed_translations):
    seed_translations({'Stanton1_Lorville': ('Lorville', '羅威爾')})
    body = client.get('/item/translations?domain=location&text=Lorville&text=Nowhere').get_json()
    assert body == {'success': True, 'data': {'Lorville': '羅威爾'}}


def test_translations_endpoint_full_lists(client, seed_translations):
    seed_translations({'Stanton1_Lorville': ('Lorville', '羅威爾')})
    types = client.get('/item/translations?domain=blueprint_type').get_json()['data']
    assert types['WeaponGun'] == '載具武器'
    locations = client.get('/item/translations?domain=location').get_json()['data']
    assert locations == {'Lorville': '羅威爾'}


def test_translations_endpoint_validates_input(client):
    assert client.get('/item/translations?domain=nope&text=a').status_code == 400
    assert client.get('/item/translations?domain=item').status_code == 400
    many = '&'.join(f'text=t{i}' for i in range(301))
    assert client.get(f'/item/translations?domain=item&{many}').status_code == 400


def test_ensure_indexes_never_tests_database_truthiness(client):
    """pymongo 的 Database 物件不能做 bool()（會丟 NotImplementedError）——
    `db = db or get_db()` 這種寫法在 mongomock 會過、正式環境 api 直接起不來
    （實際發生過：容器 unhealthy，log 一直印 "Database objects do not implement
    truth value testing"）。這裡用一個同樣禁止 bool() 的包裝確認不會再犯。"""
    real = get_db()

    class StrictDatabase:
        def __bool__(self):
            raise NotImplementedError('Database objects do not implement truth value testing')

        def __getitem__(self, name):
            return real[name]

    T.ensure_indexes(StrictDatabase())
    import pymongo
    fake = pymongo.MongoClient('mongodb://127.0.0.1:1', connect=False)['x']
    with pytest.raises(NotImplementedError):
        bool(fake)   # 確認假設本身：真的 pymongo Database 確實禁止 bool()


# ═══════════════════════════════════════════════════════
#  玩家頁「中文轉碼 › 遊戲文字代碼」查詢
# ═══════════════════════════════════════════════════════

def test_search_game_text(client):
    from tests.test_fleet import _register_player
    T.replace_source(_entries({
        'vehicle_NameAEGS_Avenger_Stalker': ('Aegis Avenger Stalker', '聖盾 復仇者 追獵'),
        'vehicle_NameAEGS_Avenger_Titan': ('Aegis Avenger Titan', '聖盾 復仇者 泰坦'),
        'item_NameAvenger': ('Avenger', '復仇者'),
        'ui_Untranslated': ('Hello', 'Hello'),
    }), T.SOURCE_GAME, datetime.utcnow())

    assert T.guess_search_mode('vehicle_NameAEGS') == 'key'
    assert T.guess_search_mode('復仇者') == 'zh'
    assert T.guess_search_mode('avenger titan') == 'en'

    rows, mode = T.search('vehicle_nameaegs_avenger_stalker', mode='key')
    assert mode == 'key' and rows[0]['key'] == 'vehicle_NameAEGS_Avenger_Stalker' and rows[0]['zh'] == '聖盾 復仇者 追獵'
    rows, _ = T.search('vehicle_NameAEGS_Avenger')
    assert {r['key'] for r in rows} == {'vehicle_NameAEGS_Avenger_Stalker', 'vehicle_NameAEGS_Avenger_Titan'}
    rows, mode = T.search('復仇者')
    assert mode == 'zh' and rows[0]['key'] == 'item_NameAvenger', '最短的排前面'
    rows, mode = T.search('titan')
    assert mode == 'en' and [r['key'] for r in rows] == ['vehicle_NameAEGS_Avenger_Titan']
    rows, _ = T.search('ui_Untranslated', mode='key')
    assert rows[0]['zh'] is None, '跟英文一樣的不算翻譯'
    assert T.search('  ')[0] == []
    assert T.search('a.(b', mode='en')[0] == [], '正則字元要跳脫'

    url = '/player/game-text'
    assert client.get(url + '?q=x').status_code == 200  # 不登入也能用（@public_api）
    player = _register_player(client, 'TextPilot', 'Text')
    body = client.get(url, query_string={'q': '泰坦'}, headers=player).get_json()
    assert body['mode'] == 'zh' and body['data'][0]['key'] == 'vehicle_NameAEGS_Avenger_Titan'


def test_manufacturer_names_by_code(client, seed_translations):
    """廠商：翻譯包以代碼為 key（manufacturer_Name<代碼>），介紹文字 manufacturer_Desc<代碼> 不收。"""
    seed_translations({
        'manufacturer_NameCRUS': ('Crusader Industries', '十字軍工業'),
        'manufacturer_NameRSI': ('Roberts Space Industries', '羅伯茲太空工業'),
        'manufacturer_DescCRUS': ('Crusader is…', '十字軍是…'),
        'manufacturer_NameXNAA': ('Aopoa', None),
    })
    assert Z.manufacturer_names() == {'CRUS': '十字軍工業', 'RSI': '羅伯茲太空工業'}
    assert Z.manufacturer_zh('CRUS') == '十字軍工業'
    assert Z.manufacturer_zh('Crusader Industries') == '十字軍工業'
    data = client.get('/item/translations?domain=manufacturer').get_json()['data']
    assert data['RSI'] == '羅伯茲太空工業' and 'XNAA' not in data
    data = client.get('/item/translations?domain=manufacturer&text=CRUS').get_json()['data']
    assert data == {'CRUS': '十字軍工業'}


def test_item_description_lookup(client, seed_translations):
    """物品說明：item_Desc<class_name> 優先，再用英文說明反查 item_Desc*（換行寫法不同也算）；字面 \\n 換成換行。"""
    from src.models.item_stats import describe
    from src.mongo import get_db
    seed_translations({
        'item_DescMISL_S01_IR_VNCL_Arrow': ('Manufacturer: Vanduul\\nSize: 1', '製造商：剜度\\n尺寸：1'),
        'item_Desc_Bottle_Quantainium': ('A novelty bottle. Twist the cap!', '新奇的水壺。旋開蓋子！'),
        'mission_desc_same_text': ('A novelty bottle. Twist the cap!', '別的說明'),
    })
    assert Z.item_desc_zh('MISL_S01_IR_VNCL_Arrow', '') == '製造商：剜度\n尺寸：1'
    assert Z.item_desc_zh('NOPE', 'A novelty bottle.\nTwist the cap!') == '新奇的水壺。旋開蓋子！', '換行寫法不同也算'
    assert Z.item_desc_zh('NOPE', 'A novelty bottle. Twist the cap!') == '新奇的水壺。旋開蓋子！'
    assert Z.item_desc_zh('NOPE', 'Unknown text') is None
    get_db()['item_master'].insert_one({'_id': 'i1', 'class_name': 'NOPE', 'description_en': 'A novelty bottle. Twist the cap!',
                                        'raw': {'description_data': [{'name': 'Size', 'value': '1'}]}})
    d = describe('i1')
    assert d['description'] == '新奇的水壺。旋開蓋子！' and d['description_en'].startswith('A novelty')
    get_db()['item_master'].insert_one({'_id': 'i2', 'description_en': 'Plain', 'raw': {}})
    assert describe('i2')['description'] == 'Plain' and describe('i2')['description_zh'] is None


def test_item_description_falls_back_to_wiki_simplified(client, seed_translations, monkeypatch):
    """翻譯包沒有的物品說明：用 Wiki 自帶的簡體中文（raw.description.zh_CN）轉繁體，標來源 wiki_cn；套件沒裝就顯示英文。"""
    from src.models.item_stats import describe
    from src.mongo import get_db
    seed_translations({})
    get_db()['item_master'].insert_one({'_id': 'c1', 'class_name': 'NOPE', 'description_en': 'Missile',
                                        'raw': {'description': {'en_EN': 'Missile', 'zh_CN': '制造商：万度\\n导弹'}}})
    d = describe('c1')
    assert d['description'] == '製造商：萬度\n導彈' and d['description_zh_source'] == 'wiki_cn'
    monkeypatch.setattr(Z, '_S2T', False)
    d = describe('c1')
    assert d['description'] == 'Missile' and d['description_zh_source'] is None


def test_manufacturer_names_alias_master_codes(client, seed_translations):
    """主檔（Wiki）廠商代碼跟翻譯包 key 不同時：先用英文全名查，再比英文第一個字（唯一才用）。"""
    from src.mongo import get_db
    seed_translations({
        'manufacturer_NameORIG': ('Origin Jumpworks GmbH', '起源'),
        'manufacturer_NameGRIN': ('Greycat Industrial', '灰貓工業'),
        'manufacturer_NameGRYM': ("Grey's Market", '格雷'),
        'manufacturer_NameCRUS': ('Crusader Industries', '十字軍工業'),
    })
    get_db()['vehicle_master'].insert_many([
        {'_id': 'a', 'manufacturer_code': 'OJW', 'manufacturer_name': 'Origin Jumpworks'},
        {'_id': 'b', 'manufacturer_code': 'GREY', 'manufacturer_name': "Grey's Market"},
        {'_id': 'c', 'manufacturer_code': 'CRUS', 'manufacturer_name': 'Crusader Industries'},
        {'_id': 'd', 'manufacturer_code': 'ZZZ', 'manufacturer_name': 'Nobody Corp'},
    ])
    names = Z.manufacturer_names()
    assert names['OJW'] == '起源' and names['GREY'] == '格雷' and names['CRUS'] == '十字軍工業'
    assert 'ZZZ' not in names
