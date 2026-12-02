"""後台可直接修改的系統設定（`app_settings` collection，一個設定一筆，_id = 設定名稱）。

- 玩家頁分頁的排列順序（PlayerTabOrder，後台「系統設定」）
- 玩家頁分頁的開放狀態（PlayerTabAccess：開放／預設不顯示／不開放，後台「系統設定」）
- 物品類型分組（ItemTypeGroups：物品類型多選篩選的分段，後台「系統設定」）

UEX Corp API token：後台「資料同步排程」頁可以直接填，不用再改 `.env`
重啟容器。後台填的優先；沒填就退回環境變數 `UEX_API_TOKEN`（舊的設定方式照樣能用）。

Discord 機器人的 token 與伺服器 ID（DiscordBotSetting）：後台「系統設定 › Discord 機器人」填，
一樣是後台填的優先、沒填退回環境變數 DISCORD_TOKEN／DISCORD_GUILD_ID。機器人每 30 秒讀一次，
變了就自己重新連線（bot/main.py），不用重啟容器；連線狀態寫在 `bot_status` collection 給後台看。

token 是機密：API 只回「有沒有設定、來源、末 4 碼」，**不會把完整 token 回給前端**，
也不寫進操作紀錄。
"""

import re
from datetime import datetime

from src import DISCORD_GUILD_ID, DISCORD_TOKEN, UEX_API_TOKEN
from src.mongo import get_db

UEX_TOKEN_ID = 'uex_api_token'
UEX_TOKEN_MAX = 500


def _col():
    return get_db()['app_settings']


def _mask(token: str) -> str:
    return '••••' + token[-4:] if len(token) > 4 else '••••'


class UexToken:
    """UEX API token：後台設定（DB）優先，其次環境變數。"""

    @staticmethod
    def get() -> str:
        doc = _col().find_one({'_id': UEX_TOKEN_ID}) or {}
        return (doc.get('value') or '').strip() or UEX_API_TOKEN

    @staticmethod
    def status() -> dict:
        doc = _col().find_one({'_id': UEX_TOKEN_ID}) or {}
        value = (doc.get('value') or '').strip()
        if value:
            return {'configured': True, 'source': 'admin', 'masked': _mask(value),
                    'updated_at': doc.get('updated_at'), 'updated_by': doc.get('updated_by')}
        if UEX_API_TOKEN:
            return {'configured': True, 'source': 'env', 'masked': _mask(UEX_API_TOKEN),
                    'updated_at': None, 'updated_by': None}
        return {'configured': False, 'source': None, 'masked': '',
                'updated_at': None, 'updated_by': None}

    @staticmethod
    def set(token, updated_by=None) -> dict:
        """存後台填的 token；空字串＝清掉（改回用環境變數）。格式不對丟 ValueError。"""
        if not isinstance(token, str):
            raise ValueError('token 格式錯誤')
        token = token.strip()
        if len(token) > UEX_TOKEN_MAX or any(c.isspace() for c in token):
            raise ValueError('token 格式錯誤（不能有空白，最多 500 字）')
        if token:
            _col().update_one({'_id': UEX_TOKEN_ID}, {'$set': {
                'value': token, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}},
                upsert=True)
        else:
            _col().delete_one({'_id': UEX_TOKEN_ID})
        return UexToken.status()


DISCORD_BOT_ID = 'discord_bot'
DISCORD_TOKEN_MAX = 200
_GUILD_RE = re.compile(r'^\d{15,22}$')
#: 機器人的心跳多久沒更新就當成離線（機器人每 30 秒寫一次）
BOT_STALE_SECONDS = 180


