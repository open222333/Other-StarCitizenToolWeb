"""玩家名冊模型。

這裡的「玩家」是一份名冊／目錄（暱稱、遊戲ID、Discord 對應），
不是 WMS 的庫存歸屬邏輯 —— 個人庫的持有人一律用 `star_citizen_id`
（RSI handle 字串）當 `src/models/inventory.py` 的 `player` 參數，
兩邊用同一個字串對起來，不另外建立外鍵或重複一套身分系統。

`star_citizen_id` 是唯一索引（見 src/mongo.py ensure_indexes），
新增/註冊時如果重複，Mongo 會丟 DuplicateKeyError，由呼叫端轉成
409 錯誤回給使用者。
"""

import re
import secrets
from datetime import datetime, timedelta

import bcrypt
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from src.mongo import get_db


#: search_basic('') 列出全部玩家時的上限（防呆，公會規模遠小於此）
ROSTER_MAX = 1000


class PlayerError(Exception):
    """預期中的使用者錯誤（例如遊戲ID重複），訊息可直接顯示給使用者。"""


# ── Discord 綁定碼 ────────────────────────────────────────────────
#
# Discord 那邊的 /bind 沒有辦法自己證明「你就是這個遊戲ID的人」——
# Discord 帳號跟遊戲帳號之間沒有任何可信連結。所以流程改成：
# 玩家先在網頁（要輸入密碼登入）產生一組短效綁定碼，再拿去 /bind。
# 密碼登入就是那個「證明」，Discord 端只負責核對碼。
#
# 字母表刻意排除 I L O 0 1（在 Discord 的字體下容易看錯），
# 8 碼 × 31 種字元 ≈ 8.5×10^11 組合，配上 10 分鐘有效期，暴力猜不可行。
_CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
DISCORD_CODE_LENGTH = 8
DISCORD_CODE_TTL = timedelta(minutes=10)


