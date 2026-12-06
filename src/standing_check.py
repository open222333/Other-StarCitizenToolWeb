"""任務聲望門檻檢查：Wiki API 的 min_standing_name 是不是跟遊戲差一階（待辦：互安防衛「引出重拳」資料寫
Elite Contractor，遊戲裡 Head Contractor 就出現）。

每個任務（玩家看得到的現行任務、有門檻的）列出：勢力、標題、最低門檻是勢力階級表的第幾階、最高門檻第幾階、
那一條階級表的最高階、上游的 rank_index，再統計：
  - 最低＝最高的任務有幾個（可疑：兩個值被填成同一個）
  - 最低門檻落在最高階的任務有幾個（如果大多數是這種，很可能整批差一階）
  - 最低門檻階序 × rank_index 的對照（如果兩者固定差 1，就能在同步時統一修正）
拿遊戲裡確定門檻的幾個任務對照輸出，就知道是全部差一階還是個別錯。

用法（api 容器裡，src/ 是 bind mount，不用重 build）：
    docker compose exec api python -m src.standing_check                 # 統計＋每個勢力前幾筆
    docker compose exec api python -m src.standing_check --all           # 每個任務都列
    docker compose exec api python -m src.standing_check "Draw Out" InterSec   # 標題或勢力含這些字的才列
"""

import sys
from collections import Counter, defaultdict

from src.models.mission import ladder_scopes, standing_key
from src.mongo import get_db


def _rank_tables(ladder) -> list:
    """勢力的每一條階級表 → [(scope, [階級名稱小寫…（依門檻分數由低到高，負的不算）])]。"""
    out = []
    for sc in ladder_scopes(ladder):
        steps = [s for s in sc.get('steps') or sc.get('ranks') or [] if (s.get('min_reputation') or 0) >= 0]
        steps.sort(key=lambda s: s.get('min_reputation') or 0)
        out.append((sc.get('scope'), [standing_key(s.get('name')) for s in steps]))
    return out


def _index_of(tables, name):
    """門檻在哪一條表的第幾階 → (scope, 階序, 該表最高階序)；找不到回 (None, None, None)。"""
    key = standing_key(name)
    for scope, names in tables:
        if key in names:
            return scope, names.index(key), len(names) - 1
    return None, None, None


def check(words=()) -> dict:
    db = get_db()
    ladders = {f['_id']: _rank_tables(f.get('reputation_ladder'))
               for f in db['faction_master'].find({}, {'reputation_ladder': 1})}
    rows = []
    for m in db['mission_master'].find({'is_current': True, 'player_visible': {'$ne': False}},
                                       {'title': 1, 'title_zh': 1, 'faction_name': 1, 'faction_uuid': 1,
                                        'min_standing_name': 1, 'max_standing_name': 1, 'rank_index': 1}):
        if not standing_key(m.get('min_standing_name')):
            continue
        text = f"{m.get('title') or ''} {m.get('title_zh') or ''} {m.get('faction_name') or ''}".lower()
        if words and not all(w.lower() in text for w in words):
            continue
        tables = ladders.get(m.get('faction_uuid')) or []
        scope, lo, top = _index_of(tables, m.get('min_standing_name'))
        _, hi, _ = _index_of(tables, m.get('max_standing_name'))
        rows.append({'faction': m.get('faction_name') or '—', 'title': m.get('title'), 'title_zh': m.get('title_zh'),
                     'min': m.get('min_standing_name'), 'max': m.get('max_standing_name'), 'scope': scope,
                     'min_idx': lo, 'max_idx': hi, 'top': top, 'rank_index': m.get('rank_index')})
    found = [r for r in rows if r['min_idx'] is not None]
    pairs = Counter((r['min_idx'], r['rank_index']) for r in found)
    return {
        'rows': rows,
        'total': len(rows),
        'not_in_ladder': len(rows) - len(found),
        'min_eq_max': sum(1 for r in rows if standing_key(r['min']) == standing_key(r['max'])),
        'min_at_top': sum(1 for r in found if r['min_idx'] == r['top']),
        'min_idx_vs_rank_index': sorted(pairs.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))),
    }


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    show_all = '--all' in argv
    words = [a for a in argv if not a.startswith('--')]
    d = check(words)
    print(f"== 有門檻的任務 {d['total']} 個（階級表找不到這個門檻名稱 {d['not_in_ladder']} 個）")
    print(f"   最低門檻＝最高門檻：{d['min_eq_max']} 個")
    print(f"   最低門檻是該勢力的最高階：{d['min_at_top']} 個")
    print('== 最低門檻階序（0＝中立）× 上游 rank_index：任務數')
    for (idx, rank), n in d['min_idx_vs_rank_index']:
        print(f'   第 {idx} 階 × rank_index {rank}：{n}')
    by_faction = defaultdict(list)
    for r in d['rows']:
        by_faction[r['faction']].append(r)
    limit = None if (show_all or words) else 5
    print('== 任務（勢力｜標題｜最低門檻〔階序／最高階〕｜最高門檻〔階序〕｜rank_index）')
    for faction in sorted(by_faction):
        rows = sorted(by_faction[faction], key=lambda r: (r['min_idx'] if r['min_idx'] is not None else 99, r['title'] or ''))
        print(f'-- {faction}（{len(rows)} 個）')
        for r in rows[:limit]:
            lo = '?' if r['min_idx'] is None else r['min_idx']
            hi = '?' if r['max_idx'] is None else r['max_idx']
            print(f"   {r['title']}（{r['title_zh'] or '—'}）｜{r['min']}〔{lo}/{r['top']}〕｜{r['max']}〔{hi}〕｜{r['rank_index']}")
        if limit and len(rows) > limit:
            print(f'   …還有 {len(rows) - limit} 個（加 --all 全部列出）')


if __name__ == '__main__':
    main()