class DiscordBotSetting:
    """Discord 機器人的 token 與伺服器 ID：後台設定（DB）優先，其次環境變數（各欄位分開判斷）。"""

    @staticmethod
    def _doc() -> dict:
        return _col().find_one({'_id': DISCORD_BOT_ID}) or {}

    @classmethod
    def get(cls) -> tuple:
        """(token, guild_id, message_content)；token／伺服器 ID 都沒有就是空字串。
        message_content＝AI 問答可以直接打字追問（回覆機器人的回答或 @機器人）（要在 Developer Portal 開 Message Content Intent）。"""
        doc = cls._doc()
        token = (doc.get('token') or '').strip() or DISCORD_TOKEN
        guild = (doc.get('guild_id') or '').strip() or DISCORD_GUILD_ID
        return token, guild, bool(doc.get('message_content'))

    @classmethod
    def status(cls) -> dict:
        doc = cls._doc()
        token = (doc.get('token') or '').strip()
        guild = (doc.get('guild_id') or '').strip()
        return {
            'token': {'configured': bool(token or DISCORD_TOKEN),
                      'source': 'admin' if token else ('env' if DISCORD_TOKEN else None),
                      'masked': _mask(token or DISCORD_TOKEN) if (token or DISCORD_TOKEN) else ''},
            'guild_id': guild or DISCORD_GUILD_ID,
            'guild_source': 'admin' if guild else ('env' if DISCORD_GUILD_ID else None),
            'message_content': bool(doc.get('message_content')),
            'updated_at': doc.get('updated_at'), 'updated_by': doc.get('updated_by'),
            'bot': cls.bot_status(),
        }

    @classmethod
    def set(cls, data: dict, updated_by=None) -> dict:
        """部分更新：token（沒帶＝不動、空字串＝清掉改回環境變數）、guild_id（空字串＝清掉）、message_content（開關）。
        格式不對丟 ValueError。"""
        if not isinstance(data, dict):
            raise ValueError('設定格式錯誤')
        sets, unsets = {}, {}
        if 'token' in data:
            token = data['token']
            if not isinstance(token, str):
                raise ValueError('token 格式錯誤')
            token = token.strip()
            if len(token) > DISCORD_TOKEN_MAX or any(c.isspace() for c in token):
                raise ValueError('token 格式錯誤（不能有空白，最多 200 字）')
            if token:
                sets['token'] = token
            else:
                unsets['token'] = ''
        if 'guild_id' in data:
            guild = data['guild_id']
            guild = str(guild).strip() if isinstance(guild, (str, int)) and not isinstance(guild, bool) else None
            if guild is None or (guild and not _GUILD_RE.match(guild)):
                raise ValueError('伺服器 ID 要是 15–22 位數字（Discord 開發者模式右鍵伺服器 → 複製伺服器 ID）')
            if guild:
                sets['guild_id'] = guild
            else:
                unsets['guild_id'] = ''
        if 'message_content' in data:
            sets['message_content'] = bool(data['message_content'])
        if sets or unsets:
            op = {'$set': {**sets, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}}
            if unsets:
                op['$unset'] = unsets
            _col().update_one({'_id': DISCORD_BOT_ID}, op, upsert=True)
        return cls.status()

    # ── 機器人的連線狀態（bot/main.py 寫，後台讀；放在另一個 collection，不跟設定一起備份）──

    @staticmethod
    def report(state: str, **fields) -> None:
        """state：waiting（沒有 token）／connecting／online／login_failed／error。"""
        get_db()['bot_status'].update_one({'_id': 'discord'}, {'$set': {
            'state': state, 'at': datetime.utcnow(), **fields}}, upsert=True)

    @staticmethod
    def bot_status() -> dict:
        doc = get_db()['bot_status'].find_one({'_id': 'discord'}) or {}
        at = doc.get('at')
        stale = not at or (datetime.utcnow() - at).total_seconds() > BOT_STALE_SECONDS
        return {'state': 'offline' if stale else doc.get('state'), 'reported_state': doc.get('state'),
                'at': at, 'user': doc.get('user'), 'guild_id': doc.get('guild_id'),
                'synced': doc.get('synced'), 'error': doc.get('error')}