class Player:
    COLLECTION = 'players'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @staticmethod
    def _serialize(doc: dict, include_password: bool = False) -> dict:
        doc = dict(doc)
        doc['_id'] = str(doc['_id'])
        if not include_password:
            doc.pop('password', None)
        # 綁定碼等同一次性密碼：任何 API 回應都不該帶出去（包含後台
        # 玩家列表與 /player/me），否則看得到名冊的人就能綁走別人的
        # Discord。它只在 issue_discord_code() 的回傳值裡出現一次。
        doc.pop('discord_bind_code', None)
        doc.pop('discord_bind_code_expires_at', None)
        return doc

    @classmethod
    def find_all(cls, include_deleted: bool = False) -> list:
        query = {} if include_deleted else {'deleted_at': None}
        rows = cls._col().find(query).sort('player_name', 1)
        return [cls._serialize(r) for r in rows]

    @classmethod
    def find_by_id(cls, player_id: str, include_deleted: bool = False) -> dict | None:
        """`include_deleted=True` 才看得到軟刪除的玩家（給還原用）。"""
        query = {'_id': None}
        try:
            query = {'_id': ObjectId(player_id)}
        except Exception:
            return None
        if not include_deleted:
            query['deleted_at'] = None
        doc = cls._col().find_one(query)
        return cls._serialize(doc) if doc else None

    @classmethod
    def find_by_star_citizen_id(cls, star_citizen_id: str, include_password: bool = False) -> dict | None:
        doc = cls._col().find_one({'star_citizen_id': star_citizen_id, 'deleted_at': None})
        return cls._serialize(doc, include_password=include_password) if doc else None

    @classmethod
    def public_discord_scids(cls) -> set:
        """公開 Discord（名稱或 ID 有填）的玩家遊戲ID：查詢持有資訊「有公開 Discord」用。"""
        rows = cls._col().find({'deleted_at': None, 'discord_public': True,
                                '$or': [{'discord_name': {'$nin': [None, '']}}, {'discord_id': {'$nin': [None, '']}}]},
                               {'star_citizen_id': 1})
        return {r['star_citizen_id'] for r in rows if r.get('star_citizen_id')}

    @classmethod
    def scids_matching(cls, query: str, limit: int = 100) -> list:
        """暱稱／玩家名稱／遊戲ID 任一含 query 的玩家，回傳他們的遊戲ID 清單。

        給「查詢 › 物品庫存」的複合搜尋用：inventory.player 存的是遊戲ID，
        所以要先把「使用者打的暱稱」翻成一串遊戲ID 才能去撈庫存。

        只回 star_citizen_id 一個欄位 —— 呼叫端只需要拿它當 join key，
        顯示名稱另外走 display_names_by_scid（那支有排掉機密欄位）。
        """
        q = (query or '').strip()
        if not q:
            return []
        # 使用者輸入的 . * ( 不該被當 regex 語法
        pattern = re.escape(q)
        rows = cls._col().find(
            {
                'deleted_at': None,
                '$or': [
                    {'nickname':        {'$regex': pattern, '$options': 'i'}},
                    {'player_name':     {'$regex': pattern, '$options': 'i'}},
                    {'star_citizen_id': {'$regex': pattern, '$options': 'i'}},
                ],
            },
            {'star_citizen_id': 1, '_id': 0},
        ).limit(max(1, min(limit, 500)))
        return [r['star_citizen_id'] for r in rows if r.get('star_citizen_id')]

    @classmethod
    def search_basic(cls, query: str, limit: int = 20) -> list:
        """暱稱／玩家名稱／遊戲ID 任一含 query 的玩家，回傳基本顯示欄位。

        給「查詢」頁的「玩家id」「玩家暱稱」兩個自動完成欄位用——使用者打字時
        要看到候選名單（含 id 跟暱稱一起顯示，才知道自己選到哪一個，同名
        暱稱的情況下尤其重要），選一個代入查詢欄位。

        跟 scids_matching() 的差別：那支只回 star_citizen_id 字串（當
        join key 用），這支要顯示給使用者看，所以多帶 nickname／player_name。
        故意不帶 Discord 欄位——這支對任何登入玩家開放，Discord 公開與否
        要看對方設定，乾脆完全不查、不帶，比逐筆遮蔽更不會漏（比照
        find_holders() 的 _redact_contact 用途不同：這裡連查都不查）。
        """
        q = (query or '').strip()
        filt: dict = {'deleted_at': None}
        if q:
            pattern = re.escape(q)
            filt['$or'] = [
                {'nickname':        {'$regex': pattern, '$options': 'i'}},
                {'player_name':     {'$regex': pattern, '$options': 'i'}},
                {'star_citizen_id': {'$regex': pattern, '$options': 'i'}},
            ]
            cap = 50
        else:
            # 空字串＝列出全部現役玩家：「查詢」頁的玩家id／暱稱欄位一 focus 就要
            # 看到完整名單，打字時在前端逐字篩選（名單只有幾十～幾百人，一次
            # 載入比每打一個字就打一次 API 順暢）。上限 1000 只是防呆。
            cap = ROSTER_MAX
        rows = cls._col().find(
            filt,
            {'star_citizen_id': 1, 'nickname': 1, 'player_name': 1, '_id': 0},
        ).sort('nickname', 1).limit(max(1, min(limit, cap)))
        return list(rows)

    @classmethod
    def display_names_by_scid(cls, star_citizen_ids) -> dict:
        """一次查多個遊戲ID的顯示資訊，回傳
        {star_citizen_id: {nickname, player_name, discord_name, discord_id}}。

        給「誰持有這個物品」之類的清單用：inventory.player 存的是 RSI handle
        （＝star_citizen_id），只有代號沒有暱稱，前端要顯示「暱稱（遊戲ID）」
        就得補這一層。刻意做成批次查詢而不是逐列 find_one —— 一個物品可能
        分布在幾十個玩家手上，逐列查就是幾十次 round trip。

        Discord 只有本人在「個人資料」勾了公開才回，否則一律空字串。
        預設不公開（欄位不存在也算沒公開），所以舊資料不會因為新增這個
        功能就突然把每個人的 Discord 攤出來。

        只回這四個欄位，不要整包 player doc：那裡面有 password 跟 notes，
        這支的呼叫端是「給別人看的清單」，不該把它們帶出去。
        """
        scids = [s for s in {str(s) for s in star_citizen_ids if s} if s]
        if not scids:
            return {}
        rows = cls._col().find(
            {'star_citizen_id': {'$in': scids}, 'deleted_at': None},
            {'star_citizen_id': 1, 'nickname': 1, 'player_name': 1,
             'discord_name': 1, 'discord_id': 1, 'discord_public': 1, '_id': 0},
        )
        out = {}
        for r in rows:
            scid = r.get('star_citizen_id')
            if not scid:
                continue
            public = bool(r.get('discord_public'))
            out[scid] = {
                'nickname':     r.get('nickname') or '',
                'player_name':  r.get('player_name') or '',
                'discord_name': (r.get('discord_name') or '') if public else '',
                'discord_id':   (r.get('discord_id') or '') if public else '',
            }
        return out

    @classmethod
    def create(cls, player_name: str, star_citizen_id: str, nickname: str = '',
               discord_name: str = '', discord_id: str = '', notes: str = '',
               password: str = None, discord_public: bool = False) -> str:
        now = datetime.utcnow()
        doc = {
            'player_name':     player_name,
            'star_citizen_id': star_citizen_id,
            'nickname':        nickname,
            'discord_name':    discord_name,
            'discord_id':      discord_id,
            # 預設不公開 —— 聯絡方式的公開範圍要本人明確勾選才成立
            'discord_public':  bool(discord_public),
            'notes':           notes,
            'created_at':      now,
            'updated_at':      now,
            'deleted_at':      None,
        }
        if password:
            doc['password'] = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        try:
            result = cls._col().insert_one(doc)
        except DuplicateKeyError:
            raise PlayerError(f'遊戲ID「{star_citizen_id}」已經被註冊過了')
        return str(result.inserted_id)

    @staticmethod
    def check_password(plain: str, hashed: str | None) -> bool:
        if not hashed:
            return False
        return bcrypt.checkpw(plain.encode(), hashed.encode())

    @classmethod
    def set_password(cls, player_id: str, password: str) -> bool:
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        try:
            result = cls._col().update_one(
                {'_id': ObjectId(player_id), 'deleted_at': None},
                {'$set': {'password': hashed, 'updated_at': datetime.utcnow()},
                 '$inc': {'token_version': 1}},   # 之前發的 token 全部失效（src/token_version.py）
            )
        except Exception:
            # player_id 格式不對（不是合法的 ObjectId）—— 呼叫端只需要知道
            # 「沒改到」，不必是 500。呼叫端目前都是後台／玩家自助改密碼，
            # id 來源是 URL 參數或 JWT identity，格式錯就等同「找不到」。
            return False
        from src import token_version
        token_version.clear_cache()   # 這個 process 立刻生效（其他 worker 最多晚幾秒）
        return result.matched_count > 0

    @classmethod
    def set_home(cls, player_id: str, home_location) -> bool:
        """設定定居點（可選居住地的英文名稱；None 清掉）。呼叫端先驗證是可選居住地。"""
        try:
            oid = ObjectId(str(player_id))
        except Exception:
            return False
        result = cls._col().update_one({'_id': oid}, {'$set': {
            'home_location': home_location or None, 'updated_at': datetime.utcnow()}})
        return result.matched_count > 0

    @classmethod
    def set_hidden_tabs(cls, player_id: str, keys: list, shown=None) -> bool:
        """玩家頁不顯示的分頁（分頁代號清單，空清單＝全部顯示）；shown：後台設成「預設不顯示」、
        玩家自己打開的分頁（None＝不改）。呼叫端先驗證格式。"""
        try:
            oid = ObjectId(str(player_id))
        except Exception:
            return False
        fields = {'hidden_tabs': list(keys), 'updated_at': datetime.utcnow()}
        if shown is not None:
            fields['shown_tabs'] = list(shown)
        result = cls._col().update_one({'_id': oid}, {'$set': fields})
        return result.matched_count > 0

    @classmethod
    def update(cls, player_id: str, **fields) -> bool:
        """只更新有傳入的欄位（None 表示「不動這個欄位」，呼叫端請先過濾）。

        player_name / star_citizen_id 不接受空字串 —— 清空 star_citizen_id 會讓
        玩家無法登入、個人庫存（inventory.player）變成孤兒，而且沒有還原路徑。
        呼叫端（app/player/view.py）已經先擋一層，這裡是第二道防線。
        """
        set_fields = {k: v for k, v in fields.items() if v is not None}
        for key in ('player_name', 'star_citizen_id'):
            if key in set_fields and not str(set_fields[key]).strip():
                raise PlayerError(f'{key} 不得為空')
        if not set_fields:
            return False
        set_fields['updated_at'] = datetime.utcnow()
        try:
            result = cls._col().update_one(
                {'_id': ObjectId(player_id), 'deleted_at': None},
                {'$set': set_fields},
            )
        except DuplicateKeyError:
            raise PlayerError(f'遊戲ID「{fields.get("star_citizen_id")}」已經被註冊過了')
        return result.matched_count > 0

    @classmethod
    def soft_delete(cls, player_id: str) -> bool:
        """開發原則第 21 條：重要資料不要永久刪除，改用 deleted_at。"""
        try:
            result = cls._col().update_one(
                {'_id': ObjectId(player_id), 'deleted_at': None},
                {'$set': {'deleted_at': datetime.utcnow()}},
            )
        except Exception:
            return False
        # 不動 token_version：已移除的玩家由 player_required／refresh 回 403「帳號已不存在」（訊息比較清楚）
        return result.matched_count > 0

    # ── Discord 綁定碼 ───────────────────────────────────────────

    @classmethod
    def issue_discord_code(cls, player_id: str) -> dict | None:
        """產生一組短效 Discord 綁定碼，回傳 `{'code':…, 'expires_at':…}`。

        同一個玩家重新產生會直接覆蓋舊碼（舊碼立即失效），這是刻意的：
        玩家看不到自己之前產過什麼，留著多組有效碼只會擴大猜中的機會。
        """
        code = ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(DISCORD_CODE_LENGTH))
        expires_at = datetime.utcnow() + DISCORD_CODE_TTL
        try:
            result = cls._col().update_one(
                {'_id': ObjectId(player_id), 'deleted_at': None},
                {'$set': {'discord_bind_code': code,
                          'discord_bind_code_expires_at': expires_at}},
            )
        except Exception:
            return None
        if not result.matched_count:
            return None
        return {'code': code, 'expires_at': expires_at}

    @classmethod
    def consume_discord_code(cls, star_citizen_id: str, code: str) -> dict | None:
        """核對綁定碼並立即作廢，成功回傳該玩家文件；失敗回 None。

        用單一 `find_one_and_update` 做「核對 + 作廢」，所以是原子的：
        同一組碼被兩個 Discord 帳號同時送出，只有一個會成功。
        如果分成先查再更新，兩邊都會讀到有效碼而雙雙綁定成功。
        """
        code = (code or '').strip().upper().replace('-', '')
        scid = (star_citizen_id or '').strip()
        if not code or not scid:
            return None

        doc = cls._col().find_one_and_update(
            {
                'star_citizen_id': scid,
                'deleted_at': None,
                'discord_bind_code': code,
                'discord_bind_code_expires_at': {'$gt': datetime.utcnow()},
            },
            {'$unset': {'discord_bind_code': '', 'discord_bind_code_expires_at': ''}},
        )
        return cls._serialize(doc) if doc else None

    @classmethod
    def restore(cls, player_id: str) -> bool:
        """把軟刪除的玩家救回來（`deleted_at` 清成 None）。

        為什麼需要這支：軟刪除本來就是為了「移除成員但保留資料」，但先前
        沒有任何還原路徑 —— 誤刪之後只能進資料庫手改。而個人庫存是用
        `star_citizen_id` 字串對應的（不是 player 文件的 _id），所以還原之後
        那個人原本的庫存與藍圖會自動回到他名下，不需要另外搬資料。

        會擋住「同一個遊戲ID已經有一筆使用中的玩家」的情況：那通常代表對方
        在被移除之後又自助註冊了一次新帳號。這時候把舊的救回來會有兩筆
        使用中的同ID文件（partialFilterExpression 的唯一索引也會拒絕），
        所以這裡先明確擋掉並給出可讀的訊息，而不是讓它變成 500。
        """
        doc = cls.find_by_id(player_id, include_deleted=True)
        if not doc or doc.get('deleted_at') is None:
            return False

        scid = doc.get('star_citizen_id') or ''
        if scid and cls.find_by_star_citizen_id(scid):
            raise PlayerError(
                f'遊戲ID「{scid}」已經有一筆使用中的玩家資料，'
                '請先處理那一筆（例如改名或移除）再還原這筆'
            )

        result = cls._col().update_one(
            {'_id': ObjectId(player_id), 'deleted_at': {'$ne': None}},
            {'$set': {'deleted_at': None, 'updated_at': datetime.utcnow()}},
        )
        return result.matched_count > 0
