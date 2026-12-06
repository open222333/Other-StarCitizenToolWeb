"""任務的聲望種類、聲望門檻有沒有中文（資料庫 › 任務的「聲望種類」「聲望門檻」篩選用的就是這兩份）。

列出玩家看得到的現行任務裡，每個聲望種類（reputation_gained.scope）、聲望門檻（min_standing_name）
的任務數與目前查到的中文（src/sc_zh.py 的 mission_type_zh／rep_rank_zh：人工條目 → 遊戲翻譯包）。
查不到的就是要補進 src/data/sc_translation_manual.json 的（domain：mission_type／rep_rank）。

用法（api 容器裡，src/ 是 bind mount，不用重 build）：
    docker compose exec api python -m src.rep_zh_report           # 全部列出
    docker compose exec api python -m src.rep_zh_report --missing # 只列沒有中文的
"""

import sys
from collections import Counter

from src.models.mission import standing_key
from src.mongo import get_db
from src.sc_zh import mission_type_zh, rep_rank_zh


def report() -> dict:
    scopes, standings = Counter(), Counter()
    for row in get_db()['mission_master'].find({'is_current': True, 'player_visible': {'$ne': False}},
                                               {'reputation_gained': 1, 'min_standing_name': 1}):
        for sc in {r.get('scope') for r in row.get('reputation_gained') or [] if isinstance(r, dict) and r.get('scope')}:
            scopes[sc] += 1
        name = row.get('min_standing_name')
        if standing_key(name):
            standings[name] += 1
    return {
        'scopes': [(k, n, mission_type_zh(k)) for k, n in sorted(scopes.items(), key=lambda kv: kv[0].lower())],
        'standings': [(k, n, rep_rank_zh(k)) for k, n in sorted(standings.items(), key=lambda kv: kv[0].lower())],
    }


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    missing_only = '--missing' in argv
    data = report()
    for title, key in (('聲望種類（mission_type）', 'scopes'), ('聲望門檻（rep_rank）', 'standings')):
        rows = [r for r in data[key] if not (missing_only and r[2])]
        done = sum(1 for r in data[key] if r[2])
        print(f'== {title}：{len(data[key])} 種，有中文 {done} 種')
        for en, n, zh in rows:
            print(f'  {en:<40} {n:>5} 個任務  {zh or "（沒有中文）"}')


if __name__ == '__main__':
    main()