PLAYER_TAB_ORDER_ID = 'player_tab_order'
#: 分頁代號的格式（實際有哪些分頁由前端 frontend/src/utils/playerTabs.js 決定，後端只擋格式、數量）。
#: 下層分頁（子功能）寫成「主分頁.下層分頁」，例如 items.data、toolbox.loadout：
#: 順序跟主分頁存在同一個清單裡，開放狀態也在同一個 dict（下層分頁前端只用 open／closed）。
_TAB_KEY_RE = re.compile(r'^[a-z][a-z0-9_]{0,19}(\.[a-z][a-z0-9_]{0,19})?$')
TAB_ORDER_MAX = 120


class PlayerTabOrder:
    """玩家頁分頁的排列順序（後台「系統設定」可拖拉排序）。空清單＝照程式預設順序。

    清單裡沒列到的分頁（例如之後新增的）由前端接在最後面，所以這裡存的順序不會擋住新分頁。
    """

    @staticmethod
    def get() -> list:
        doc = _col().find_one({'_id': PLAYER_TAB_ORDER_ID}) or {}
        value = doc.get('value')
        return [k for k in value if isinstance(k, str)] if isinstance(value, list) else []

    @staticmethod
    def set(keys, updated_by=None) -> list:
        """格式不對丟 ValueError；重複的只留第一個。"""
        if not isinstance(keys, list) or len(keys) > TAB_ORDER_MAX \
                or not all(isinstance(k, str) and _TAB_KEY_RE.match(k) for k in keys):
            raise ValueError('分頁順序格式錯誤')
        keys = list(dict.fromkeys(keys))
        _col().update_one({'_id': PLAYER_TAB_ORDER_ID}, {'$set': {
            'value': keys, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}}, upsert=True)
        return keys


PLAYER_TAB_ACCESS_ID = 'player_tab_access'
#: 分頁開放狀態：open＝開放（預設）、hidden＝預設不顯示（玩家可以在「個人資料」自己打開）、closed＝不開放（玩家看不到也打不開）
TAB_ACCESS_VALUES = ('open', 'hidden', 'closed')
#: 一定開放的分頁（玩家要靠它打開其他分頁）
TAB_ALWAYS_OPEN = ('profile',)


class PlayerTabAccess:
    """玩家頁分頁的開放狀態（後台「系統設定」）。只存不是 open 的分頁：{分頁代號: hidden／closed}。"""

    @staticmethod
    def get() -> dict:
        doc = _col().find_one({'_id': PLAYER_TAB_ACCESS_ID}) or {}
        value = doc.get('value')
        if not isinstance(value, dict):
            return {}
        return {k: v for k, v in value.items()
                if isinstance(k, str) and v in TAB_ACCESS_VALUES and v != 'open' and k not in TAB_ALWAYS_OPEN}

    @staticmethod
    def set(access, updated_by=None) -> dict:
        """access：{分頁代號: open／hidden／closed}；格式不對丟 ValueError。open 的不存。"""
        if not isinstance(access, dict) or len(access) > TAB_ORDER_MAX:
            raise ValueError('分頁開放狀態格式錯誤')
        clean = {}
        for k, v in access.items():
            if not (isinstance(k, str) and _TAB_KEY_RE.match(k)) or v not in TAB_ACCESS_VALUES:
                raise ValueError('分頁開放狀態格式錯誤')
            if v != 'open' and k not in TAB_ALWAYS_OPEN:
                clean[k] = v
        _col().update_one({'_id': PLAYER_TAB_ACCESS_ID}, {'$set': {
            'value': clean, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}}, upsert=True)
        return clean


