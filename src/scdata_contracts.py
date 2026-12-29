"""任務的解包資料：遊戲的合約定義（ScDataDumper `load:contracts` 輸出的 contracts/*.json）。

Wiki API 的任務還停在舊版時，用這份補上新任務（src/source_merge.py 的 supplement_missions）：
- 社群鏡像（Azharran/sc-unpacked-data）放成 `contracts.jsonl.xz`：一行一筆 {"path", "data"}，xz 壓縮；
- 自己解包（src/scdump.py）的解包助手把 contracts/*.json 串成 `contracts.jsonl`（不壓縮，整包 zip 上傳）。
兩種都在讀的時候一行一行解析、只留用得到的欄位（slim_contract），轉成 JSON 陣列存進資料庫快取
（src/scdata_cache.py），原檔解壓後兩百多 MB（大多是說明的各種代入文字、生怪設定），不整份放進記憶體。

同步：「任務」同步項目跑完 Wiki 任務後順便抓（src/scdata.py 的 SCUNPACKED_EXTRA['missions']），
map_contract → contract_master，再由多來源合併補進 mission_master。
"""
import json
import lzma
import re
from typing import Iterable, Iterator, Optional

#: slim_contract 留的欄位改了就加 1（資料庫快取用這個當 key 的一部分，舊格式的快取不會被誤用）
SLIM_VERSION = 1
#: 鏡像上的檔名；自己解包上傳的是沒壓縮的 contracts.jsonl
CONTRACTS_PATH = 'contracts.jsonl.xz'
LOCAL_CONTRACTS_PATH = 'contracts.jsonl'

_TOKEN_RE = re.compile(r'^~mission\(([^)]*)\)$')
#: 星系名稱的備援清單：補任務時改用星圖資料庫（starmap_master.system_name）實際有的星系（systems_in 的 known），
#: 星圖還沒同步過才用這份
FALLBACK_SYSTEMS = ('Stanton', 'Pyro', 'Nyx', 'Castra')


def systems_in(debug: str, known=None) -> list:
    """從合約的 debug 名稱（例如 Pyro_Hauling_…）找出星系；known 是可以比對的星系英文名稱（沒給用備援清單）。
    回傳照出現順序、用 known 的寫法。"""
    names = [n for n in (known or FALLBACK_SYSTEMS) if isinstance(n, str) and n.strip()]
    if not debug or not names:
        return []
    by_lower = {n.strip().lower(): n.strip() for n in names}
    pattern = re.compile(r'(?:^|_)(' + '|'.join(re.escape(n) for n in sorted(by_lower, key=len, reverse=True))
                         + r')(?:_|$)', re.I)
    out: list = []
    for m in pattern.finditer(debug):
        s = by_lower[m.group(1).lower()]
        if s not in out:
            out.append(s)
    return out
_TEXT_MAX = 6000


def _token_text(value, tokens: dict) -> str:
    """'~mission(Contractor|PrisonerBreakTitle)' → 代入文字的第一個；一般文字原樣；'@key' 這種沒翻好的當沒有。"""
    text = (value or '').strip() if isinstance(value, str) else ''
    m = _TOKEN_RE.match(text)
    if m:
        options = tokens.get(m.group(1)) if isinstance(tokens, dict) else None
        text = options[0].strip() if isinstance(options, list) and options and isinstance(options[0], str) else ''
    if text.startswith('@') or text.startswith('~mission('):
        return ''
    return text[:_TEXT_MAX]


def _name(value) -> Optional[str]:
    if isinstance(value, dict):
        value = value.get('Name')
    return value.strip() if isinstance(value, str) and value.strip() else None


def slim_contract(data: dict) -> Optional[dict]:
    """一筆合約（ScDataDumper 的格式）→ 只留任務用得到的欄位；標題、說明先代入好（MissionTokens 很大，不存）。"""
    if not isinstance(data, dict) or not data.get('UUID'):
        return None
    tokens = data.get('MissionTokens') or {}
    title = _token_text(data.get('DisplayTitle'), tokens) or _token_text(data.get('Title'), tokens)
    desc = _token_text(data.get('DisplayDescription'), tokens) or _token_text(data.get('Description'), tokens)
    locations = []
    for group in data.get('AvailabilityLocations') or []:
        for loc in (group or {}).get('ResolvedLocations') or [] if isinstance(group, dict) else []:
            n = _name(loc)
            if n and n not in locations:
                locations.append(n)
    keep = ('UUID', 'DebugName', 'Type', 'MissionType', 'MissionGiver', 'Faction', 'ReputationGained', 'ReputationLost',
            'MinStanding', 'MaxStanding', 'RankIndex', 'FixedReward', 'CalculatedReward', 'Blueprints', 'Cooldown',
            'Shareable', 'Illegal', 'OnceOnly', 'MaxPlayersPerInstance', 'AvailableInPrison', 'TimeToComplete',
            'NotForRelease', 'WorkInProgress', 'GeneratorClass')
    out = {k: data.get(k) for k in keep if data.get(k) is not None}
    out.update(title=title, description=desc, locations=locations[:40],
               has_combat=bool(data.get('Combat')), has_hauling=bool(data.get('HaulingOrders')),
               has_prerequisites=bool(data.get('Prerequisites') or data.get('RequiredMissions')))
    return out


def iter_jsonl(lines: Iterable[bytes]) -> Iterator[dict]:
    """JSON Lines（一行 {"path", "data"} 或直接是合約）→ slim 後的合約。壞掉的行跳過。"""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        data = row.get('data') if isinstance(row, dict) and isinstance(row.get('data'), dict) else row
        slim = slim_contract(data)
        if slim:
            yield slim