ITEM_TYPE_GROUPS_ID = 'item_type_groups'
#: 物品類型代碼（item_master.type）／前綴的格式
_ITEM_TYPE_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
ITEM_GROUPS_MAX = 30
ITEM_GROUP_TYPES_MAX = 300
ITEM_GROUP_PREFIXES_MAX = 10
ITEM_GROUP_LABEL_MAX = 20
#: 預設分組（沒存過、或「恢復預設」時用）。types＝完整代碼，prefixes＝代碼前綴（例如 Char_Armor_ 涵蓋各部位護甲）
DEFAULT_ITEM_TYPE_GROUPS = [
    {'label': '艦船組件', 'types': ['QuantumDrive', 'Shield', 'Radar', 'Cooler', 'PowerPlant', 'JumpDrive',
                                'QuantumInterdictionGenerator', 'LifeSupportGenerator', 'EMP', 'ExternalFuelTank'],
     'prefixes': []},
    {'label': '艦船武器', 'types': ['WeaponGun', 'Missile', 'MissileLauncher', 'Bomb', 'BombLauncher',
                                'GroundVehicleMissileLauncher', 'WeaponDefensive', 'Turret', 'TurretBase'],
     'prefixes': []},
    {'label': '採礦／打撈／牽引', 'types': ['WeaponMining', 'MiningModifier', 'SalvageHead', 'SalvageModifier',
                                     'TractorBeam', 'TowingBeam'], 'prefixes': []},
    {'label': '個人武器', 'types': ['WeaponPersonal', 'WeaponAttachment', 'Grenade'], 'prefixes': []},
    {'label': '個人護甲', 'types': ['Suit'], 'prefixes': ['Char_Armor_']},
    {'label': '服飾', 'types': [], 'prefixes': ['Char_Clothing_', 'Char_Accessory_']},
    {'label': '消耗品', 'types': ['Food', 'Drink', 'Bottle', 'FPS_Consumable'], 'prefixes': []},
    {'label': '塗裝／裝飾', 'types': ['Paints'], 'prefixes': ['Flair_']},
]


def _codes(value, limit: int, what: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > limit \
            or not all(isinstance(v, str) and _ITEM_TYPE_RE.match(v) for v in value):
        raise ValueError(f'{what}格式錯誤')
    return list(dict.fromkeys(value))


class ItemTypeGroups:
    """物品類型分組：多選篩選（frontend MultiSelectFilter）依群組分段、可整組勾選。
    沒對到任何群組的類型由前端歸「其他」；同一個類型只能在一個群組（前綴重疊時排前面的群組優先）。"""

    @staticmethod
    def get() -> dict:
        doc = _col().find_one({'_id': ITEM_TYPE_GROUPS_ID}) or {}
        value = doc.get('value')
        if not isinstance(value, list):
            return {'groups': [dict(g) for g in DEFAULT_ITEM_TYPE_GROUPS], 'custom': False}
        groups = [{'label': g.get('label'), 'types': list(g.get('types') or []), 'prefixes': list(g.get('prefixes') or [])}
                  for g in value if isinstance(g, dict) and isinstance(g.get('label'), str)]
        return {'groups': groups, 'custom': True}

    @staticmethod
    def set(groups, updated_by=None) -> dict:
        """groups：[{label, types, prefixes}]；None／空陣列＝恢復預設。格式不對丟 ValueError。"""
        if not groups:
            _col().delete_one({'_id': ITEM_TYPE_GROUPS_ID})
            return ItemTypeGroups.get()
        if not isinstance(groups, list) or len(groups) > ITEM_GROUPS_MAX:
            raise ValueError(f'分組最多 {ITEM_GROUPS_MAX} 個')
        clean, labels, owner = [], set(), {}
        for i, g in enumerate(groups, start=1):
            if not isinstance(g, dict):
                raise ValueError('分組格式錯誤')
            label = g.get('label').strip() if isinstance(g.get('label'), str) else ''
            if not label or len(label) > ITEM_GROUP_LABEL_MAX:
                raise ValueError(f'第 {i} 組：名稱要 1～{ITEM_GROUP_LABEL_MAX} 個字')
            if label in labels or label == '其他':
                raise ValueError(f'第 {i} 組：名稱「{label}」重複')
            labels.add(label)
            types = _codes(g.get('types'), ITEM_GROUP_TYPES_MAX, f'{label}：類型')
            for t in types:
                if t in owner:
                    raise ValueError(f'類型 {t} 同時在「{owner[t]}」和「{label}」')
                owner[t] = label
            prefixes = _codes(g.get('prefixes'), ITEM_GROUP_PREFIXES_MAX, f'{label}：前綴')
            clean.append({'label': label, 'types': types, 'prefixes': prefixes})
        _col().update_one({'_id': ITEM_TYPE_GROUPS_ID}, {'$set': {
            'value': clean, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}}, upsert=True)
        return {'groups': clean, 'custom': True}


# ═══════════════════════════════════════════════════════════
#  船廠代表色（待辦 K1）
# ═══════════════════════════════════════════════════════════

MANUFACTURER_COLORS_ID = 'manufacturer_colors'
MFR_COLORS_MAX = 80
_HEX_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_MFR_CODE_RE = re.compile(r'^[A-Za-z0-9_\-]{1,12}$')
#: 預設值：使用者提供的建議色（依遊戲內飛船外觀、駕駛艙介面、廠商標誌，不是 CIG 官方色票）。
#: code＝廠商代碼（翻譯包 manufacturer_Name<代碼>、載具主檔 manufacturer_code）；names＝英文全名（代碼對不到時用名稱比對）。
DEFAULT_MANUFACTURER_COLORS = [
    {'code': 'RSI', 'names': ['Roberts Space Industries'], 'label': '淡科技藍', 'hex': '#75B8D0', 'role': '科技、太空探索'},
    {'code': 'AEGS', 'names': ['Aegis Dynamics'], 'label': '鋼鐵灰', 'hex': '#46515D', 'role': '軍事、重型戰艦'},
    {'code': 'ANVL', 'names': ['Anvil Aerospace'], 'label': '軍用藍灰', 'hex': '#526A80', 'role': '軍事、戰鬥機'},
    {'code': 'DRAK', 'names': ['Drake Interplanetary'], 'label': '深煤灰', 'hex': '#343B36', 'role': '粗獷、工業、海盜'},
    {'code': 'ORIG', 'names': ['Origin Jumpworks', 'Origin'], 'label': '珍珠銀白', 'hex': '#D8DEE5', 'role': '奢華、高級、優雅'},
    {'code': 'CRUS', 'names': ['Crusader Industries'], 'label': '航空藍', 'hex': '#6597BD', 'role': '航空、商務、運輸'},
    {'code': 'MISC', 'names': ['Musashi Industrial & Starflight Concern', 'MISC'], 'label': '工業青綠', 'hex': '#568C88', 'role': '工業、可靠、實用'},
    {'code': 'MRAI', 'names': ['Mirai'], 'label': '科技青', 'hex': '#32AFC3', 'role': '高性能、競速'},
    {'code': 'ARGO', 'names': ['Argo Astronautics'], 'label': '工程橘', 'hex': '#E68B36', 'role': '工程、貨運、作業'},
    {'code': 'CNOU', 'names': ['Consolidated Outland'], 'label': '探索綠', 'hex': '#718B5D', 'role': '平價、探索、民用'},
    {'code': 'GRIN', 'names': ['Greycat Industrial'], 'label': '工業黃', 'hex': '#D4A62F', 'role': '工業、工程車輛'},
    {'code': 'TMBL', 'names': ['Tumbril Land Systems', 'Tumbril'], 'label': '軍用卡其', 'hex': '#89815B', 'role': '地面軍事載具'},
    {'code': 'XNAA', 'names': ['Aopoa'], 'label': '西安青', 'hex': '#478F91', 'role': '西安科技、異星設計'},
    {'code': 'GAMA', 'names': ['Gatac Manufacture', 'Gatac'], 'label': '異星紫', 'hex': '#8272A7', 'role': '西安工業、異星科技'},
    {'code': 'ESPR', 'names': ['Esperia'], 'label': '古銅金', 'hex': '#92785A', 'role': '異星仿製、復古'},
    {'code': 'KRIG', 'names': ['Kruger Intergalactic'], 'label': '鈦金屬灰', 'hex': '#666D79', 'role': '精密武器、輕型戰機'},
    {'code': 'BANU', 'names': ['Banu'], 'label': '古金色', 'hex': '#B69A55', 'role': '外星商業、貿易'},
    {'code': 'VNCL', 'names': ['Vanduul'], 'label': '異族暗紅', 'hex': '#873F49', 'role': '外星軍事、侵略性'},
    {'code': 'GREY', 'names': ["Grey's Market"], 'label': '舊化棕', 'hex': '#82745E', 'role': '黑市、廢品、改裝'},
    {'code': '', 'names': ['Casse Aerospace'], 'label': '航空灰藍', 'hex': '#71899C', 'role': '航空、飛行器'},
    {'code': '', 'names': ['Elio-Harman', 'Elio Harman'], 'label': '科技綠', 'hex': '#668A76', 'role': '航太、科技'},
]


def _clean_text(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ''


class ManufacturerColors:
    """船廠代表色：每家廠商一個主色（列表、配裝等顯示廠商的地方用它標示，其他顏色照網站主題）。
    存在 app_settings 的 manufacturer_colors；沒存過（或「恢復預設」）用 DEFAULT_MANUFACTURER_COLORS。"""

    @staticmethod
    def get() -> dict:
        doc = _col().find_one({'_id': MANUFACTURER_COLORS_ID}) or {}
        value = doc.get('value')
        if not isinstance(value, list):
            return {'colors': [dict(c, names=list(c['names'])) for c in DEFAULT_MANUFACTURER_COLORS], 'custom': False}
        return {'colors': [dict(c) for c in value if isinstance(c, dict)], 'custom': True}

    @staticmethod
    def set(colors, updated_by=None) -> dict:
        """colors：[{code, names, label, hex, role}]；None／空陣列＝恢復預設。格式不對丟 ValueError。"""
        if not colors:
            _col().delete_one({'_id': MANUFACTURER_COLORS_ID})
            return ManufacturerColors.get()
        if not isinstance(colors, list) or len(colors) > MFR_COLORS_MAX:
            raise ValueError(f'最多 {MFR_COLORS_MAX} 家廠商')
        clean, codes, names_seen = [], set(), set()
        for i, c in enumerate(colors, start=1):
            if not isinstance(c, dict):
                raise ValueError('格式錯誤')
            code = _clean_text(c.get('code'), 12).upper()
            if code and not _MFR_CODE_RE.match(code):
                raise ValueError(f'第 {i} 筆：代碼只能是英數字（最多 12 字）')
            names = [n for n in dict.fromkeys(_clean_text(n, 60) for n in (c.get('names') or [])) if n][:5]
            if not code and not names:
                raise ValueError(f'第 {i} 筆：代碼或廠商名稱至少填一個')
            if code and code in codes:
                raise ValueError(f'代碼 {code} 重複')
            for n in names:
                if n.lower() in names_seen:
                    raise ValueError(f'廠商名稱「{n}」重複')
                names_seen.add(n.lower())
            codes.add(code)
            hex_ = _clean_text(c.get('hex'), 7)
            if not _HEX_RE.match(hex_):
                raise ValueError(f'第 {i} 筆：色碼要是 #RRGGBB')
            clean.append({'code': code, 'names': names, 'label': _clean_text(c.get('label'), 12),
                          'hex': hex_.upper(), 'role': _clean_text(c.get('role'), 30)})
        _col().update_one({'_id': MANUFACTURER_COLORS_ID}, {'$set': {
            'value': clean, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}}, upsert=True)
        return {'colors': clean, 'custom': True}