def _split_lines(chunks: Iterable[bytes]) -> Iterator[bytes]:
    rest = b''
    for chunk in chunks:
        rest += chunk
        *lines, rest = rest.split(b'\n')
        yield from lines
    if rest:
        yield rest


def xz_lines(chunks: Iterable[bytes]) -> Iterator[bytes]:
    """xz 壓縮的位元組串流 → 一行一行（邊解壓邊切，不整份解開）。"""
    dec = lzma.LZMADecompressor()

    def plain():
        for chunk in chunks:
            if chunk:
                yield dec.decompress(chunk)
    return _split_lines(plain())


def plain_lines(chunks: Iterable[bytes]) -> Iterator[bytes]:
    return _split_lines(chunks)


def write_array(rows: Iterable[dict], fp) -> int:
    """slim 後的合約寫成 JSON 陣列（給 scdata_cache.store 讀），回傳筆數。"""
    n = 0
    fp.write(b'[')
    for row in rows:
        fp.write((b',' if n else b'') + json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
        n += 1
    fp.write(b']')
    fp.seek(0)
    return n


def _num(value) -> Optional[float]:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n


def _pools(blueprints) -> tuple:
    """合約的 Blueprints → (pools, 攤平的藍圖 uuid)，格式跟 Wiki 任務的 blueprint_pools 一樣。"""
    pools, uuids = [], []
    for pool in blueprints or []:
        if not isinstance(pool, dict):
            continue
        items = []
        for c in pool.get('PoolContents') or []:
            if not isinstance(c, dict):
                continue
            bp = c.get('BlueprintUUID')
            items.append({'name': c.get('ItemName'), 'item_uuid': c.get('ItemUUID'), 'blueprint_uuid': bp})
            if bp and bp not in uuids:
                uuids.append(bp)
        if items:
            pools.append({'pool_uuid': pool.get('PoolUUID'), 'drop_chance': _num(pool.get('Chance')), 'items': items})
    return pools, uuids


def map_contract(row: dict) -> Optional[dict]:
    """slim 後的合約 → contract_master（欄位名稱跟 mission_master 一樣，補任務時直接搬；中文在補的時候才查）。
    沒有標題的（遊戲裡看不到的子合約、空白的任務經紀條目）不收。"""
    if not isinstance(row, dict) or not row.get('UUID'):
        return None
    title = ' '.join((row.get('title') or '').split())
    # 沒有標題、佔位文字（<= UNINITIALIZED =>）、整個標題只是一個代入欄位（[Title]）的不收
    if not title or '<=' in title or re.fullmatch(r'\[[^\]]*\]', title):
        return None
    faction = row.get('Faction') if isinstance(row.get('Faction'), dict) else {}
    reward = row.get('FixedReward') if isinstance(row.get('FixedReward'), dict) else {}
    amount, top = _num(reward.get('Amount')), _num(reward.get('Max'))
    pools, uuids = _pools(row.get('Blueprints'))
    cooldown = row.get('Cooldown') if isinstance(row.get('Cooldown'), dict) else {}
    debug = row.get('DebugName') or ''
    systems = systems_in(debug)
    reputation = [{'faction': r.get('Faction'), 'faction_uuid': r.get('FactionUUID'), 'scope': r.get('Scope'),
                   'tier': r.get('Tier'), 'amount': r.get('Amount')}
                  for r in row.get('ReputationGained') or [] if isinstance(r, dict)]
    ttc = _num(row.get('TimeToComplete'))
    return {
        '_id': row['UUID'],
        'title': title,
        'title_lower': title.lower(),
        'description': row.get('description') or '',
        'debug_name': debug or None,
        'contract_type': row.get('Type'),
        'mission_giver': (row.get('MissionGiver') or '').strip() if isinstance(row.get('MissionGiver'), str) else '',
        'faction_uuid': faction.get('UUID'),
        'faction_name': (faction.get('Name') or '').strip(),
        'reward_scope': _name(row.get('MissionType')),
        'illegal': bool(row.get('Illegal')),
        'rank_index': row.get('RankIndex'),
        'shareable': row.get('Shareable'),
        'once_only': row.get('OnceOnly'),
        'has_combat': row.get('has_combat'),
        'has_hauling': row.get('has_hauling'),
        'has_prerequisites': row.get('has_prerequisites'),
        # 固定報酬才有金額；遊戲依情況計算的（CalculatedReward）沒有數字
        'reward_min': amount if amount else None,
        'reward_max': (top if top and amount and top > amount else amount) if amount else None,
        'reward_currency': (reward.get('Currency') or 'UEC') if amount else None,
        'reward_calculated': bool(row.get('CalculatedReward')) and not amount,
        'reputation_gained': reputation,
        'min_standing_name': _name(row.get('MinStanding')),
        'max_standing_name': _name(row.get('MaxStanding')),
        'available_in_prison': row.get('AvailableInPrison'),
        'time_to_complete_minutes': round(ttc, 2) if ttc else None,
        'cooldown_seconds': cooldown.get('PersonalSeconds'),
        'max_players_per_instance': row.get('MaxPlayersPerInstance'),
        'star_systems': systems,
        'locations': row.get('locations') or [],
        'work_in_progress': row.get('WorkInProgress'),
        'not_for_release': row.get('NotForRelease'),
        'has_blueprints': bool(uuids),
        'blueprint_pools': pools,
        'blueprint_uuids': uuids,
    }
